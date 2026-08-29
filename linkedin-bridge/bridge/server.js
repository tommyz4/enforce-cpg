#!/usr/bin/env node
// LinkedIn bridge: an MCP server (stdio) that relays throttled commands to a
// browser extension over a localhost WebSocket and returns the results.
//
//   MCP client (Claude)  <--stdio-->  THIS PROCESS  <--ws://127.0.0.1-->  extension
//
// IMPORTANT: stdout is reserved for the MCP protocol. All human-facing logging
// must go to stderr, or it will corrupt the JSON-RPC stream.

import { WebSocketServer } from 'ws';
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
} from '@modelcontextprotocol/sdk/types.js';

import { config, WRITE_METHODS } from './config.js';
import { Throttle } from './throttle.js';
import { TOOLS, toolToRpc } from './tools.js';

// ---------------------------------------------------------------------------
// Logging (stderr only)
// ---------------------------------------------------------------------------
const LEVELS = { debug: 10, info: 20, warn: 30, error: 40 };
const threshold = LEVELS[config.logLevel] ?? LEVELS.info;
function log(level, ...args) {
  if ((LEVELS[level] ?? 20) < threshold) return;
  const ts = new Date().toISOString();
  process.stderr.write(`[${ts}] [${level}] ${args.map(fmt).join(' ')}\n`);
}
function fmt(a) {
  return typeof a === 'string' ? a : JSON.stringify(a);
}

// ---------------------------------------------------------------------------
// Extension hub: owns the (single) extension connection and the RPC round-trip
// ---------------------------------------------------------------------------
class ExtensionHub {
  constructor() {
    this.socket = null;
    this.armedUntil = 0; // epoch ms; writes only allowed while now < armedUntil
    this.pending = new Map(); // id -> { resolve, reject, timer }
    this.nextId = 1;
    this.lastHello = null;
  }

  get connected() {
    return !!this.socket && this.socket.readyState === 1;
  }

  get armed() {
    return Date.now() < this.armedUntil;
  }

  attach(socket, hello) {
    if (this.socket && this.socket !== socket) {
      log('warn', 'replacing an existing extension connection');
      try { this.socket.close(4000, 'superseded'); } catch { /* ignore */ }
    }
    this.socket = socket;
    this.lastHello = hello || null;
    log('info', 'extension connected', hello ? `v${hello.version}` : '');
  }

  detach(socket) {
    if (this.socket === socket) {
      this.socket = null;
      log('info', 'extension disconnected');
      // Fail any in-flight requests so callers don't hang.
      for (const [id, p] of this.pending) {
        clearTimeout(p.timer);
        p.reject(new Error('extension disconnected mid-request'));
        this.pending.delete(id);
      }
    }
  }

  handleMessage(raw) {
    let msg;
    try { msg = JSON.parse(raw); } catch { log('warn', 'bad json from extension'); return; }
    if (msg.type === 'arm') {
      // The extension tells us the user armed sending for a window.
      this.armedUntil = Number(msg.until) || 0;
      log('info', `sending armed until ${new Date(this.armedUntil).toISOString()}`);
      return;
    }
    if (msg.type === 'disarm') {
      this.armedUntil = 0;
      log('info', 'sending disarmed');
      return;
    }
    if (msg.type === 'pong') return;
    if (msg.type === 'result') {
      const p = this.pending.get(msg.id);
      if (!p) return;
      clearTimeout(p.timer);
      this.pending.delete(msg.id);
      if (msg.ok) {
        p.resolve(msg.data);
      } else {
        const err = new Error(msg.error || 'extension reported an error');
        if (msg.signal) err.signal = msg.signal; // 'ratelimited' | 'challenge'
        p.reject(err);
      }
    }
  }

  rpc(method, params) {
    return new Promise((resolve, reject) => {
      if (!this.connected) {
        reject(new Error(
          'The LinkedIn extension is not connected. Open Chrome with the extension ' +
          'installed and at least one linkedin.com tab logged in, then retry.'));
        return;
      }
      const id = this.nextId++;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`request timed out after ${config.requestTimeoutMs}ms`));
      }, config.requestTimeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      const payload = JSON.stringify({ type: 'rpc', id, method, params: params || {} });
      try {
        this.socket.send(payload);
      } catch (e) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(e);
      }
    });
  }
}

// ---------------------------------------------------------------------------
// Serial throttled queue: one request leaves the process at a time, paced.
// ---------------------------------------------------------------------------
class Queue {
  constructor(hub, throttle) {
    this.hub = hub;
    this.throttle = throttle;
    this.chain = Promise.resolve();
  }

