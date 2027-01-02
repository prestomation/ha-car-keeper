// The live state of the tab and the cards: it runs the refresh machine of refresh.ts
// against the websocket API. The element gives the hass object and gets each state and
// each error back. The rules of when to read and when to subscribe are in refresh.ts.
import { getState, subscribe, type Hass, type HassConnection, type State } from './api';
import { refreshIdle, refreshStart, refreshStep, type RefreshEvent, type RefreshState } from './refresh';

export interface LiveHooks {
  hass(): Hass | undefined;
  /** A `get_state` reply. */
  onState(state: State): void;
  /** A failed read or subscribe call. */
  onError(err: unknown): void;
  /** After each read, with a reply or an error. */
  onDone(): void;
}

export class LiveState {
  private _machine: RefreshState = refreshStart();
  private _unsub?: () => void;
  /** The callers that wait for a load that started after their change. */
  private _waiters: (() => void)[] = [];
  /** The connection with the listener for a reconnect. */
  private _heard?: HassConnection;
  private _onReady = (): void => this._dispatch({ type: 'reconnected' });

  constructor(private readonly _hooks: LiveHooks) {}

  /** The first hass object of the element. */
  hass(): void {
    this._dispatch({ type: 'hass' });
    this._listen();
  }

  connected(): void {
    this._dispatch({ type: 'connected' });
    this._listen();
  }

  disconnected(): void {
    this._dispatch({ type: 'disconnected' });
    this._heard?.removeEventListener('ready', this._onReady);
    this._heard = undefined;
  }

  /** Hear the connection when it comes back, while the element is in the document. */
  private _listen(): void {
    if (this._heard || !this._machine.connected || !this._machine.hass) return;
    this._heard = (this._hooks.hass() as Hass).connection;
    this._heard.addEventListener('ready', this._onReady);
  }

  /** Read the state again, and wait for a load that started after this call. */
  reload(): Promise<void> {
    const done = new Promise<void>((resolve) => this._waiters.push(resolve));
    this._dispatch({ type: 'changed' });
    return done;
  }

  private _dispatch(event: RefreshEvent): void {
    const { state, effects } = refreshStep(this._machine, event);
    this._machine = state;
    for (const effect of effects) {
      if (effect === 'load') void this._fetch();
      else if (effect === 'subscribe') void this._subscribe();
      else {
        this._unsub?.();
        this._unsub = undefined;
      }
    }
    if (refreshIdle(this._machine)) {
      const waiters = this._waiters;
      this._waiters = [];
      for (const done of waiters) done();
    }
  }

  /** The 1 `get_state` call in flight. The machine starts the next one after it. */
  private async _fetch(): Promise<void> {
    try {
      this._hooks.onState(await getState(this._hooks.hass() as Hass));
    } catch (err) {
      this._hooks.onError(err);
    }
    this._hooks.onDone();
    this._dispatch({ type: 'loaded' });
  }

  private async _subscribe(): Promise<void> {
    try {
      this._unsub = await subscribe(this._hooks.hass() as Hass, () =>
        this._dispatch({ type: 'changed' }),
      );
      this._dispatch({ type: 'subscribed' });
    } catch (err) {
      this._hooks.onError(err);
      this._hooks.onDone();
      this._dispatch({ type: 'subscribeFailed' });
    }
  }
}
