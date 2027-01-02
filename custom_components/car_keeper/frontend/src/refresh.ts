// The live refresh of the tab, as a pure state machine: when to read the state with
// `get_state`, and when to subscribe to the change messages of the store. The tab runs
// the effects that `refreshStep` returns and sends the result back as an event. Nothing
// here reads the DOM or the network, so the unit tests, a fast-check model test and the
// mutation gate cover it.

/**
 * The subscription to the change messages. `cancel` is a subscribe call that is still
 * pending after the tab left the document: the tab closes it when it resolves.
 */
export type SubState = 'none' | 'pending' | 'open' | 'cancel';

export interface RefreshState {
  /** The tab has a `hass` object, so it can read and subscribe. */
  hass: boolean;
  /** The tab element is in the document. */
  connected: boolean;
  sub: SubState;
  /** 1 `get_state` call is in flight. There is never more than 1. */
  loading: boolean;
  /** A change came during the load in flight, so 1 more load follows it. */
  dirty: boolean;
}

export type RefreshEvent =
  | { type: 'hass' }
  | { type: 'connected' }
  | { type: 'disconnected' }
  /** The store changed: a change message, or a service call of the tab. */
  | { type: 'changed' }
  /** The `get_state` call in flight is done, with a reply or an error. */
  | { type: 'loaded' }
  /**
   * The connection to Home Assistant is back. The library opened the subscription again,
   * but the server sends no message for a change that came while it was away.
   */
  | { type: 'reconnected' }
  | { type: 'subscribed' }
  | { type: 'subscribeFailed' };

export type RefreshEffect = 'load' | 'subscribe' | 'unsubscribe';

export interface RefreshStep {
  state: RefreshState;
  effects: RefreshEffect[];
}

export function refreshStart(): RefreshState {
  return { hass: false, connected: false, sub: 'none', loading: false, dirty: false };
}

/** Start a load, or mark the load in flight as stale. */
function load(state: RefreshState, effects: RefreshEffect[]): RefreshState {
  if (state.loading) return { ...state, dirty: true };
  effects.push('load');
  return { ...state, loading: true, dirty: false };
}

/** Subscribe, or keep the pending subscribe call that the tab marked to cancel. */
function subscribe(state: RefreshState, effects: RefreshEffect[]): RefreshState {
  if (state.sub === 'cancel') return { ...state, sub: 'pending' };
  if (state.sub !== 'none') return state;
  effects.push('subscribe');
  return { ...state, sub: 'pending' };
}

/** The next state of the refresh, and the effects that the tab runs in order. */
export function refreshStep(state: RefreshState, event: RefreshEvent): RefreshStep {
  const effects: RefreshEffect[] = [];
  let next = state;
  switch (event.type) {
    case 'hass':
      if (state.hass) break;
      next = load({ ...state, hass: true }, effects);
      if (next.connected) next = subscribe(next, effects);
      break;
    case 'connected':
      // The tab missed each change while it was out of the document: read again.
      next = { ...state, connected: true };
      if (next.hass) next = subscribe(load(next, effects), effects);
      break;
    case 'disconnected':
      next = { ...state, connected: false };
      if (state.sub === 'open') {
        effects.push('unsubscribe');
        next = { ...next, sub: 'none' };
      } else if (state.sub === 'pending') {
        next = { ...next, sub: 'cancel' };
      }
      break;
    case 'changed':
      if (state.hass) next = load(state, effects);
      break;
    case 'reconnected':
      // A subscribe call that failed before gets a second try.
      if (state.hass && state.connected) next = subscribe(load(state, effects), effects);
      break;
    case 'loaded':
      next = { ...state, loading: false };
      if (state.dirty) next = load(next, effects);
      break;
    case 'subscribed':
      // A change before the subscription opened sent no message, so read once more.
      if (state.sub === 'pending') next = load({ ...state, sub: 'open' }, effects);
      if (state.sub === 'cancel') {
        effects.push('unsubscribe');
        next = { ...state, sub: 'none' };
      }
      break;
    case 'subscribeFailed':
      if (state.sub === 'pending' || state.sub === 'cancel') next = { ...state, sub: 'none' };
      break;
  }
  return { state: next, effects };
}

/** No load is in flight and no change waits for one. */
export function refreshIdle(state: RefreshState): boolean {
  return !state.loading && !state.dirty;
}
