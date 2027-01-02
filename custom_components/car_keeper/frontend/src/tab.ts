// The Cars tab of the Home Keeper panel. The panel sets `hass`, `narrow`, `route`
// and `host`. The tab moves only with `host.navigate`. The `route` setter is the
// only place that changes the view.
import { call, getAssets, type Hass, type State } from './api';
import { LiveState } from './live';
import { inputComplete, Press, renderKeepFocus } from './dom';
import { closeQuestion, confirmDestructive, dialogControls, dialogKey, questionOpen } from './dialog';
import { draftsStart, draftsStep, textLost, type DraftEvent, type DraftValue } from './drafts';
import { formatDate, setLanguage, t, tn } from './i18n';
import {
  addData,
  addError,
  addReduce,
  addStart,
  carData,
  carRecordCounts,
  correctData,
  itemData,
  logData,
  logError,
  logReduce,
  logStart,
  newItemData,
  itemRows,
  readingData,
  serviceData,
  settingsData,
  starterJobs,
  type AddForm,
  type LogForm,
  type Rec,
} from './model';
import { partRows, partsData } from './parts';
import { TAB_STYLES } from './styles';
import { addView, detailView, garageView, logDialog, settingsView } from './views';
import { buildPath, escapeHTML, parseRoute, routeTo, type Route } from './utils';

/** The actions that send or check the typed values. */
const SAVES = /^odometer$|-save$|^add-next$/;

interface Host {
  apiVersion: number;
  navigate(path: string, opts?: { replace?: boolean }): void;
  showToast(text: string): void;
  applianceLink?(assetId: string): string;
}

function errorText(err: unknown): string {
  return String((err as { message?: string })?.message ?? err);
}

export class HomeKeeperCarsTab extends HTMLElement {
  private _hass?: Hass;
  private _route: Route = parseRoute('');
  private _state?: State;
  private _error = '';
  private _live = new LiveState({
    hass: () => this._hass,
    onState: (state) => {
      this._state = state;
      this._error = '';
      this._checkUnit();
    },
    onError: (err) => {
      this._error = errorText(err);
    },
    onDone: () => this._render(),
  });
  /** The open forms, with the typed text that is not saved yet. */
  private _drafts = draftsStart();
  /** The appliances of Home Keeper, from the last time that a job form opened. */
  private _assets?: Rec[];
  private _log?: LogForm;
  private _logError = '';
  private _add?: AddForm;
  private _addError = '';
  /** The Log service dialog was in the last render. */
  private _logShown = false;
  /** The `data-k` of the button that opened the Log service dialog. */
  private _opener = '';
  private _press?: Press;
  host?: Host;
  narrow = false;

  set hass(hass: Hass) {
    const first = !this._hass;
    this._hass = hass;
    setLanguage(hass.language);
    if (first) this._live.hass();
  }

  set route(route: { path: string }) {
    const next = parseRoute(route?.path ?? '');
    // A question is about the page that it opened on.
    if (this.shadowRoot && buildPath(next) !== buildPath(this._route)) closeQuestion(this.shadowRoot);
    this._draft({ type: 'page', page: `${next.view}:${next.id}` });
    if (!next.log) this._log = undefined;
    if (next.view !== 'add') this._add = undefined;
    this._route = next;
    this._checkUnit();
    this._render();
  }

  connectedCallback(): void {
    this._live.connected();
    document.addEventListener('keydown', this._onKey);
    if (!this.shadowRoot) {
      const root = this.attachShadow({ mode: 'open' });
      this._press = new Press(root, () => this._render());
      root.addEventListener('click', (ev) => this._onClick(ev));
      root.addEventListener('input', (ev) => this._onInput(ev));
      root.addEventListener('change', (ev) => this._onInput(ev));
    }
    this._render();
  }

  disconnectedCallback(): void {
    this._live.disconnected();
    this._press?.stop();
    document.removeEventListener('keydown', this._onKey);
    if (this.shadowRoot) closeQuestion(this.shadowRoot);
  }

  /** The keys of the Log service dialog. An open question has its own keys. */
  private _onKey = (ev: KeyboardEvent): void => {
    const root = this.shadowRoot;
    const dialog = root?.querySelector('[data-log]');
    if (!root || !dialog || questionOpen(root)) return;
    dialogKey(root, dialog, ev, () => this._closeLog());
  };

  private _closeLog(): void {
    this._go(routeTo('car', this._route.id), true);
  }

  private _draft(event: DraftEvent): void {
    this._drafts = draftsStep(this._drafts, event);
  }

