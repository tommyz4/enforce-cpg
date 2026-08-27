// A small rolling-window rate limiter plus a serial pacing gate.
//
// Two independent budgets are tracked (reads, writes) over rolling windows.
// Separately, every dequeued request waits a randomized delay since the last
// one, so bursts never leave the browser even if the budget would allow them.

import { config } from './config.js';

function now() {
  return Date.now();
}

function prune(times, windowMs) {
  const cutoff = now() - windowMs;
  while (times.length && times[0] < cutoff) times.shift();
}

const HOUR = 60 * 60 * 1000;
const DAY = 24 * HOUR;

export class Throttle {
  constructor() {
    this.readHour = [];
    this.readDay = [];
    this.writeDay = [];
    this.lastDispatch = 0;
  }

  // Returns { ok } or { ok:false, retryAfterMs, reason } if a cap is hit.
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
    if (isWrite) {
      this.writeDay.push(t);
    } else {
      this.readHour.push(t);
      this.readDay.push(t);
    }
  }

  // Milliseconds to wait before the next dispatch so requests stay spaced out.
  pacingDelay() {
    const span = Math.max(0, config.maxDelayMs - config.minDelayMs);
    const jitter = span > 0 ? Math.floor(deterministicNoise() * span) : 0;
    const target = config.minDelayMs + jitter;
    const elapsed = now() - this.lastDispatch;
    return Math.max(0, target - elapsed);
  }

  markDispatched() {
    this.lastDispatch = now();
  }

  budgetSnapshot() {
    prune(this.readHour, HOUR);
    prune(this.readDay, DAY);
    prune(this.writeDay, DAY);
    return {
      readsThisHour: this.readHour.length,
      readsPerHour: config.readsPerHour,
      readsToday: this.readDay.length,
      readsPerDay: config.readsPerDay,
      writesToday: this.writeDay.length,
      writesPerDay: config.writesPerDay,
    };
  }
}

// Math.random() is fine here, but keeping the jitter source in one place makes
// it easy to swap for a seeded generator in tests.
function deterministicNoise() {
  return Math.random();
}
