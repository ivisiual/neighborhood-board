// Each run owns its database cluster, Java instance and frontend proxy.
import { execFileSync, spawn } from 'node:child_process'
import { once } from 'node:events'
import { openSync, closeSync } from 'node:fs'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import net from 'node:net'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { setTimeout as delay } from 'node:timers/promises'

const webDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const pgCommand = command => process.env.PG_BIN ? join(process.env.PG_BIN, command) : command
const host = '127.0.0.1'

async function freePort() {
  const socket = net.createServer()
  socket.listen(0, host)
  await once(socket, 'listening')
  const port = socket.address().port
  await new Promise(resolve => socket.close(resolve))
  return port
}

async function ready(url, child, logFile) {
  for (let attempt = 0; attempt < 120 && child.exitCode === null && !child.spawnError; attempt++) {
    try {
      if ((await fetch(url, { signal: AbortSignal.timeout(1000) })).ok) return
    } catch { /* The child may still be opening its port. */ }
    await delay(250)
  }
  throw child.spawnError ?? new Error('服务未就绪。' + (await readFile(logFile, 'utf8')).slice(-2500))
}

export async function withEnvironment(run, { prepareAgent, backendEnv = {} } = {}) {
  const directory = await mkdtemp(join(tmpdir(), 'neighborhood-v02-'))
  const dbDir = join(directory, 'db')
  const javaPort = await freePort()
  const webPort = await freePort()
  const dbPort = await freePort()
  const javaUrl = 'http://' + host + ':' + javaPort
  const webUrl = 'http://' + host + ':' + webPort
  const password = randomBytes(24).toString('hex')
  const passFile = join(directory, 'init-password')
  const pgEnv = { ...process.env, PGHOST: host, PGPORT: String(dbPort), PGUSER: 'postgres', PGDATABASE: 'postgres', PGPASSWORD: password, PGCLIENTENCODING: 'UTF8' }
  const children = []
  let pgStarted = false
  function sql(statement) {
    return execFileSync(pgCommand('psql'), ['-X', '-qAt', '-v', 'ON_ERROR_STOP=1'], { input: statement, env: pgEnv, encoding: 'utf8' }).trim()
  }
  function service(command, args, cwd, env, logFile) {
    const log = openSync(logFile, 'wx', 0o600)
    let child
    try { child = spawn(command, args, { cwd, env, stdio: ['ignore', log, log] }) }
    finally { closeSync(log) }
    child.on('error', error => { child.spawnError = error })
    children.push(child)
    return child
  }

  try {
    await writeFile(passFile, password + '\n', { mode: 0o600 })
    execFileSync(pgCommand('initdb'), ['-D', dbDir, '-U', 'postgres', '--auth=scram-sha-256', '--pwfile=' + passFile, '--no-locale', '--encoding=UTF8'], { stdio: 'pipe' })
    await rm(passFile)
    execFileSync(pgCommand('pg_ctl'), ['-D', dbDir, '-l', join(directory, 'postgres.log'), '-o', `-h ${host} -p ${dbPort} -c unix_socket_directories=''`, '-w', 'start'])
    pgStarted = true
    const jar = resolve(process.env.ADMIN_TEST_JAR ?? process.env.V02_JAR ?? join(webDir, '../idea-app/target/board-1.2.0.jar'))
    const java = process.env.JAVA_HOME ? join(process.env.JAVA_HOME, 'bin/java') : 'java'
    const javaLog = join(directory, 'java.log')
    const { javaEnv, ...extra } = await prepareAgent?.({ directory, freePort, service, ready, webDir, javaUrl }) ?? {}
    const backend = service(java, ['-jar', jar], directory, {
      PATH: process.env.PATH, HOME: process.env.HOME,
      PORT: String(javaPort), SERVER_ADDRESS: host, SPRING_PROFILES_ACTIVE: 'dev',
      SPRING_DATASOURCE_URL: `jdbc:postgresql://${host}:${dbPort}/postgres`,
      SPRING_DATASOURCE_USERNAME: 'postgres', SPRING_DATASOURCE_PASSWORD: password,
      ...javaEnv, ...backendEnv,
      APP_SEED_NOW: '2026-01-15T12:00:00+08:00', APP_CLOCK: '2026-01-15T12:00:00+08:00',
    }, javaLog)
    await ready(javaUrl + '/actuator/health/readiness', backend, javaLog)
    const viteLog = join(directory, 'vite.log')
    const frontend = service(process.execPath, [join(webDir, 'node_modules/vite/bin/vite.js'), '--host', host, '--port', String(webPort), '--strictPort'], webDir, {
      ...process.env, ADMIN_API_TARGET: javaUrl,
    }, viteLog)
    await ready(webUrl + '/admin/', frontend, viteLog)

    // A per-run marker verifies the proxy destination before any administrative mutation.
    const marker = 'V02-' + randomBytes(5).toString('hex')
    sql(`INSERT INTO board.post (community_id,owner_id,category,title,body,state,request_key)
      VALUES ('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000102',
              'idle','${marker}','验收帖子','open','${marker}');`)
    await run({ webUrl, javaUrl, sql, marker, ...extra })
  } finally {
    try {
      for (const child of children.reverse()) {
        if (!child.pid || child.exitCode !== null || child.signalCode) continue
        const exited = once(child, 'exit')
        child.kill('SIGTERM')
        const timeout = setTimeout(() => child.kill('SIGKILL'), 5000)
        try { await exited } finally { clearTimeout(timeout) }
      }
      if (pgStarted) execFileSync(pgCommand('pg_ctl'), ['-D', dbDir, '-m', 'fast', '-w', 'stop'])
    } finally {
      await rm(directory, { recursive: true, force: true })
    }
  }
}
