const { test, afterEach } = require('node:test');
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const java = require('../miniprogram/java-client');
const config = require('../miniprogram/config');
const eventsPath = require.resolve('../miniprogram/client-events');
const originalConfig = { ...config };
const postId = '10000000-0000-4000-8000-000000000001';

function reloadEvents() {
  delete require.cache[eventsPath];
  return require(eventsPath);
}

async function fixture() {
  const disk = new Map();
  let reconnect;
  global.wx = {
    getDeviceInfo: () => ({platform:'devtools'}),
    getAccountInfoSync: () => ({miniProgram:{envVersion:'develop'}}),
    getStorageSync: k => structuredClone(disk.get(k)),
    setStorageSync: (k,v) => disk.set(k,structuredClone(v)),
    onNetworkStatusChange: cb => { reconnect = cb; }
  };
  Object.assign(config, {env:'',javaBase:'http://127.0.0.1:8080',communityCode:'D001',localTestResident:true});
  const fx = { disk, actor:'A', status:'approved', packets:[], accepted:new Set(), mode:'up',
    reconnect() { reconnect({isConnected:true}); } };
  java.setTransport(async options => {
    if (options.path === '/api/v1/dev/sessions') return { body:{accessToken:'token-' + fx.actor} };
    const actor = options.header.Authorization.replace('Bearer token-', '');
    if (options.path === '/api/v1/me') return {body:{status:fx.status, memberId:actor, communityId:'c1', nickname:'private'}};
    assert.equal(options.path, '/api/v1/events/batch');
    const batch = options.data.events;
    fx.packets.push({ actor, batch:structuredClone(batch) });
    if (fx.mode === 'down') throw Error('offline');
    if (fx.mode === 'expired') throw Object.assign(Error('expired'), {status:401});
    if (fx.invalid && batch.some(e => e.eventId === fx.invalid)) throw Object.assign(Error('invalid post'), {status:422});
    if (fx.delay) await fx.delay;
    const fresh = batch.filter(e => !fx.accepted.has(e.eventId));
    for (const e of fresh) fx.accepted.add(e.eventId);
    if (fx.mode === 'lost') throw Error('reply lost');
    return { body:{accepted:fresh.length,duplicates:batch.length - fresh.length} };
  });
  await java.loginDev();
  return fx;
}

afterEach(() => {
  java.reset();
  Object.assign(config, originalConfig);
  delete global.wx;
  delete require.cache[eventsPath];
});

test('a real new visit has a fresh ID; a lost receipt replays the identical event after restart', async () => {
  const fx = await fixture();
  let events = reloadEvents();
  await java.getMe();
  fx.mode = 'lost';
  await events.track('post_view',postId);
  const first = fx.packets[0].batch[0];
  const persisted = JSON.stringify([...fx.disk.values()]);
  assert.ok(!persisted.includes('token-') && !persisted.includes('private'));
  assert.deepEqual(Object.keys(first).sort(), ['eventId','name','occurredAt','postId','schemaVersion']);
  assert.equal(fx.accepted.size,1);
  assert.equal(fx.packets.length,1);

  events = reloadEvents();
  events.listen();
  fx.mode = 'up';
  fx.reconnect();
  await events.flush();
  assert.deepEqual(fx.packets[1].batch, [first]);
  await events.track('post_view',postId);
  assert.notEqual(fx.packets.at(-1).batch[0].eventId,first.eventId);
  assert.equal(fx.accepted.size,2);
  assert.deepEqual([...fx.disk.values()], [[]]);
});

test('re-login, environment changes and an unapproved member cannot send another resident’s offline queue', async () => {
  const fx = await fixture();
  const events = reloadEvents();
  fx.mode = 'expired';
  await events.track('board_view');
  const old = fx.packets[0].batch[0];
  fx.actor = 'B';
  await java.loginDev();
  fx.mode = 'up';
  await events.track('agent_open');
  assert.deepEqual(fx.packets.filter(p=>p.actor==='B').flatMap(p=>p.batch.map(e=>e.name)),['agent_open']);
  assert.ok(!fx.accepted.has(old.eventId));
  const original = config.javaBase;
  config.javaBase = 'http://localhost:8080';
  fx.actor = 'A';
  await java.loginDev();
  await events.flush();
  assert.ok(!fx.accepted.has(old.eventId));
  config.javaBase = original;
  fx.status = 'revoked';
  await java.loginDev();
  await events.track('board_view');
  await events.flush();
  assert.ok(!fx.accepted.has(old.eventId));
  fx.status = 'approved';
  await java.getMe();
  await events.flush();
  assert.deepEqual(fx.packets.at(-1), {actor:'A',batch:[old]});
  assert.equal(fx.accepted.size,2);
});

test('queued batches respect the server limit and one rejected post cannot discard valid visits', async () => {
  const fx = await fixture();
  const events = reloadEvents();
  fx.mode = 'down';
  await events.track('post_view',postId);
  const [[key,pending]] = fx.disk;
  const rows = Array.from({length:52},()=>({owner:pending[0].owner,event:{...pending[0].event,eventId:randomUUID()}}));
  fx.disk.set(key,rows);
  fx.mode = 'up';
  fx.invalid = rows[3].event.eventId;
  await reloadEvents().flush();
  assert.equal(fx.packets[1].batch.length,50);
  assert.equal(fx.accepted.size,51);
  assert.ok(!fx.accepted.has(fx.invalid));
  assert.deepEqual(fx.disk.get(key),[]);
});

test('concurrent page visits append safely while a receipt is in flight', async () => {
  const fx = await fixture();
  const events = reloadEvents();
  await java.getMe();
  let release;
  fx.delay = new Promise(resolve => { release = resolve; });
  const first = events.track('board_view');
  await new Promise(resolve=>setImmediate(resolve));
  const next = events.track('agent_open');
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(fx.packets.length,1);
  release();
  await Promise.all([first,next]);
  assert.deepEqual(fx.packets.flatMap(p=>p.batch.map(e=>e.name)),['board_view','agent_open']);
  assert.deepEqual([...fx.disk.values()],[[]]);
  await Promise.all([events.track('unknown'),events.track('post_view','private text'),events.track('agent_open',postId)]);
  assert.equal(fx.packets.length,2);
});
