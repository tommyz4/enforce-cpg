// Rate limiting + anti-flag pacing for the bridge.
//
// Rate limiting alone doesn't keep an account unflagged. Three behaviors matter
// more, and all live here:
//   1. Burst control      - cap requests per short rolling window, not just /hr.
//   2. Human irregularity - occasional long "coffee break" pauses, not a metronome.
//   3. A circuit breaker  - the moment LinkedIn returns 429/999/a challenge, stop
//                           everything for a cooldown. This is the big one.
// Plus an optional active-hours window so it isn't running at 3am.

import { config } from './config.js';

const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

function now() { return Date.now(); }
function prune(times, windowMs) {
  const cutoff = now() - windowMs;
  while (times.length && times[0] < cutoff) times.shift();
}
function randBetween(lo, hi) {
  return lo + Math.floor(Math.random() * Math.max(0, hi - lo));
}

export class Throttle {
  constructor() {
    this.readHour = [];
    this.readDay = [];
    this.writeDay = [];
    this.dispatches = [];   // every dispatch, for burst-window accounting
    this.lastDispatch = 0;
    this.dispatchCount = 0; // total, drives the periodic long-pause cadence
    this.breakerUntil = 0;
    this.breakerReason = null;
  }

  // ---- circuit breaker ----------------------------------------------------
  tripBreaker(reason) {
    this.breakerUntil = now() + config.breakerCooldownMs;
    this.breakerReason = reason || 'LinkedIn returned a rate-limit/challenge signal';
  }
  clearBreaker() { this.breakerUntil = 0; this.breakerReason = null; }
  breakerState() {
    const open = now() < this.breakerUntil;
    return {
      open,
      reason: open ? this.breakerReason : null,
      until: open ? new Date(this.breakerUntil).toISOString() : null,
      retryAfterMs: open ? this.breakerUntil - now() : 0,
    };
  }

  // ---- active-hours window ------------------------------------------------
  activeHoursGate() {
    const spec = (config.activeHours || '').trim();
    if (!spec) return { ok: true };
    const m = spec.match(/^(\d{1,2})\s*-\s*(\d{1,2})$/);
    if (!m) return { ok: true }; // malformed spec -> treat as disabled
    const start = Number(m[1]);
    const end = Number(m[2]);
    const h = new Date().getHours();
    const inside = start <= end ? (h >= start && h < end) : (h >= start || h < end);
    if (inside) return { ok: true };
    return { ok: false, reason: `outside active hours (${spec}, local time)`, retryAfterMs: 30 * 60 * 1000 };
  }

  // ---- preflight: everything that can refuse a request before we pace it ---
  // Order matters: breaker first (hard stop), then active hours, then budgets.
  preflight(isWrite) {
    const b = this.breakerState();
    if (b.open) return { ok: false, reason: `cooling down: ${b.reason} (until ${b.until})`, retryAfterMs: b.retryAfterMs };
    const ah = this.activeHoursGate();
    if (!ah.ok) return ah;
    return this.checkBudget(isWrite);
  }

  checkBudget(isWrite) {
    prune(this.readHour, HOUR);
    prune(this.readDay, DAY);
    prune(this.writeDay, DAY);

    if (isWrite) {
      if (this.writeDay.length >= config.writesPerDay) {
        return { ok: false, reason: `daily write cap reached (${config.writesPerDay}/day)`, retryAfterMs: DAY };
      }
      return { ok: true };
    }
    if (this.readHour.length >= config.readsPerHour) {
      return { ok: false, reason: `hourly read cap reached (${config.readsPerHour}/hr)`, retryAfterMs: HOUR };
    }
    if (this.readDay.length >= config.readsPerDay) {
      return { ok: false, reason: `daily read cap reached (${config.readsPerDay}/day)`, retryAfterMs: DAY };
    }
    return { ok: true };
  }

  record(isWrite) {
    const t = now();
    this.dispatches.push(t);
    if (isWrite) {
      this.writeDay.push(t);
    } else {
      this.readHour.push(t);
      this.readDay.push(t);
    }
  }

  // ---- pacing -------------------------------------------------------------
  // The wait before the next dispatch = the largest of three considerations:
  //   * the usual short randomized gap (or, periodically, a long pause), and
  //   * however long until the burst window has room again.
  pacingDelay() {
    prune(this.dispatches, config.burstWindowMs);

    // Base gap: usually short; every Nth request take a longer break.
    const takeLongPause =
      config.longPauseEvery > 0 && (this.dispatchCount + 1) % config.longPauseEvery === 0;
    const base = takeLongPause
      ? randBetween(config.longPauseMinMs, config.longPauseMaxMs)
      : randBetween(config.minDelayMs, config.maxDelayMs);
    const sinceLast = now() - this.lastDispatch;
    let wait = Math.max(0, base - sinceLast);

    // Burst ceiling: if the window is full, wait until its oldest entry ages out.
    if (this.dispatches.length >= config.burstMax) {
      const oldest = this.dispatches[0];
      const untilRoom = oldest + config.burstWindowMs - now();
      wait = Math.max(wait, untilRoom);
    }
    return wait;
  }

  markDispatched() {
    this.lastDispatch = now();
    this.dispatchCount += 1;
  }

  budgetSnapshot() {
    prune(this.readHour, HOUR);
    prune(this.readDay, DAY);
    prune(this.writeDay, DAY);
    prune(this.dispatches, config.burstWindowMs);
    return {
      readsThisHour: this.readHour.length,
      readsPerHour: config.readsPerHour,
      readsToday: this.readDay.length,
      readsPerDay: config.readsPerDay,
      writesToday: this.writeDay.length,
      writesPerDay: config.writesPerDay,
      burstUsed: this.dispatches.length,
      burstMax: config.burstMax,
      burstWindowSec: Math.round(config.burstWindowMs / 1000),
      activeHours: config.activeHours || 'any',
      breaker: this.breakerState(),
    };
  }
}