  /**
   * Another admin can change the unit of the car while a form is open. The typed
   * distances are in the old unit, so they go away, with a message.
   */
  private _checkUnit(): void {
    const car = this._route.view === 'car' ? this._state?.cars[this._route.id] : undefined;
    if (!car) return;
    const before = this._drafts;
    this._draft({ type: 'unit', unit: car.unit });
    if (!before.unit || before.unit === car.unit) return;
    let lost = textLost(before, this._drafts);
    if (this._log) {
      this._log = logReduce(this._log, {
        type: 'set',
        field: 'reading',
        value: String(car.odometer?.value ?? ''),
      });
      lost = true;
    }
    if (lost) this.host?.showToast(t('toast.unit_changed'));
  }

  /** Read the state again, and wait for a load that started after this call. */
  private _reload(): Promise<void> {
    return this._live.reload();
  }

  /** Read the parts for a job form. A failed read keeps the last parts. */
  private async _readAssets(): Promise<void> {
    const assets = this._hass && (await getAssets(this._hass));
    if (!assets) return;
    this._assets = assets;
    this._render();
  }

  private _go(route: Route, replace = false): void {
    this.host?.navigate(buildPath(route), { replace });
  }

  private async _run(service: string, data: Rec, done?: string): Promise<Rec | undefined> {
    if (!this._hass) return undefined;
    try {
      const reply = await call(this._hass, service, data);
      if (done) this.host?.showToast(done);
      await this._reload();
      return reply ?? {};
    } catch (err) {
      this.host?.showToast(errorText(err));
      return undefined;
    }
  }

  /**
   * Save the draft of *form*. The form closes when the service call and the next read
   * are done. An error shows in the form, which keeps the typed text. With no form, it
   * shows as a toast.
   */
  private async _save(form: string, service: string, data: Rec, done: string): Promise<void> {
    if (this._drafts.forms[form]?.sent) return;
    this._draft({ type: 'save', form });
    const draft = this._drafts.forms[form];
    try {
      await call(this._hass!, service, data);
      this.host?.showToast(done);
      await this._reload();
      this._draft({ type: 'saved', form, id: draft.id });
    } catch (err) {
      if (this._drafts.forms[form]?.id !== draft.id) this.host?.showToast(errorText(err));
      this._draft({ type: 'failed', form, id: draft.id, error: errorText(err) });
    }
    this._render();
  }

  /** Show an error that the tab found before a call. */
  private _refuse(form: string, error: string): void {
    this._draft({ type: 'refused', form, error });
    this._render();
  }

  /**
   * Chrome sends no event when the user deletes the last part of a date. So each date
   * field that is empty now, and was not, goes to its form before a save and a render.
   */
  private _takeEmptied(root: ShadowRoot): void {
    for (const el of root.querySelectorAll<HTMLInputElement>('input[type="date"]')) {
      if (el.value || el.validity.badInput) continue;
      const form = el.closest<HTMLElement>('[data-form]')?.dataset.form;
      // A draft has only the controls that the user touched. The other 2 forms have all.
      const held = form && (this._drafts.forms[form]?.values[el.dataset.k ?? ''] ?? el.getAttribute('value'));
      if (!form || held) this._take(el);
    }
  }

  private _onInput(ev: Event): void {
    const el = ev.target as HTMLInputElement;
    // A half-edited date reads as "", which would clear the stored date.
    if (el.validity?.badInput) return;
    this._take(el, ev.type === 'change');
  }

  /** Put the value of the control *el* in its form. */
  private _take(el: HTMLInputElement, isChange = false): void {
    const key = el.dataset?.k ?? '';
    const form = el.closest<HTMLElement>('[data-form]')?.dataset.form;
    if (form && key) {
      this._draft({ type: 'set', form, key, value: el.type === 'checkbox' ? el.checked : el.value });
      // The kind of a new job and the check mark of a part decide which fields show. The
      // date of a service decides if its filled reading shows.
      const isShown = key === 'item-new-kind' || key.startsWith(`${form}-part-`) || /^service-.*-date$/.test(key);
      if (isChange && isShown) this._render();
      return;
    }
    if (key.startsWith('log-') && this._log && el.type !== 'checkbox') {
      const fieldName = key.slice(4) as 'date' | 'reading' | 'cost' | 'shop' | 'notes';
      this._log = logReduce(this._log, { type: 'set', field: fieldName, value: el.value });
    }
    if (key.startsWith('add-date-') && this._add) {
      this._add = addReduce(this._add, { type: 'date', id: key.slice(9), value: el.value });
    } else if (key.startsWith('add-') && this._add && el.type !== 'checkbox') {
      const fieldName = key.slice(4) as Exclude<keyof AddForm, 'step' | 'jobs' | 'dates'>;
      this._add = addReduce(this._add, { type: 'set', field: fieldName, value: el.value });
      if (fieldName === 'fuel' && this._state) {
        this._add = addReduce(this._add, {
          type: 'jobs',
          ids: starterJobs(this._state, el.value, 'job').map((j) => j.id),
        });
      }
      if (isChange && (fieldName === 'fuel' || fieldName === 'unit')) this._render();
    }
  }

