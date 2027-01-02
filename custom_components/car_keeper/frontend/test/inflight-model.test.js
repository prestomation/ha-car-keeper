// The model test of inflight.ts. A random order of taps and replies runs against the
// machine and against a set. 1 key never has 2 actions in flight, and another key never
// waits for it.
import * as fc from 'fast-check';
import { describe, expect, it, vi } from 'vitest';
import { flightStep, InFlight } from '../src/inflight.ts';

const KEYS = ['done:a', 'done:b', 'odometer'];
const key = fc.constantFrom(...KEYS);

class Tap {
  constructor(name) {
    this.name = name;
  }
  check() {
    return true;
  }
  run(model, real) {
    const isFree = !model.has(this.name);
    const before = real.flights;
    const step = flightStep(before, { type: 'start', key: this.name });
    expect(step.runs).toBe(isFree);
    model.add(this.name);
    real.flights = step.flights;
    agree(model, real);
  }
  toString() {
    return `tap(${this.name})`;
  }
}

class Reply {
  constructor(name) {
    this.name = name;
  }
  check(model) {
    return model.has(this.name);
  }
  run(model, real) {
    const step = flightStep(real.flights, { type: 'end', key: this.name });
    expect(step.runs).toBe(false);
    model.delete(this.name);
    real.flights = step.flights;
    agree(model, real);
  }
  toString() {
    return `reply(${this.name})`;
  }
}

function agree(model, real) {
  expect([...real.flights].sort()).toEqual([...model].sort());
}

describe('the actions in flight', () => {
  it('match a set of keys in each order of taps and replies', () => {
    const commands = fc.commands([key.map((k) => new Tap(k)), key.map((k) => new Reply(k))]);
    fc.assert(
      fc.property(commands, (cmds) => {
        fc.modelRun(() => ({ model: new Set(), real: { flights: [] } }), cmds);
      }),
    );
  });

  it('run 1 time for 2 fast taps, and again after the reply', async () => {
    const flights = new InFlight();
    const replies = [];
    const action = () => new Promise((resolve) => replies.push(resolve));
    const first = flights.run('done:a', action);
    expect(await flights.run('done:a', action)).toBeUndefined();
    const other = flights.run('done:b', action);
    expect(replies.length).toBe(2);
    replies[0]('one');
    replies[1]('two');
    expect([await first, await other]).toEqual(['one', 'two']);
    void flights.run('done:a', action);
    expect(replies.length).toBe(3);
  });

  it('hold the key for some time after the tap', async () => {
    vi.useFakeTimers();
    try {
      const flights = new InFlight();
      const slow = () => new Promise((resolve) => setTimeout(() => resolve('slow'), 300));
      const first = flights.run('a', slow, 1000);
      await vi.advanceTimersByTimeAsync(300);
      expect(await first).toBe('slow');
      await vi.advanceTimersByTimeAsync(699);
      expect(await flights.run('a', async () => 1, 1000)).toBeUndefined();
      await vi.advanceTimersByTimeAsync(1);
      expect(await flights.run('a', async () => 1, 1000)).toBe(1);
      // An error ends the key at once, and so does a reply that took longer.
      const bad = () => Promise.reject(new Error('no'));
      await expect(flights.run('b', bad, 1000)).rejects.toThrow('no');
      const late = flights.run('b', slow, 200);
      await vi.advanceTimersByTimeAsync(300);
      await late;
      expect(await flights.run('b', async () => 2)).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('start again after an error', async () => {
    const flights = new InFlight();
    await expect(flights.run('a', () => Promise.reject(new Error('no')))).rejects.toThrow('no');
    expect(await flights.run('a', async () => 1)).toBe(1);
  });
});
