// A fast-check model test of `LiveState` (`live.ts`), the part that runs the refresh
// machine against the websocket API.
//
// The fake connection keeps each call open until a command answers it: a reply, an error,
// or a lost connection. The host shows a state and an error as the tab and the cards do.
// After each command the invariants must hold, and at the end each call gets its answer.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { LiveState } from '../src/live.ts';

/** Let the promises of 1 command settle. */
const settle = async () => {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
};

class World {
  constructor() {
    this.version = 0; // The version of the store.
    this.reads = []; // The `get_state` calls in flight.
    this.subscribes = []; // The subscribe calls in flight.
    this.open = new Set(); // The open subscriptions.
    this.ready = new Set(); // The listeners for a reconnect.
    this.started = 0; // The count of the reads that started.
    this.ended = 0; // The number of the last read that ended.
    this.reloads = []; // Each `reload()` call.
    this.hass = undefined;
    this.inDocument = false;
    this.subscribeFailed = false;
    // What the host shows.
    this.shown = undefined;
    this.error = '';
    this.renders = 0;
    const defer = (list, entry) =>
      new Promise((resolve, reject) => list.push({ ...entry, resolve, reject }));
    this.connection = {
      sendMessagePromise: () => {
        this.started += 1;
        return defer(this.reads, { version: this.version, number: this.started });
      },
      subscribeMessage: (cb) => {
        this.subscribeFailed = false;
        return defer(this.subscribes, { cb });
      },
      addEventListener: (event, cb) => event === 'ready' && this.ready.add(cb),
      removeEventListener: (event, cb) => event === 'ready' && this.ready.delete(cb),
    };
    this.live = new LiveState({
      hass: () => this.hass,
      onState: (state) => {
        this.shown = state.version;
        this.error = '';
      },
      onError: (err) => {
        this.error = err.message;
      },
      onDone: () => {
        this.renders += 1;
      },
    });
  }

  reply(ok) {
    const read = this.reads.shift();
    this.ended = read.number;
    if (ok) read.resolve({ version: read.version });
    else read.reject(new Error('read'));
  }

  subscribed(ok) {
    const call = this.subscribes.shift();
    if (!ok) {
      this.subscribeFailed = true;
      call.reject(new Error('subscribe'));
      return;
    }
    this.open.add(call);
    call.resolve(() => this.open.delete(call));
  }
}

const cmd = (name, check, run) =>
  fc.constant({
    check,
    run: async (_model, w) => {
      await run(w);
      await settle();
      invariants(w);
    },
    toString: () => name,
  });

function invariants(w) {
  expect(w.reads.length).toBeLessThanOrEqual(1);
  expect(w.open.size + w.subscribes.length).toBeLessThanOrEqual(1);
  expect(w.ready.size).toBe(w.hass && w.inDocument ? 1 : 0);
  for (const reload of w.reloads) {
    // A reload ends only after a read that started after the call.
    if (reload.done && reload.hass) expect(w.ended).toBeGreaterThan(reload.started);
  }
  // With no read in flight, no caller waits.
  if (!w.reads.length) for (const reload of w.reloads) expect(reload.done).toBe(true);
}

// The commands read the world itself, so the model of `fc.commands` is empty.
const always = () => true;
const when = (test, run) => (w) => (test(w) ? run(w) : undefined);

const commands = [
  cmd('hass', always, when((w) => !w.hass, (w) => {
    w.hass = { connection: w.connection };
    w.live.hass();
  })),
  cmd('enter', always, when((w) => !w.inDocument, (w) => {
    w.inDocument = true;
    w.live.connected();
  })),
  cmd('leave', always, when((w) => w.inDocument, (w) => {
    w.inDocument = false;
    w.live.disconnected();
  })),
  cmd('store change', always, (w) => {
    w.version += 1;
    for (const call of w.open) call.cb({ type: 'changed' });
  }),
  cmd('reload', always, (w) => {
    w.version += 1;
    const reload = { started: w.started, done: false, hass: Boolean(w.hass) };
    w.reloads.push(reload);
    void w.live.reload().then(() => {
      reload.done = true;
    });
  }),
  cmd('reply', always, when((w) => w.reads.length, (w) => w.reply(true))),
  cmd('read fails', always, when((w) => w.reads.length, (w) => w.reply(false))),
  cmd('subscribed', always, when((w) => w.subscribes.length, (w) => w.subscribed(true))),
  cmd('subscribe fails', always, when((w) => w.subscribes.length, (w) => w.subscribed(false))),
  cmd('connection lost and back', always, async (w) => {
    // A call in flight fails. A change in this time sends no message.
    if (w.reads.length) w.reply(false);
    await settle();
    w.version += 1;
    for (const cb of [...w.ready]) cb();
  }),
];

describe('LiveState', () => {
  it('ends each reload after its own read, and shows the newest state with no old error', async () => {
    await fc.assert(
      fc.asyncProperty(fc.commands(commands, { maxCommands: 40 }), async (cmds) => {
        const w = new World();
        await fc.asyncModelRun(() => ({ model: {}, real: w }), cmds);
        for (let i = 0; i < 20 && (w.reads.length || w.subscribes.length); i += 1) {
          const read = w.reads.length > 0;
          if (w.subscribes.length) w.subscribed(true);
          await settle();
          if (read && w.reads.length) w.reply(true);
          await settle();
          if (read) expect(w.error).toBe('');
        }
        invariants(w);
        expect(w.reads).toEqual([]);
        expect(w.reloads.every((reload) => reload.done)).toBe(true);
        expect(w.renders).toBeGreaterThanOrEqual(w.ended);
        if (!w.inDocument) expect(w.open.size).toBe(0);
        if (w.inDocument && w.hass && !w.subscribeFailed) {
          expect(w.open.size).toBe(1);
          // The last read can be a failed one. The next good read clears the error.
          if (!w.error) expect(w.shown).toBe(w.version);
        }
      }),
      { numRuns: 300 },
    );
  });

  it('keeps a reload open until the read after the one in flight', async () => {
    const w = new World();
    w.hass = { connection: w.connection };
    w.live.hass();
    let done = false;
    void w.live.reload().then(() => {
      done = true;
    });
    w.reply(true);
    await settle();
    expect(done).toBe(false);
    w.reply(true);
    await settle();
    expect(done).toBe(true);
  });

  it('shows the error of a failed subscribe call until the next good read', async () => {
    const w = new World();
    w.hass = { connection: w.connection };
    w.live.connected();
    w.live.hass();
    w.reply(true);
    await settle();
    const before = w.renders;
    w.subscribed(false);
    await settle();
    expect(w.error).toBe('subscribe');
    expect(w.renders).toBe(before + 1);
    // The reconnect reads and subscribes again.
    for (const cb of [...w.ready]) cb();
    expect([w.reads.length, w.subscribes.length]).toEqual([1, 1]);
    w.reply(true);
    await settle();
    expect([w.error, w.shown]).toEqual(['', 0]);
  });
});
