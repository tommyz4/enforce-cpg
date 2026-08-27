// Central configuration for the bridge. Every value can be overridden with an
// environment variable so you never have to edit code to retune pacing.
//
// The defaults are deliberately conservative. This tool drives *your own*
// logged-in account against LinkedIn's internal API, which their User Agreement
// does not permit automated access to. Human-paced, low-volume, personal use is
// the whole design goal — do not raise these caps to run outreach at scale.

function num(name, fallback) {
  const v = process.env[name];
  if (v === undefined || v === '') return fallback;
  const n = Number(v);
  return Number.isFinite(n) ? n : fallback;
}

export const config = {
  // Port the bridge listens on for the browser extension (localhost only).
  wsPort: num('LI_BRIDGE_PORT', 8731),
  wsHost: process.env.LI_BRIDGE_HOST || '127.0.0.1',

  // Pacing: a random delay in [minDelayMs, maxDelayMs] is inserted *between*
  // every request handed to the extension.
  minDelayMs: num('LI_MIN_DELAY_MS', 4000),
  maxDelayMs: num('LI_MAX_DELAY_MS', 11000),

  // Rolling caps. Reads and writes are budgeted separately; writes are rare.
  readsPerHour: num('LI_READS_PER_HOUR', 45),
  readsPerDay: num('LI_READS_PER_DAY', 250),
  writesPerDay: num('LI_WRITES_PER_DAY', 15),

  // How long a single request may wait for the extension before giving up.
  requestTimeoutMs: num('LI_REQUEST_TIMEOUT_MS', 45000),

  // How long a job may sit in the queue (including throttle waits) before it is
  // abandoned. Keeps a backed-up queue from blocking an MCP call forever.
  queueTimeoutMs: num('LI_QUEUE_TIMEOUT_MS', 180000),

  logLevel: process.env.LI_BRIDGE_LOG || 'info', // 'debug' | 'info' | 'warn' | 'error'
};

// Methods that mutate state on LinkedIn. These are budgeted against writesPerDay
// and additionally require the extension to be "armed" by the user.
export const WRITE_METHODS = new Set(['send_message']);
