import { generateKeyPairSync, randomBytes } from 'node:crypto'
import { writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'

// Credentials and both databases belong to this isolated acceptance run.
export async function startKnowledgeAgent({ directory, freePort, service, ready, webDir, javaUrl }) {
  const agentDir = resolve(process.env.AGENT_DIR || join(webDir, '..', 'ai-agent'))
  const python = process.env.AGENT_PYTHON || join(agentDir, '.venv', 'bin', 'python')
  const port = await freePort()
  const agentUrl = 'http://127.0.0.1:' + port
  const pair = generateKeyPairSync('rsa', {
    modulusLength: 2048,
    privateKeyEncoding: { format: 'pem', type: 'pkcs8' },
    publicKeyEncoding: { format: 'pem', type: 'spki' },
  })
  const privateKey = join(directory, 'delegation-private.pem')
  const publicKey = join(directory, 'delegation-public.pem')
  await writeFile(privateKey, pair.privateKey, { mode: 0o600, flag: 'wx' })
  await writeFile(publicKey, pair.publicKey, { mode: 0o600, flag: 'wx' })
  const credentials = {
    AGENT_SERVICE_TOKEN: randomBytes(32).toString('hex'),
    JAVA_SERVICE_TOKEN: randomBytes(32).toString('hex'),
    AGENT_INDEX_TOKEN: randomBytes(32).toString('hex'),
    JAVA_DELEGATION_ISSUER: 'neighborhood-board',
    AGENT_DELEGATION_AUDIENCE: 'neighborhood-agent',
  }
  const log = join(directory, 'python-agent.log')
  const child = service(python, [join(agentDir, 'src', 'main.py'), 'serve', '--port', String(port)], agentDir, {
    PATH: process.env.PATH, HOME: process.env.HOME, ...credentials,
    PYTHONDONTWRITEBYTECODE: '1', PYTHONUNBUFFERED: '1', AGENT_MODE: 'java',
    LLM_PROVIDER: 'mock', AGENT_PROFILE: 'meal_ordering', AGENT_KNOWLEDGE_BACKEND: 'sqlite',
    ...(process.env.AGENT_TEST_VECTORS === '1' ? {
      AGENT_SQLITE_VECTORS: '1', HF_HOME: join(agentDir, '.runtime', 'hf'), HF_HUB_OFFLINE: '1',
    } : {}),
    AGENT_DATA_DIR: join(directory, 'agent-data'), JAVA_BASE_URL: javaUrl,
    JAVA_DELEGATION_PUBLIC_KEY_FILE: publicKey,
  }, log)
  await ready(agentUrl + '/healthz', child, log)
  return { javaEnv: { ...credentials, AGENT_BASE_URL: agentUrl, JAVA_DELEGATION_PRIVATE_KEY_FILE: privateKey } }
}