  private _onClick(ev: Event): void {
    const target = (ev.target as HTMLElement).closest<HTMLElement>('[data-act]');
    if (!target || !this._state) return;
    const act = target.dataset.act ?? '';
    if (SAVES.test(act)) {
      if (!inputComplete(target)) return;
      if (this.shadowRoot) this._takeEmptied(this.shadowRoot);
    }
    const id = target.dataset.id ?? '';
    const car = this._state.cars[this._route.id];
    const form = target.closest<HTMLElement>('[data-form]')?.dataset.form ?? '';
    const values = this._drafts.forms[form]?.values ?? {};
    switch (act) {
      case 'go':
        this._go(parseRoute(target.dataset.path ?? '/'));
        return;
      case 'open':
        this._draft({ type: 'open', form: id });
        if (id.startsWith('item-')) void this._readAssets();
        break;
      case 'cancel':
        this._draft({ type: 'cancel', form });
        break;
      case 'advanced':
        this._draft({ type: 'advanced', form });
        break;
      case 'odometer':
        this._saveOdometer(values);
        return;
      case 'correct-save': {
        const data = correctData(car, values);
        if (typeof data === 'string') this._refuse(form, t(`car.${data}`));
        else this._saveTouched(form, 'correct_odometer', data);
        return;
      }
      case 'car-save':
        this._saveTouched(form, 'update_car', carData(car, values));
        return;
      case 'item-save': {
        const links: Rec[] = this._state.items[id]?.parts ?? [];
        const parts = partsData(form, partRows(this._assets, car.hk_asset_id, links), links, values);
        if (parts === 'bad_amount') this._refuse(form, t('item.bad_amount'));
        else if (id) this._saveTouched(form, 'update_item', itemData(id, values, parts));
        else void this._save(form, 'add_item', newItemData(car.id, values, parts), t('toast.saved'));
        return;
      }
      case 'service-save': {
        const service = this._state.services[id];
        // Another admin can delete the record. The next state takes the form away.
        if (!service) return;
        const jobs = itemRows(this._state, car.id).map((item) => String(item.id));
        const data = serviceData(service, jobs, values);
        if (typeof data === 'string') this._refuse(form, t(`log.${data}`));
        else this._saveTouched(form, 'update_service', data);
        return;
      }
      case 'log':
        this._log = logStart(id ? [id] : [], this._state.today ?? '', car?.odometer?.value ?? null);
        this._logError = '';
        this._opener = target.dataset.k ?? '';
        this._go(routeTo('car', this._route.id, true));
        return;
      case 'log-toggle':
        if (this._log) this._log = logReduce(this._log, { type: 'toggle', id });
        return;
      case 'log-cancel':
        this._closeLog();
        return;
      case 'log-save':
        void this._saveLog();
        return;
      case 'delete-item':
        this._confirmDelete('item', id);
        return;
      case 'delete-service':
        this._confirmDelete('service', id);
        return;
      case 'delete-car':
        this._confirmDelete('car', this._route.id);
        return;
      case 'add-next':
      case 'add-back':
        if (this._add) {
          this._add = addReduce(this._add, { type: act === 'add-next' ? 'next' : 'back' });
          this._addError = act === 'add-next' ? addError(this._add) : '';
        }
        break;
      case 'add-toggle':
        if (this._add) this._add = addReduce(this._add, { type: 'toggle', id });
        return;
      case 'add-save':
        void this._saveAdd();
        return;
      case 'settings-save':
        this._saveTouched(form, 'set_settings', settingsData(this._state, values));
        return;
      default:
        return;
    }
    this._render();
  }

