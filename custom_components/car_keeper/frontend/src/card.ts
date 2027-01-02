// The dashboard cards. Every user can add them. The garage card shows each car with
// its odometer and its next job. The car card shows 1 car: it types a reading and
// marks a job done, and has no other control. With `max_height` (pixels) the list
// scrolls inside the card; with no `max_height` the card grows with its content.
// `min_height` (pixels) keeps the card at least that tall.
import { call, type Hass, type State } from './api';
import { Press, renderKeepFocus } from './dom';
import { LiveState } from './live';
import { setLanguage, t } from './i18n';
import { carRows, distance, itemRows, nextItem, type Rec } from './model';
import { CARD_STYLES } from './styles';
import { escapeHTML as e, notify } from './utils';
import { limitText } from './views';

export const GARAGE_CARD_TAG = 'car-keeper-garage-card';
export const CAR_CARD_TAG = 'car-keeper-car-card';

export interface CardConfig {
  type: string;
  title?: string;
  car_id?: string;
  max_height?: number;
  min_height?: number;
}

/** The checked config of a card. A bad `max_height` or `min_height` throws. */
export function cleanConfig(config: CardConfig | undefined, needsCar: boolean): CardConfig {
  if (!config || typeof config !== 'object') throw new Error(t('card.invalid_config'));
  const out: CardConfig = { ...config };
  if (out.max_height !== undefined) {
    const h = Number(out.max_height);
    if (!Number.isFinite(h) || h <= 0) throw new Error(t('card.invalid_max_height'));
    out.max_height = h;
  }
  if (out.min_height !== undefined) {
    const h = Number(out.min_height);
    const above = out.max_height !== undefined && h > out.max_height;
    if (!Number.isFinite(h) || h <= 0 || above) throw new Error(t('card.invalid_min_height'));
    out.min_height = h;
  }
  if (needsCar && !out.car_id) throw new Error(t('card.need_car'));
  return out;
}

function chip(status: string): string {
  const key = ['ok', 'soon', 'overdue'].includes(status) ? status : 'ok';
  return `<span class="ck-chip ${key}" data-status="${key}">${e(t(`status.${key}`))}</span>`;
}

/** How long the message with Undo stays after Done, in ms. */
export const UNDO_MS = 10_000;

abstract class BaseCard extends HTMLElement {
  protected _hass?: Hass;
  protected _config: CardConfig = { type: '' };
  protected _state?: State;
  /** The result of the last action of the user. */
  protected _message = '';
  /** The error of the last read. A good read clears it. */
  private _error = '';
  private _press?: Press;
  protected _live = new LiveState({
    hass: () => this._hass,
    onState: (state) => {
      this._before(state);
      this._state = state;
      this._error = '';
    },
    onError: (err) => {
      this._error = String((err as { message?: string })?.message ?? err);
    },
    onDone: () => this._render(),
  });

  set hass(hass: Hass) {
    const first = !this._hass;
    this._hass = hass;
    setLanguage(hass.language);
    if (first) this._live.hass();
  }

  getCardSize(): number {
    return 3;
  }

  connectedCallback(): void {
    this._live.connected();
    if (!this.shadowRoot) {
      const root = this.attachShadow({ mode: 'open' });
      this._press = new Press(root, () => this._render());
      root.addEventListener('click', (ev) => void this._onClick(ev));
    }
    this._render();
  }

  disconnectedCallback(): void {
    this._live.disconnected();
    this._press?.stop();
  }

  protected _scroll(inner: string): string {
    const { max_height: max, min_height: min } = this._config;
    if (!max && !min) return inner;
    const style = [max ? `max-height:${max}px` : '', min ? `min-height:${min}px` : '']
      .filter(Boolean)
      .join(';');
    return `<div class="${max ? 'ck-scroll' : 'ck-grow'}" style="${style}">${inner}</div>`;
  }

  protected async _onClick(_ev: Event): Promise<void> {
    /* the garage card has no control */
  }

  /** The card gets a new state. */
  protected _before(_state: State): void {
    /* the garage card has no typed text */
  }

  /** The content for a state that the card has. */
  protected abstract _body(state: State): string;

  /**
   * The content, with the error of a failed read above it. With no state yet, only the
   * error or the loading text: an empty list would say that there is no car.
   */
  private _content(): string {
    const error = this._error
      ? `<div class="ck-error" role="alert">${e(t('error.title'))}: ${e(this._error)}</div>`
      : '';
    if (this._state) return error + this._body(this._state);
    return error || `<div class="ck-empty" role="status">${e(t('state.loading'))}</div>`;
  }

  protected _render(): void {
    const root = this.shadowRoot;
    if (!root || this._press?.hold()) return;
    const typed = root.querySelector<HTMLInputElement>('[data-k="odometer"]')?.value ?? '';
    renderKeepFocus(root, `<style>${CARD_STYLES}</style><ha-card>${this._content()}</ha-card>`, {
      prepare: (fresh) => {
        const input = fresh.querySelector<HTMLInputElement>('[data-k="odometer"]');
        if (input) input.value = typed;
      },
    });
  }
}

export class CarKeeperGarageCard extends BaseCard {
  setConfig(config: CardConfig): void {
    this._config = cleanConfig(config, false);
    this._render();
  }

  static getStubConfig(): CardConfig {
    return { type: `custom:${GARAGE_CARD_TAG}` };
  }