  submit(method, params) {
    const isWrite = WRITE_METHODS.has(method);
    const deadline = Date.now() + config.queueTimeoutMs;
    const run = async () => {
      if (Date.now() > deadline) throw new Error('queue wait exceeded; request abandoned');

      // Preflight: circuit breaker, then active-hours, then rolling budgets.
      const pre = this.throttle.preflight(isWrite);
      if (!pre.ok) throw new Error(`rate limit: ${pre.reason}`);

      if (isWrite && !this.hub.armed) {
        throw new Error(
          'Sending is not armed. Open the extension popup and press "Arm sending" ' +
          '(a time-boxed window), then retry. This is the human-in-the-loop gate.');
      }

      const wait = this.throttle.pacingDelay();
      if (wait > 0) {
        log('debug', `pacing: waiting ${wait}ms`);
        await sleep(wait);
      }
      this.throttle.markDispatched();

      log('info', `dispatch ${method}`, params ? shallow(params) : '');
      let data;
      try {
        data = await this.hub.rpc(method, params);
      } catch (err) {
        // LinkedIn pushed back: stop everything for the cooldown window.
        if (err && err.signal) {
          this.throttle.tripBreaker(
            err.signal === 'challenge'
              ? 'LinkedIn served a challenge/auth-wall'
              : 'LinkedIn returned a rate-limit response');
          log('warn', `circuit breaker tripped (${err.signal}); pausing all requests`);
        }
        throw err;
      }
      this.throttle.record(isWrite);
      return data;
    };

    // Serialize: each submission waits for the previous to settle.
    const result = this.chain.then(run, run);
    // Keep the chain alive regardless of individual success/failure.
    this.chain = result.then(() => {}, () => {});
    return result;
  }
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}
function shallow(obj) {
  const o = {};
  for (const k of Object.keys(obj)) {
    const v = obj[k];
    o[k] = typeof v === 'string' && v.length > 60 ? v.slice(0, 57) + '...' : v;
  }
  return o;
}

// ---------------------------------------------------------------------------
// Wire it all together
// ---------------------------------------------------------------------------
const hub = new ExtensionHub();
const throttle = new Throttle();
const queue = new Queue(hub, throttle);

// --- WebSocket server for the extension -----------------------------------
const wss = new WebSocketServer({ host: config.wsHost, port: config.wsPort });
wss.on('listening', () =>
  log('info', `extension bridge listening on ws://${config.wsHost}:${config.wsPort}`));
wss.on('error', (e) => {
  if (e && e.code === 'EADDRINUSE') {
    log('error', `port ${config.wsPort} is already in use. Another bridge is probably ` +
      `running (that's fine — the extension talks to it). Set LI_BRIDGE_PORT to change.`);
  } else {
    log('error', 'websocket server error', e && e.message);
  }
});

const REQUIRED_TOKEN = process.env.LI_BRIDGE_TOKEN || null;

wss.on('connection', (socket, req) => {
  // Loopback-only is enforced by binding to 127.0.0.1, but double-check origin.
  const addr = req.socket.remoteAddress || '';
  if (!addr.includes('127.0.0.1') && !addr.includes('::1')) {
    log('warn', `rejecting non-loopback connection from ${addr}`);
    socket.close(4003, 'loopback only');
    return;
  }

  let helloSeen = false;
  const helloTimer = setTimeout(() => {
    if (!helloSeen) { try { socket.close(4008, 'no hello'); } catch { /* ignore */ } }
  }, 5000);

  socket.on('message', (raw) => {
    if (!helloSeen) {
      let msg;
      try { msg = JSON.parse(raw); } catch { return; }
      if (msg.type !== 'hello') return;
      if (REQUIRED_TOKEN && msg.token !== REQUIRED_TOKEN) {
        log('warn', 'extension presented a bad token');
        socket.close(4001, 'bad token');
        return;
      }
      helloSeen = true;
      clearTimeout(helloTimer);
      hub.attach(socket, msg);
      socket.send(JSON.stringify({ type: 'welcome', throttle: throttle.budgetSnapshot() }));
      return;
    }
    hub.handleMessage(raw);
  });

  socket.on('close', () => { clearTimeout(helloTimer); hub.detach(socket); });
  socket.on('error', (e) => log('debug', 'socket error', e && e.message));
});

// Keepalive: ping the extension so a dozing MV3 service worker gets a chance to
// notice a dead socket and reconnect.
setInterval(() => {
  if (hub.connected) {
    try { hub.socket.send(JSON.stringify({ type: 'ping' })); } catch { /* ignore */ }
  }
}, 20000).unref();

// --- MCP server over stdio -------------------------------------------------
const mcp = new Server(
  { name: 'linkedin-bridge', version: '0.1.0' },
  { capabilities: { tools: {} } }
);

mcp.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: TOOLS }));

mcp.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;
  try {
    // Status is answered locally; everything else goes through the queue.
    if (name === 'linkedin_status') {
      return jsonResult({
        extensionConnected: hub.connected,
        extensionVersion: hub.lastHello?.version ?? null,
        sendingArmed: hub.armed,
        sendingArmedUntil: hub.armed ? new Date(hub.armedUntil).toISOString() : null,
        budget: throttle.budgetSnapshot(),
        pacing: { minDelayMs: config.minDelayMs, maxDelayMs: config.maxDelayMs },
      });
    }

    const { method, params, dryRun } = toolToRpc(name, args || {});
    if (dryRun) return jsonResult(dryRun); // e.g. send_message without confirm:true

    const data = await queue.submit(method, params);
    return jsonResult(data);
  } catch (err) {
    return { content: [{ type: 'text', text: `Error: ${err.message}` }], isError: true };
  }
});

function jsonResult(obj) {
  return { content: [{ type: 'text', text: JSON.stringify(obj, null, 2) }] };
}

async function main() {
  const transport = new StdioServerTransport();
  await mcp.connect(transport);
  log('info', 'MCP server ready on stdio');
}

main().catch((e) => {
  log('error', 'fatal', e && e.stack ? e.stack : String(e));
  process.exit(1);
});
