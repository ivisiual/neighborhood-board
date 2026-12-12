const config = require('./config');
const java = require('./java-client');
const { uuid } = require('./chat-model');

const STORAGE = 'neighborhood.client-events.v1';
const BATCH_LIMIT = 50;
const QUEUE_LIMIT = 250;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
let queue;
let running;
let wakeAgain = false;
let listening = false;

function valid(name, postId) {
  if (name === 'post_view') return typeof postId === 'string' && UUID.test(postId);
  return (name === 'board_view' || name === 'agent_open') && postId === undefined;
}

function pending() {
  if (queue === undefined) {
    queue = [];
    try {
      const stored = wx.getStorageSync(STORAGE);
      if (Array.isArray(stored)) queue = stored.filter(row => row && typeof row.owner === 'string' &&
        row.event && UUID.test(row.event.eventId) && valid(row.event.name, row.event.postId) &&
        row.event.schemaVersion === 1 && Number.isFinite(Date.parse(row.event.occurredAt))).slice(-QUEUE_LIMIT);
    } catch (_) { /* Storage may be unavailable; keep this session's events in memory. */ }
  }
  return queue;
}

function save() {
  try { wx.setStorageSync(STORAGE, queue); } catch (_) { /* Keep the in-memory queue. */ }
}

let revision = 0;
function clear() {
  revision++;
  queue = [];
  running = null;
  wakeAgain = false;
  try { wx.removeStorageSync(STORAGE); } catch (_) { save(); }
}

async function drain(version) {
  const session = await java.eventSession();
  if (!session || version !== revision) return;
  let limit = BATCH_LIMIT;
  for (;;) {
    const batch = pending().filter(row => row.owner === session.owner).slice(0, limit);
    if (!batch.length) return;
    const events = batch.map(row => row.event);
    try {
      const receipt = await session.send(events);
      if (!Number.isInteger(receipt?.accepted) || !Number.isInteger(receipt.duplicates) ||
          receipt.accepted < 0 || receipt.duplicates < 0 || receipt.accepted + receipt.duplicates !== events.length) return;
    } catch (error) {
      if (error.status !== 400 && error.status !== 422) throw error;
      // A removed post can invalidate one event. Isolate it before discarding anything.
      if (batch.length > 1) { limit = 1; continue; }
    }
    if (version !== revision) return;
    const acknowledged = new Set(events.map(e => e.eventId));
    queue = pending().filter(row => !acknowledged.has(row.event.eventId));
    save();
  }
}

function flush() {
  if (config.env || !pending().length) return Promise.resolve();
  if (running) { wakeAgain = true; return running; }
  const version = revision;
  running = (async () => {
    try {
      do {
        wakeAgain = false;
        try { await drain(version); } catch (_) { /* Retry on the next visit, reconnect or foreground. */ }
      } while (version === revision && wakeAgain && pending().length);
    } finally {
      if (version === revision) running = null;
    }
  })();
  return running;
}

async function track(name, postId) {
  if (config.env || !valid(name, postId)) return;
  const version = java.sessionVersion();
  const event = { eventId:uuid(), name, schemaVersion:1, occurredAt:new Date().toISOString() };
  if (name === 'post_view') event.postId = postId;
  try {
    const session = await java.eventSession();
    if (!session || java.sessionVersion() !== version) return;
    pending().push({ owner:session.owner, event });
    if (queue.length > QUEUE_LIMIT) queue.shift();
    save();
    await flush();
  } catch (_) { /* No verified resident session: leave the page usable. */ }
}

function listen() {
  if (listening || typeof wx === 'undefined' || typeof wx.onNetworkStatusChange !== 'function') return;
  try {
    wx.onNetworkStatusChange(status => { if (status.isConnected) void flush(); });
    listening = true;
  } catch (_) { /* Foreground and page visits can still retry. */ }
}

module.exports = { clear, track, flush, listen };