  protected _body(state: State): string {
    const title = this._config.title ?? t('card.garage_title');
    const rows = carRows(state)
      .map((car) => {
        const next = nextItem(state, car);
        return `<li class="ck-row-card" data-car="${e(car.id)}"><div class="ck-line">
          <span class="ck-name">${e(car.name)}</span>${chip(car.summary?.status ?? 'ok')}</div>
          <div class="ck-muted">${e(distance(car.odometer?.value, car.unit) || t('car.no_reading'))}${
            next ? ` · ${e(next.name)}: ${e(limitText(next, car.unit))}` : ''
          }</div></li>`;
      })
      .join('');
    const body = rows
      ? this._scroll(`<ul class="ck-list">${rows}</ul>`)
      : `<div class="ck-empty">${e(t('card.no_cars'))}</div>`;
    return `<h2 class="ck-title">${e(title)}</h2>${body}`;
  }
}

export class CarKeeperCarCard extends BaseCard {
  setConfig(config: CardConfig): void {
    this._config = cleanConfig(config, true);
    this._render();
  }

  static getStubConfig(): CardConfig {
    return { type: `custom:${CAR_CARD_TAG}`, car_id: '' };
  }

  private _car(): Rec | undefined {
    return this._state?.cars[this._config.car_id ?? ''];
  }

  /** A typed reading is in the unit that the car had, so a new unit takes it away. */
  protected _before(state: State): void {
    const unit = this._car()?.unit;
    const next = state.cars[this._config.car_id ?? '']?.unit;
    const input = this.shadowRoot?.querySelector<HTMLInputElement>('[data-k="odometer"]');
    if (!input?.value || !unit || !next || unit === next) return;
    input.value = '';
    this._message = t('toast.unit_changed');
  }

  protected async _onClick(ev: Event): Promise<void> {
    const target = (ev.target as HTMLElement).closest<HTMLElement>('[data-act]');
    const car = this._car();
    if (!target || !car || !this._hass) return;
    try {
      if (target.dataset.act === 'odometer') {
        const raw = this.shadowRoot?.querySelector<HTMLInputElement>('[data-k="odometer"]')?.value ?? '';
        const value = Number(raw);
        if (!raw.trim() || !Number.isFinite(value) || value < 0) {
          this._message = t('car.bad_reading');
        } else {
          await call(this._hass, 'set_odometer', { car_id: car.id, value });
          const input = this.shadowRoot?.querySelector<HTMLInputElement>('[data-k="odometer"]');
          if (input) input.value = '';
          this._message = t('toast.reading_saved');
        }
      } else if (target.dataset.act === 'done') {
        const id = target.dataset.id ?? '';
        const name = this._state?.items[id]?.name ?? '';
        const reply = await call(this._hass, 'log_service', { car_id: car.id, items: [id] });
        this._message = '';
        // The ID is the one of this tap, so a record that comes later is safe.
        notify(this, t('toast.job_done', { name }), UNDO_MS, {
          text: t('toast.undo'),
          action: () => void this._undo(reply.service.id),
        });
      }
    } catch (err) {
      this._message = String((err as { message?: string })?.message ?? err);
    }
    await this._live.reload();
  }

  /** Delete the record of a tap on Done, from Undo in the message. */
  private async _undo(serviceId: string): Promise<void> {
    this._message = '';
    try {
      await call(this._hass!, 'delete_service', { service_id: serviceId });
    } catch (err) {
      const { code, message } = err as { code?: string; message?: string };
      // The record can go before the tap on Undo, on another device. That is no fault.
      const isGone = code === 'service_not_found';
      notify(this, isGone ? t('toast.service_gone') : String(message ?? err), UNDO_MS);
    }
    await this._live.reload();
  }

  protected _body(state: State): string {
    const car = this._car();
    if (!car) return `<div class="ck-empty">${e(t('card.car_gone'))}</div>`;
    const title = this._config.title ?? car.name;
    const jobs = itemRows(state, car.id)
      .filter((item) => item.enabled !== false)
      .map(
        (item) => `<li class="ck-row-card" data-item="${e(item.id)}"><div class="ck-line">
          <span class="ck-name">${e(item.name)}</span>${chip(item.due?.status ?? 'ok')}</div>
          <div class="ck-line"><span class="ck-muted">${e(limitText(item, car.unit))}</span>
          <button class="ck-btn" data-act="done" data-id="${e(item.id)}" data-k="done-${e(item.id)}">${e(
            t('item.done'),
          )}</button></div></li>`,
      )
      .join('');
    return `<div class="ck-line"><h2 class="ck-title">${e(title)}</h2>${chip(car.summary?.status ?? 'ok')}</div>
      <div class="ck-big">${e(distance(car.odometer?.value, car.unit) || t('car.no_reading'))}</div>
      <div class="ck-line">
        <input data-k="odometer" type="number" min="0" step="0.1" inputmode="decimal"
          aria-label="${e(t('car.new_reading', { unit: car.unit }))}" placeholder="${e(
            t('car.new_reading', { unit: car.unit }),
          )}">
        <button class="ck-btn primary" data-act="odometer" data-k="save-odometer">${e(t('action.save'))}</button>
      </div>
      ${this._message ? `<p class="ck-muted" role="status">${e(this._message)}</p>` : ''}
      ${jobs ? this._scroll(`<ul class="ck-list">${jobs}</ul>`) : `<div class="ck-empty">${e(t('car.no_jobs'))}</div>`}`;
  }
}
