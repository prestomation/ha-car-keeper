// A fast-check model test of the refresh machine of the tab (`refresh.ts`).
//
// A small world runs the real `refreshStep`: a store with a version number, the
// `get_state` calls in flight, and the subscription calls. A random list of commands
// (a change of the store, a reply that comes back, a subscription that resolves, the tab
// that leaves or comes back to the document) runs, and after each command the invariants
// must hold. The world takes the truth from its own fakes, never from the fields of the
// machine.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { refreshIdle, refreshStart, refreshStep } from '../src/refresh.ts';

class World {
  constructor() {
    this.machine = refreshStart();
    this.version = 0; // The version of the store.
    this.shown = -1; // The version that the tab shows.
    this.inFlight = []; // The versions that the `get_state` calls in flight read.
    this.pendingSubs = 0; // The subscribe calls that did not resolve.
    this.openSubs = 0; // The subscriptions that are open on the server.
    this.maxInFlight = 0;
    this.departed = false; // The tab left the document and did not come back.
    this.subFailed = false; // The last subscribe call failed.
  }

  dispatch(event) {
    const { state, effects } = refreshStep(this.machine, event);
    this.machine = state;
    for (const effect of effects) {
      if (effect === 'load') this.inFlight.push(this.version);
      else if (effect === 'subscribe') {
        this.pendingSubs += 1;
        this.subFailed = false;
      }
      else this.openSubs -= 1;
    }
    this.maxInFlight = Math.max(this.maxInFlight, this.inFlight.length);
  }

  /** The tab is in the document, has `hass`, and its subscription is open. */
  live() {
    return this.machine.connected && this.machine.hass && this.openSubs === 1;
  }
}

const cmd = (name, check, run) => ({ check, run, toString: () => name });

const commands = [
  fc.constant(cmd('hass', () => true, (w) => w.dispatch({ type: 'hass' }))),
  fc.constant(
    cmd('connect', (w) => !w.machine.connected, (w) => {
      w.departed = false;
      w.dispatch({ type: 'connected' });
    }),
  ),
  fc.constant(
    cmd('disconnect', (w) => w.machine.connected, (w) => {
      w.departed = true;
      w.dispatch({ type: 'disconnected' });
    }),
  ),
  fc.constant(
    cmd('store change', () => true, (w) => {
      w.version += 1;
      // The server sends a change message on each open subscription.
      if (w.openSubs > 0) w.dispatch({ type: 'changed' });
    }),
  ),
  fc.constant(cmd('service call', () => true, (w) => {
    w.version += 1;
    w.dispatch({ type: 'changed' });
  })),
  fc.constant(
    cmd('reply', (w) => w.inFlight.length > 0, (w) => {
      w.shown = w.inFlight.shift();
      w.dispatch({ type: 'loaded' });
    }),
  ),
  fc.constant(
    // The library opens the subscription again, and the server sends no message for a
    // change that came while the connection was away.
    cmd('reconnect after a change', () => true, (w) => {
      w.version += 1;
      w.dispatch({ type: 'reconnected' });
    }),
  ),
  fc.constant(
    cmd('subscribed', (w) => w.pendingSubs > 0, (w) => {
      w.pendingSubs -= 1;
      w.openSubs += 1;
      w.dispatch({ type: 'subscribed' });
    }),
  ),
  fc.constant(
    cmd('subscribe fails', (w) => w.pendingSubs > 0, (w) => {
      w.pendingSubs -= 1;
      w.subFailed = true;
      w.dispatch({ type: 'subscribeFailed' });
    }),
  ),
];

/** A new tab that is in the document. */
const inDocument = () => refreshStep(refreshStart(), { type: 'connected' }).state;

/** Let every call in flight finish, in order. */
function settle(w) {
  for (let i = 0; i < 50 && (w.inFlight.length || w.pendingSubs); i += 1) {
    if (w.pendingSubs) {
      w.pendingSubs -= 1;
      w.openSubs += 1;
      w.dispatch({ type: 'subscribed' });
    } else {
      w.shown = w.inFlight.shift();
      w.dispatch({ type: 'loaded' });
    }
  }
}

