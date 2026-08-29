// Service worker (MV3, module). Maintains a WebSocket to the local bridge,
// executes relayed requests against a logged-in linkedin.com tab, and enforces
// the "armed" gate on writes as defense-in-depth (the bridge gates too).

import { injectedVoyager } from './voyager.js';

const WRITE_METHODS = new Set(['send_message']);
const DEFAULTS = { port: 8731, host: '127.0.0.1', token: '' };

let socket = null;
let backoff = 1000;
let helloAcked = false;

// ---------------------------------------------------------------------------
// Settings + arm state (persisted so they survive the SW being suspended)
// ---------------------------------------------------------------------------
async function getSettings() {
  const s = await chrome.storage.local.get(['port', 'host', 'token']);
  return { ...DEFAULTS, ...s };
}
async function getArmedUntil() {
  const { armedUntil } = await chrome.storage.local.get('armedUntil');
  return Number(armedUntil) || 0;
}
async function setArmedUntil(v) {
  await chrome.storage.local.set({ armedUntil: v });
}

// ---------------------------------------------------------------------------
// WebSocket to the bridge
// ---------------------------------------------------------------------------
async function connect() {
  if (socket && (socket.readyState === 0 || socket.readyState === 1)) return;
  const { host, port, token } = await getSettings();
  const url = `ws://${host}:${port}`;
  try {
    socket = new WebSocket(url);
  } catch {
    scheduleReconnect();
    return;
  }
  helloAcked = false;

  socket.addEventListener('open', () => {
    backoff = 1000;
    socket.send(JSON.stringify({ type: 'hello', version: chrome.runtime.getManifest().version, token }));
  });

  socket.addEventListener('message', async (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch { return; }
    if (msg.type === 'welcome') {
      helloAcked = true;
      // Re-sync arm state on (re)connect.
      const until = await getArmedUntil();
      if (Date.now() < until) socket.send(JSON.stringify({ type: 'arm', until }));
      return;
    }
    if (msg.type === 'ping') { safeSend({ type: 'pong' }); return; }
    if (msg.type === 'rpc') { handleRpc(msg); return; }
  });

  socket.addEventListener('close', () => { socket = null; scheduleReconnect(); });
  socket.addEventListener('error', () => { try { socket.close(); } catch { /* ignore */ } });
}

function safeSend(obj) {
  if (socket && socket.readyState === 1) {
    try { socket.send(JSON.stringify(obj)); } catch { /* ignore */ }
  }
}

function scheduleReconnect() {
  backoff = Math.min(backoff * 2, 30000);
  setTimeout(connect, backoff);
}

// A periodic alarm wakes the (possibly suspended) service worker so it can
// reconnect. MV3 will otherwise let an idle worker die and drop the socket.
chrome.alarms.create('keepalive', { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === 'keepalive') connect(); });
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

// ---------------------------------------------------------------------------
// Execute a relayed request against a logged-in LinkedIn tab
// ---------------------------------------------------------------------------
async function handleRpc(msg) {
  const { id, method, params } = msg;
  try {
    if (WRITE_METHODS.has(method)) {
      const until = await getArmedUntil();
      if (Date.now() >= until) {
        safeSend({ type: 'result', id, ok: false, error: 'sending not armed in the extension' });
        return;
      }
    }
    const tabId = await ensureLinkedInTab();
    const [res] = await chrome.scripting.executeScript({
      target: { tabId },
      world: 'ISOLATED',
      func: injectedVoyager,
      args: [method, params || {}],
    });
    const result = res && res.result;
    if (!result) {
      safeSend({ type: 'result', id, ok: false, error: 'no result from page (tab may have navigated)' });
      return;
    }
    if (result.ok) safeSend({ type: 'result', id, ok: true, data: result });
    else safeSend({ type: 'result', id, ok: false, error: result.error || 'page error', signal: result.signal, data: result });
  } catch (e) {
    safeSend({ type: 'result', id, ok: false, error: String(e && e.message ? e.message : e) });
  }
}

async function ensureLinkedInTab() {
  const tabs = await chrome.tabs.query({ url: 'https://www.linkedin.com/*' });
  const ready = tabs.find((t) => t.status === 'complete');
  if (ready) return ready.id;
  if (tabs[0]) { await waitForComplete(tabs[0].id); return tabs[0].id; }
  // None open: create a background tab and wait for it to load.
  const tab = await chrome.tabs.create({ url: 'https://www.linkedin.com/feed/', active: false });
  await waitForComplete(tab.id);
  return tab.id;
}

function waitForComplete(tabId, timeoutMs = 20000) {
  return new Promise((resolve, reject) => {
    const start = Date.now();
    const tick = async () => {
      let tab;
      try { tab = await chrome.tabs.get(tabId); } catch { return reject(new Error('tab closed')); }
      if (tab.status === 'complete') return resolve();
      if (Date.now() - start > timeoutMs) return reject(new Error('tab load timed out'));
      setTimeout(tick, 400);
    };
    tick();
  });
}

// ---------------------------------------------------------------------------
// Popup <-> background messaging
// ---------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((req, _sender, sendResponse) => {
  (async () => {
    if (req.cmd === 'getState') {
      const { host, port } = await getSettings();
      const until = await getArmedUntil();
      sendResponse({
        connected: !!socket && socket.readyState === 1 && helloAcked,
        armedUntil: until,
        armed: Date.now() < until,
        host, port,
      });
      return;
    }
    if (req.cmd === 'arm') {
      const minutes = Math.max(1, Math.min(15, Number(req.minutes) || 5));
      const until = Date.now() + minutes * 60000;
      await setArmedUntil(until);
      safeSend({ type: 'arm', until });
      sendResponse({ ok: true, armedUntil: until });
      return;
    }
    if (req.cmd === 'disarm') {
      await setArmedUntil(0);
      safeSend({ type: 'disarm' });
      sendResponse({ ok: true });
      return;
    }
    if (req.cmd === 'saveSettings') {
      const patch = {};
      if (req.host) patch.host = String(req.host);
      if (req.port) patch.port = Number(req.port);
      patch.token = String(req.token || '');
      await chrome.storage.local.set(patch);
      try { if (socket) socket.close(); } catch { /* ignore */ }
      backoff = 1000;
      connect();
      sendResponse({ ok: true });
      return;
    }
    sendResponse({ ok: false, error: 'unknown command' });
  })();
  return true; // async response
});