  private _confirmDelete(kind: 'car' | 'item' | 'service', id: string): void {
    const root = this.shadowRoot;
    const state = this._state;
    if (!root || !state) return;
    if (kind === 'car') {
      const car = state.cars[id];
      const counts = carRecordCounts(state, id);
      confirmDestructive(root, {
        title: t('confirm.car_title', { name: car?.name ?? '' }),
        text: t('confirm.car_text'),
        detail: t('confirm.car_counts', {
          jobs: tn('confirm.count_jobs', counts.jobs),
          services: tn('confirm.count_services', counts.services),
        }),
        confirm: t('car.delete'),
        onConfirm: async () => {
          if (await this._run('delete_car', { car_id: id }, t('toast.car_deleted'))) {
            this._go(routeTo('garage'), true);
          }
        },
      });
    } else if (kind === 'item') {
      confirmDestructive(root, {
        title: t('confirm.item_title', { name: state.items[id]?.name ?? '' }),
        text: t('confirm.item_text'),
        confirm: t('action.delete_job'),
        onConfirm: () => void this._run('delete_item', { item_id: id }, t('toast.deleted')),
      });
    } else {
      confirmDestructive(root, {
        title: t('confirm.service_title', { date: formatDate(state.services[id]?.date) }),
        text: t('confirm.service_text'),
        confirm: t('action.delete_service'),
        onConfirm: () => void this._run('delete_service', { service_id: id }, t('toast.deleted')),
      });
    }
  }

  private _saveOdometer(values: Record<string, DraftValue>): void {
    const data = readingData(this._route.id, values);
    if (data) void this._save('odometer', 'set_odometer', data, t('toast.reading_saved'));
    else this._refuse('odometer', t('car.bad_reading'));
  }

  /** Save the touched controls. A form with no change closes, with no call. */
  private _saveTouched(form: string, service: string, data: Rec | null): void {
    if (data) {
      void this._save(form, service, data, t('toast.saved'));
      return;
    }
    this._draft({ type: 'cancel', form });
    this._render();
  }

  private async _saveLog(): Promise<void> {
    if (!this._log) return;
    this._logError = logError(this._log);
    if (this._logError) {
      this._render();
      return;
    }
    if (await this._run('log_service', logData(this._log, this._route.id), t('toast.logged'))) {
      this._go(routeTo('car', this._route.id), true);
    }
  }

  private async _saveAdd(): Promise<void> {
    if (!this._add) return;
    this._addError = addError(this._add);
    if (this._addError) {
      this._render();
      return;
    }
    const reply = await this._run('add_car', addData(this._add), t('toast.car_added'));
    const carId = (reply?.car as Rec | undefined)?.id;
    if (carId) this._go(routeTo('car', String(carId)), true);
  }

  private _render(): void {
    const root = this.shadowRoot;
    if (!root || this._press?.hold()) return;
    this._takeEmptied(root);
    // An open question stays open when a store change renders the view again.
    renderKeepFocus(
      root,
      `<style>${TAB_STYLES}</style><div class="ck-page ${this.narrow ? 'narrow' : ''}">${this._body()}</div>`,
      { keep: root.querySelector('.ck-modal[data-confirm]') },
    );
    this._focusLog(root);
  }

  /** Move the focus into the Log service dialog when it opens, and back when it closes. */
  private _focusLog(root: ShadowRoot): void {
    const dialog = root.querySelector('[data-log]');
    const was = this._logShown;
    this._logShown = Boolean(dialog);
    if (dialog && !was) dialogControls(dialog)[0].focus();
    if (!dialog && was) root.querySelector<HTMLElement>(`[data-k="${this._opener}"]`)?.focus();
  }

  private _body(): string {
    const error = this._error
      ? `<p class="ck-error" role="alert">${escapeHTML(t('error.title'))}: ${escapeHTML(this._error)}</p>`
      : '';
    // A failed read after a good one keeps the page, with each open form.
    if (this._state) return error + this._view(this._state);
    if (this._error) {
      return `<div class="ck-empty" role="alert"><h2>${escapeHTML(t('error.title'))}</h2>
        <p>${escapeHTML(this._error)}</p></div>`;
    }
    return `<div class="ck-empty">${escapeHTML(t('state.loading'))}</div>`;
  }

  private _view(state: State): string {
    const route = this._route;
    if (route.view === 'add') {
      if (!this._add) {
        this._add = addStart(
          state.settings.unit,
          starterJobs(state, 'gasoline', 'job').map((j) => j.id),
        );
      }
      return addView(state, this._add, this._addError);
    }
    if (route.view === 'settings') return settingsView(state, this._drafts);
    if (route.view === 'car') {
      const car = state.cars[route.id];
      const asset = car?.hk_asset_id ? String(car.hk_asset_id) : '';
      const link = asset && this.host?.applianceLink ? this.host.applianceLink(asset) : '';
      let html = detailView(state, route.id, this._drafts, link, this._assets);
      if (car && route.log) {
        if (!this._log) this._log = logStart([], state.today ?? '', car.odometer?.value ?? null);
        html += logDialog(state, car, this._log, this._logError);
      }
      return html;
    }
    return garageView(state);
  }
}