describe('refresh machine', () => {
  it('keeps at most 1 load in flight, and shows the newest state when it is idle', async () => {
    await fc.assert(
      fc.property(fc.commands(commands, { maxCommands: 40 }), (cmds) => {
        const w = new World();
        for (const c of cmds) {
          if (!c.check(w)) continue;
          c.run(w);
          expect(w.inFlight.length).toBeLessThanOrEqual(1);
          expect(w.openSubs + w.pendingSubs).toBeLessThanOrEqual(1);
          expect(w.openSubs).toBeGreaterThanOrEqual(0);
          // The machine is idle only when no call is in flight.
          expect(refreshIdle(w.machine)).toBe(w.inFlight.length === 0 && !w.machine.dirty);
          // An idle tab that gets each change shows the newest version.
          if (w.live() && refreshIdle(w.machine) && w.shown >= 0) expect(w.shown).toBe(w.version);
        }
        settle(w);
        expect(w.inFlight).toEqual([]);
        // A tab out of the document keeps no subscription open.
        if (!w.machine.connected) expect(w.openSubs).toBe(0);
        // A tab in the document with hass is live and shows the newest state, unless
        // its last subscribe call failed.
        if (w.machine.connected && w.machine.hass && !w.subFailed) {
          expect(w.openSubs).toBe(1);
          expect(w.shown).toBe(w.version);
        }
        // A tab with `hass` that read the state once shows the newest version that a
        // change it heard of announced.
        if (w.live()) expect(w.shown).toBe(w.version);
      }),
    );
  });

  it('reads the state when it gets hass, and does not read before', () => {
    let s = refreshStart();
    let step = refreshStep(s, { type: 'changed' });
    expect(step.effects).toEqual([]);
    step = refreshStep(refreshStep(step.state, { type: 'connected' }).state, { type: 'hass' });
    expect(step.effects).toEqual(['load', 'subscribe']);
    s = step.state;
    expect(s).toMatchObject({ hass: true, loading: true, sub: 'pending' });
    // A second hass object starts no second load.
    expect(refreshStep(s, { type: 'hass' }).effects).toEqual([]);
  });

  it('turns 2 changes during a load into exactly 1 more load', () => {
    let s = refreshStep(refreshStart(), { type: 'hass' }).state;
    s = refreshStep(s, { type: 'changed' }).state;
    const second = refreshStep(s, { type: 'changed' });
    expect(second.effects).toEqual([]);
    expect(second.state.dirty).toBe(true);
    const after = refreshStep(second.state, { type: 'loaded' });
    expect(after.effects).toEqual(['load']);
    expect(after.state).toMatchObject({ loading: true, dirty: false });
    const last = refreshStep(after.state, { type: 'loaded' });
    expect(last.effects).toEqual([]);
    expect(refreshIdle(last.state)).toBe(true);
  });

  it('closes an open subscription when the tab leaves the document', () => {
    let s = refreshStep(refreshStart(), { type: 'connected' }).state;
    s = refreshStep(s, { type: 'hass' }).state;
    s = refreshStep(s, { type: 'subscribed' }).state;
    expect(s.sub).toBe('open');
    const out = refreshStep(s, { type: 'disconnected' });
    expect(out.effects).toEqual(['unsubscribe']);
    expect(out.state).toMatchObject({ connected: false, sub: 'none' });
  });

  it('reads once more when the subscription opens', () => {
    // A change between the first read and the open subscription sends no message.
    let s = refreshStep(inDocument(), { type: 'hass' }).state;
    const during = refreshStep(s, { type: 'subscribed' });
    expect(during.effects).toEqual([]);
    expect(during.state.dirty).toBe(true);
    s = refreshStep(refreshStep(inDocument(), { type: 'hass' }).state, { type: 'loaded' }).state;
    const after = refreshStep(s, { type: 'subscribed' });
    expect(after.effects).toEqual(['load']);
  });

  it('closes a subscription that resolves after the tab left the document', () => {
    let s = refreshStep(refreshStart(), { type: 'connected' }).state;
    s = refreshStep(s, { type: 'hass' }).state;
    s = refreshStep(s, { type: 'disconnected' }).state;
    expect(s.sub).toBe('cancel');
    const late = refreshStep(s, { type: 'subscribed' });
    expect(late.effects).toEqual(['unsubscribe']);
    expect(late.state.sub).toBe('none');
    expect(refreshStep(s, { type: 'subscribeFailed' }).state.sub).toBe('none');
  });

  it('subscribes again and reads again when the tab comes back', () => {
    let s = refreshStep(refreshStart(), { type: 'connected' }).state;
    s = refreshStep(s, { type: 'hass' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    s = refreshStep(s, { type: 'subscribed' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    s = refreshStep(s, { type: 'disconnected' }).state;
    const back = refreshStep(s, { type: 'connected' });
    expect(back.effects).toEqual(['load', 'subscribe']);
    expect(back.state).toMatchObject({ connected: true, sub: 'pending', loading: true });
  });

  it('keeps a pending subscribe call when the tab comes back before it resolves', () => {
    let s = refreshStep(refreshStart(), { type: 'connected' }).state;
    s = refreshStep(s, { type: 'hass' }).state;
    s = refreshStep(s, { type: 'disconnected' }).state;
    const back = refreshStep(s, { type: 'connected' });
    expect(back.effects).not.toContain('subscribe');
    expect(back.state.sub).toBe('pending');
  });

  it('reads again after a reconnect, and subscribes again after a failed call', () => {
    let s = refreshStep(inDocument(), { type: 'hass' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    s = refreshStep(s, { type: 'subscribed' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    expect(refreshStep(s, { type: 'reconnected' }).effects).toEqual(['load']);
    const failed = { ...s, sub: 'none' };
    expect(refreshStep(failed, { type: 'reconnected' }).effects).toEqual(['load', 'subscribe']);
    // An element with no hass, or out of the document, does nothing.
    for (const away of [{ hass: false }, { connected: false }]) {
      const still = { ...s, ...away };
      expect(refreshStep(still, { type: 'reconnected' })).toEqual({ state: still, effects: [] });
    }
  });

  it('waits for the document before it subscribes', () => {
    const early = refreshStep(refreshStart(), { type: 'hass' });
    expect(early.effects).toEqual(['load']);
    expect(early.state.sub).toBe('none');
  });

  it('starts idle, out of the document, with no hass and no subscription', () => {
    expect(refreshStart()).toEqual({
      hass: false,
      connected: false,
      sub: 'none',
      loading: false,
      dirty: false,
    });
    expect(refreshIdle(refreshStart())).toBe(true);
  });

  it('ignores a second hass object and a second connect', () => {
    let s = refreshStep(inDocument(), { type: 'hass' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    s = refreshStep(s, { type: 'subscribed' }).state;
    s = refreshStep(s, { type: 'loaded' }).state;
    expect(refreshStep(s, { type: 'hass' })).toEqual({ state: s, effects: [] });
    const again = refreshStep(s, { type: 'connected' });
    expect(again.effects).toEqual(['load']);
    expect(again.state.sub).toBe('open');
  });

  it('leaves the document with no subscription and changes nothing else', () => {
    const s = refreshStep(refreshStep(refreshStart(), { type: 'hass' }).state, { type: 'connected' }).state;
    const away = refreshStep({ ...s, sub: 'none' }, { type: 'disconnected' });
    expect(away.effects).toEqual([]);
    expect(away.state.sub).toBe('none');
  });

  it('keeps an open subscription when a stray failure comes', () => {
    let s = refreshStep(inDocument(), { type: 'hass' }).state;
    s = refreshStep(s, { type: 'subscribed' }).state;
    expect(refreshStep(s, { type: 'subscribeFailed' }).state.sub).toBe('open');
  });

  it('forgets a subscription that failed', () => {
    let s = refreshStep(inDocument(), { type: 'hass' }).state;
    s = refreshStep(s, { type: 'subscribeFailed' }).state;
    expect(s.sub).toBe('none');
    expect(refreshStep(s, { type: 'subscribed' }).state.sub).toBe('none');
  });
});
