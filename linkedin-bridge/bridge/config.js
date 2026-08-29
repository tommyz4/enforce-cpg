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

  // Burst control: no more than `burstMax` requests may leave within any
  // `burstWindowMs` rolling window. This is what stops a steady 4-11s metronome
  // from firing 30 requests in a row — humans do a few things, then stop.
  burstMax: num('LI_BURST_MAX', 8),
  burstWindowMs: num('LI_BURST_WINDOW_MS', 120000), // 2 min

  // Human-like irregularity: roughly every `longPauseEvery` requests, insert a
  // much longer pause (a "coffee break") instead of the usual short delay.
  longPauseEvery: num('LI_LONG_PAUSE_EVERY', 7),
  longPauseMinMs: num('LI_LONG_PAUSE_MIN_MS', 25000),
  longPauseMaxMs: num('LI_LONG_PAUSE_MAX_MS', 70000),

  // Circuit breaker: if LinkedIn returns a rate-limit (429/999) or a challenge/
  // auth-wall, ALL requests are refused for this cooldown. Backing off the
  // moment LinkedIn pushes back is the single most important anti-flag behavior.
  breakerCooldownMs: num('LI_BREAKER_COOLDOWN_MS', 15 * 60 * 1000), // 15 min

  // Optional active-hours window in the machine's local time, "startHour-endHour"
  // (24h). Outside it, requests are refused so the tool isn't active at 3am.
  // Empty = disabled (operates any time). Example: LI_ACTIVE_HOURS=8-23
  activeHours: process.env.LI_ACTIVE_HOURS || '',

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
