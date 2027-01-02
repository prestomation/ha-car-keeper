// The markup of each view of the tab. Each function is pure: it takes the state
// and the form state and returns HTML. Every user value goes through `escapeHTML`.
// Each control has a `data-k`, so a render keeps the focus and the typed text.
import type { Presets, State } from './api';
import { shown, type Draft, type Drafts } from './drafts';
import { formatDate, formatNumber, t, tn } from './i18n';
import {
  ADD_STEPS,
  carRows,
  distance,
  itemRows,
  money,
  nextItem,
  serviceHas,
  serviceValue,
  serviceRows,
  starterJobs,
  type AddForm,
  type LogForm,
  type Rec,
} from './model';
import { partOn, partRows } from './parts';
import { escapeHTML as e } from './utils';

const FUELS = ['gasoline', 'diesel', 'hybrid', 'plug_in_hybrid', 'electric', 'other'];

function chip(status: string): string {
  const key = ['ok', 'soon', 'overdue'].includes(status) ? status : 'ok';
  return `<span class="ck-chip ${key}" data-status="${key}">${e(t(`status.${key}`))}</span>`;
}

function field(
  key: string,
  label: string,
  value: unknown,
  type = 'text',
  extra = '',
): string {
  return `<label class="ck-field"><span>${e(label)}</span>
    <input data-k="${e(key)}" name="${e(key)}" type="${type}" value="${e(value ?? '')}" ${extra}></label>`;
}

function checkbox(key: string, label: string, on: unknown): string {
  return `<label class="ck-check"><input type="checkbox" data-k="${e(key)}" ${on ? 'checked' : ''}>
    ${e(label)}</label>`;
}

function help(text: string): string {
  return `<p class="ck-help">${e(text)}</p>`;
}

function errorLine(draft: Draft | undefined): string {
  return draft?.error ? `<p class="ck-error" role="alert">${e(draft.error)}</p>` : '';
}

/** The fields that few people need, behind 1 button. The draft keeps them open. */
function advanced(form: string, draft: Draft, fields: string): string {
  return `<button class="ck-btn text ck-advanced" type="button" data-act="advanced" data-k="${e(form)}-advanced"
      aria-expanded="${draft.advanced}">${e(t('form.advanced'))}</button>
    ${draft.advanced ? fields : ''}`;
}

/** The warning window of a car or of a job. */
function leadFields(form: string, draft: Draft, stored: Rec, unit: string, car?: Rec): string {
  const hint = (value: unknown): string => (car ? `placeholder="${e(value ?? '')}"` : '');
  const distanceKey = `${form}-lead-distance`;
  const daysKey = `${form}-lead-days`;
  return `${field(distanceKey, t('form.lead_distance', { unit }), shown(draft, distanceKey, stored.lead_distance), 'number', `min="0" ${hint(car?.lead_distance)}`)}
    ${field(daysKey, t('form.lead_days'), shown(draft, daysKey, stored.lead_days), 'number', `min="0" ${hint(car?.lead_days)}`)}
    ${help(car ? t('item.lead_help') : t('car.lead_help'))}`;
}

const OPTION_TEXT: Record<string, (o: string) => string> = {
  fuel: (o) => t(`fuel.${o}`),
  unit: (o) => t(`unit.${o}`),
  source: (o) => t(`source.${o}`),
  kind: (o) => t(`item.kind_${o}`),
};

function select(key: string, label: string, value: string, options: string[], kind: string): string {
  const opts = options
    .map((o) => `<option value="${e(o)}" ${o === value ? 'selected' : ''}>${e(OPTION_TEXT[kind](o))}</option>`)
    .join('');
  return `<label class="ck-field"><span>${e(label)}</span>
    <select data-k="${e(key)}" name="${e(key)}">${opts}</select></label>`;
}

/** The text of the next limit of a job: "in 1,200 km or 45 days". */
export function limitText(item: Rec, unit: string): string {
  const due = item.due ?? {};
  if (item.enabled === false) return t('item.off');
  const parts: string[] = [];
  if (typeof due.distance_left === 'number') {
    parts.push(
      due.distance_left <= 0
        ? t('item.over_distance', { distance: distance(-due.distance_left, unit) })
        : t('item.in_distance', { distance: distance(due.distance_left, unit) }),
    );
  }
  if (typeof due.days_left === 'number') {
    parts.push(
      due.days_left <= 0
        ? tn('item.over_days', Math.max(-due.days_left, 0))
        : tn('item.in_days', due.days_left),
    );
  }
  return parts.length ? parts.join(` ${t('item.or')} `) : t('item.no_limit');
}

/** Only a path in Home Assistant is a link: never a scheme such as `javascript:`. */
export function safeLink(url: string): boolean {
  return /^\/(?!\/)/.test(url);
}

// ── Garage ──────────────────────────────────────────────────────────────────

export function garageView(state: State): string {
  const cars = carRows(state);
  const head = `<div class="ck-head"><h1>${e(t('garage.title'))}</h1>
    <div class="ck-head-actions">
      <button class="ck-btn text" data-act="go" data-path="/settings" data-k="to-settings">${e(
        t('settings.title'),
      )}</button>
      <button class="ck-btn primary" data-act="go" data-path="/add" data-k="to-add">${e(
        t('add.title'),
      )}</button></div></div>`;
  if (cars.length === 0) {
    return `${head}<div class="ck-empty" data-view="garage"><h2>${e(t('garage.empty_title'))}</h2>
      <p>${e(t('garage.empty_text'))}</p></div>`;
  }
  const tiles = cars
    .map((car) => {
      const next = nextItem(state, car);
      const status = car.summary?.status ?? 'ok';
      const sub = [car.make, car.model, car.year].filter(Boolean).join(' ');
      return `<button class="ck-car ${e(status)}" data-act="go" data-path="/car/${encodeURIComponent(
        car.id,
      )}" data-k="car-${e(car.id)}" data-car="${e(car.id)}">
        <span class="ck-car-top"><span class="ck-car-name">${e(car.name)}</span>${chip(status)}</span>
        <span class="ck-muted">${e(sub)}</span>
        <span class="ck-car-odo">${e(distance(car.odometer?.value, car.unit) || t('car.no_reading'))}</span>
        <span class="ck-muted">${
          next ? `${e(next.name)}: ${e(limitText(next, car.unit))}` : e(t('car.no_jobs'))
        }</span></button>`;
    })
    .join('');
  return `${head}<div class="ck-grid" data-view="garage">${tiles}</div>`;
}

// ── Car detail ──────────────────────────────────────────────────────────────

function odometerCard(car: Rec, drafts: Drafts): string {
  const odo = car.odometer ?? {};
  const fromSensor = odo.source === 'entity';
  const typed = drafts.forms.odometer;
  const correct = drafts.forms.correct;
  const body = correct
    ? `<div class="ck-form" data-form="correct">
      <h3>${e(t('car.correct'))}</h3>${help(t('car.correct_help'))}
      ${field('correct-value', t('car.true_reading', { unit: car.unit }), shown(correct, 'correct-value', odo.value), 'number', 'min="0" step="0.1" inputmode="decimal"')}
      ${
        fromSensor
          ? `${field('correct-offset', t('car.offset', { unit: car.unit }), shown(correct, 'correct-offset', odo.offset), 'number', 'step="0.1"')}
            ${help(t('car.offset_help'))}`
          : ''
      }
      ${errorLine(correct)}
      <div class="ck-actions">
        <button class="ck-btn" data-act="cancel" data-k="correct-cancel">${e(t('action.cancel'))}</button>
        <button class="ck-btn primary" data-act="correct-save" data-k="correct-save">${e(t('action.save'))}</button>
      </div></div>`
    : `<div data-form="odometer"><div class="ck-row">
      ${field('odometer', t('car.new_reading', { unit: car.unit }), shown(typed, 'odometer', ''), 'number', 'min="0" step="0.1" inputmode="decimal"')}
      <button class="ck-btn primary" data-act="odometer" data-k="save-odometer">${e(t('action.save'))}</button>
    </div>
    ${errorLine(typed)}</div>
    <div class="ck-actions"><button class="ck-btn text" data-act="open" data-id="correct" data-k="correct-odometer">${e(
      t('car.correct'),
    )}</button></div>`;
  return `<section class="ck-card" data-section="odometer"><h2>${e(t('car.odometer'))}</h2>
    <div class="ck-big">${e(distance(odo.value, car.unit) || t('car.no_reading'))}</div>
    <p class="ck-muted">${e(
      fromSensor ? t('car.from_sensor', { entity: odo.entity_id ?? '' }) : t('car.typed'),
    )}</p>
    ${body}
  </section>`;
}

/** The parts of Home Keeper that the job uses. With no part there is no list. */
function partsList(form: string, draft: Draft, car: Rec, links: Rec[], assets?: Rec[]): string {
  const rows = partRows(assets, car.hk_asset_id, links).map((row) => {
    const isOn = partOn(form, draft, row);
    const amountKey = `${form}-amount-${row.key}`;
    const facts = [
      row.appliance,
      row.stock === null ? '' : t('item.part_stock', { stock: [formatNumber(row.stock), row.unit].filter(Boolean).join(' ') }),
    ].filter(Boolean);
    const label = t('item.part_amount') + (row.unit ? ` (${row.unit})` : '');
    return `<div class="ck-part" data-part="${e(row.key)}">
      ${checkbox(`${form}-part-${row.key}`, row.name || t('item.part_gone'), isOn)}
      ${facts.length ? `<span class="ck-muted">${e(facts.join(' · '))}</span>` : ''}
      ${isOn ? field(amountKey, label, shown(draft, amountKey, row.amount), 'number', 'min="0" step="any" inputmode="decimal"') : ''}
    </div>`;
  });
  return rows.length
    ? `<fieldset class="ck-jobs" data-section="parts"><legend>${e(t('item.parts'))}</legend>
      ${help(t('item.parts_help'))}${rows.join('')}</fieldset>`
    : '';
}

/** The form of a job, or of a new job with no *item*. */
function itemForm(item: Rec | null, car: Rec, draft: Draft, assets?: Rec[]): string {
  const stored = item ?? { kind: 'job', add_task: true, enabled: true };
  const key = item ? `item-${item.id}` : 'item-new';
  const value = (name: string, was: unknown): unknown => shown(draft, `${key}-${name}`, was);
  const kind = String(value('kind', stored.kind));
  // A date job repeats from its due date, so the form shows the one that is next.
  const limit =
    kind === 'date'
      ? field(`${key}-due`, t('item.due_date'), value('due', stored.due?.date_limit ?? stored.due_date), 'date')
      : field(`${key}-distance`, t('item.interval_distance', { unit: car.unit }), value('distance', stored.interval_distance), 'number', 'min="1"');
  return `<div class="ck-form" data-form="${e(key)}">
    ${field(`${key}-name`, t('item.name'), value('name', stored.name))}
    ${item ? '' : select(`${key}-kind`, t('item.kind'), kind, ['job', 'date'], 'kind')}
    ${limit}
    ${field(`${key}-months`, t('item.interval_months'), value('months', stored.interval_months), 'number', 'min="1"')}
    ${field(`${key}-notes`, t('item.notes'), value('notes', stored.notes))}
    ${partsList(key, draft, car, item?.parts ?? [], assets)}
    ${checkbox(`${key}-task`, t('item.add_task'), value('task', stored.add_task))}
    ${checkbox(`${key}-enabled`, t('item.enabled'), value('enabled', stored.enabled !== false))}
    ${advanced(key, draft, leadFields(key, draft, stored, car.unit, car))}
    ${errorLine(draft)}
    <div class="ck-actions">
      <button class="ck-btn" data-act="cancel" data-k="${e(key)}-cancel">${e(t('action.cancel'))}</button>
      <button class="ck-btn primary" data-act="item-save" data-id="${e(item?.id ?? '')}" data-k="${e(key)}-save">${e(
        t('action.save'),
      )}</button></div></div>`;
}

function itemsCard(state: State, car: Rec, drafts: Drafts, assets?: Rec[]): string {
  const added = drafts.forms['item-new'];
  const rows = itemRows(state, car.id)
    .map((item) => {
      const draft = drafts.forms[`item-${item.id}`];
      if (draft) return `<li class="ck-item">${itemForm(item, car, draft, assets)}</li>`;
      const status = item.enabled === false ? 'ok' : (item.due?.status ?? 'ok');
      return `<li class="ck-item ${item.enabled === false ? 'off' : ''}" data-item="${e(item.id)}">
        <div class="ck-item-main"><span class="ck-item-name">${e(item.name)}</span>${
          item.enabled === false ? '' : chip(status)
        }</div>
        <div class="ck-muted">${e(limitText(item, car.unit))}</div>
        <div class="ck-actions">
          <button class="ck-btn text" data-act="open" data-id="item-${e(item.id)}" data-k="edit-${e(item.id)}">${e(
            t('action.edit'),
          )}</button>
          <button class="ck-btn text danger" data-act="delete-item" data-id="${e(item.id)}" data-k="delete-${e(item.id)}">${e(
            t('action.delete'),
          )}</button>
          <button class="ck-btn" data-act="log" data-id="${e(item.id)}" data-k="done-${e(item.id)}">${e(
            t('item.done'),
          )}</button></div></li>`;
    })
    .join('');
  return `<section class="ck-card" data-section="jobs"><div class="ck-card-head"><h2>${e(t('car.jobs'))}</h2>
      <button class="ck-btn text" data-act="open" data-id="item-new" data-k="add-item">${e(t('item.add'))}</button></div>
    ${added ? itemForm(null, car, added, assets) : ''}
    ${rows ? `<ul class="ck-list">${rows}</ul>` : `<p class="ck-muted">${e(t('car.no_jobs'))}</p>`}
    <p class="ck-note">${e(t('car.manual_note'))}</p></section>`;
}

/** The form of a service record, in the place of the record. */
function serviceForm(state: State, car: Rec, service: Rec, draft: Draft): string {
  const key = `service-${service.id}`;
  const jobs = itemRows(state, car.id)
    .map((item) => checkbox(`${key}-job-${item.id}`, item.name, serviceHas(service, item.id, draft.values)))
    .join('');
  return `<div class="ck-form" data-form="${e(key)}">
    <fieldset class="ck-jobs"><legend>${e(t('log.jobs'))}</legend>${jobs || e(t('car.no_jobs'))}</fieldset>
    ${serviceFields(key, car, (name) => serviceValue(service, name, draft.values))}
    ${errorLine(draft)}
    <div class="ck-actions">
      <button class="ck-btn" data-act="cancel" data-k="${e(key)}-cancel">${e(t('action.cancel'))}</button>
      <button class="ck-btn primary" data-act="service-save" data-id="${e(service.id)}" data-k="${e(key)}-save">${e(
        t('action.save'),
      )}</button></div></div>`;
}

function historyCard(state: State, car: Rec, drafts: Drafts): string {
  const rows = serviceRows(state, car.id)
    .map((s) => {
      const draft = drafts.forms[`service-${s.id}`];
      if (draft) return `<li class="ck-item" data-service="${e(s.id)}">${serviceForm(state, car, s, draft)}</li>`;
      const names = (s.items as string[])
        .map((id) => state.items[id]?.name)
        .filter(Boolean)
        .join(', ');
      const facts = [distance(s.reading, car.unit), s.shop, money(s.cost)].filter(Boolean).join(' · ');
      return `<li class="ck-item" data-service="${e(s.id)}"><div class="ck-item-main">
        <span class="ck-item-name">${e(formatDate(s.date) || s.date)}</span><span class="ck-muted">${e(facts)}</span></div>
        <div>${e(names || t('history.no_jobs'))}</div>
        ${s.notes ? `<div class="ck-muted">${e(s.notes)}</div>` : ''}
        <div class="ck-actions"><button class="ck-btn text" data-act="open" data-id="service-${e(
          s.id,
        )}" data-k="edit-service-${e(s.id)}">${e(t('action.edit'))}</button>
        <button class="ck-btn text danger" data-act="delete-service" data-id="${e(
          s.id,
        )}" data-k="delete-service-${e(s.id)}">${e(t('action.delete'))}</button></div></li>`;
    })
    .join('');
  const total = car.summary?.cost_total;
  return `<section class="ck-card" data-section="history"><div class="ck-card-head"><h2>${e(
    t('car.history'),
  )}</h2><span class="ck-muted">${e(t('history.total', { cost: money(total ?? 0) }))}</span></div>
    ${rows ? `<ul class="ck-list">${rows}</ul>` : `<p class="ck-muted">${e(t('history.empty'))}</p>`}</section>`;
}

function carCard(car: Rec, drafts: Drafts, applianceLink: string): string {
  const draft = drafts.forms.car;
  if (draft) {
    const text = (key: string, label: string, stored: unknown, type = 'text', extra = ''): string =>
      field(key, label, shown(draft, key, stored), type, extra);
    const choice = (key: string, label: string, stored: unknown, options: string[], kind: string): string =>
      select(key, label, String(shown(draft, key, stored)), options, kind);
    return `<section class="ck-card" data-section="car"><h2>${e(t('car.edit'))}</h2><div class="ck-form" data-form="car">
      ${text('car-name', t('add.name'), car.name)}
      ${text('car-make', t('add.make'), car.make)}
      ${text('car-model', t('add.model'), car.model)}
      ${text('car-year', t('add.year'), car.year, 'number', 'min="1886" max="2200"')}
      ${choice('car-fuel', t('add.fuel'), car.fuel, FUELS, 'fuel')}
      ${choice('car-unit', t('add.unit'), car.unit, ['km', 'mi'], 'unit')}
      ${text('car-vin', t('car.vin'), car.vin)}
      ${text('car-plate', t('car.plate'), car.plate)}
      ${text('car-engine', t('car.engine_code'), car.engine_code)}
      ${text('car-transmission', t('car.transmission_code'), car.transmission_code)}
      ${text('car-registered', t('car.first_registered'), car.first_registered, 'date')}
      ${choice('car-source', t('car.source'), car.odometer?.source ?? 'manual', ['manual', 'entity'], 'source')}
      ${text('car-entity', t('car.entity'), car.odometer?.entity_id, 'text', 'placeholder="sensor.my_car_odometer"')}
      ${advanced('car', draft, leadFields('car', draft, car, car.unit))}
      ${errorLine(draft)}
      <div class="ck-actions">
        <button class="ck-btn" data-act="cancel" data-k="car-cancel">${e(t('action.cancel'))}</button>
        <button class="ck-btn primary" data-act="car-save" data-k="car-save">${e(t('action.save'))}</button>
      </div></div></section>`;
  }
  const facts: [string, unknown][] = [
    [t('add.fuel'), t(`fuel.${car.fuel}`)],
    [t('car.vin'), car.vin],
    [t('car.plate'), car.plate],
    [t('car.engine_code'), car.engine_code],
    [t('car.transmission_code'), car.transmission_code],
    [t('car.first_registered'), car.first_registered],
  ];
  const list = facts
    .filter(([, v]) => v)
    .map(([k, v]) => `<div class="ck-kv"><span class="ck-muted">${e(k)}</span><span>${e(v)}</span></div>`)
    .join('');
  return `<section class="ck-card" data-section="car"><h2>${e(t('car.details'))}</h2>${list}
    <div class="ck-actions">
      ${safeLink(applianceLink) ? `<a class="ck-btn text" href="${e(applianceLink)}" data-k="appliance">${e(t('car.in_home_keeper'))}</a>` : ''}
      <button class="ck-btn text danger" data-act="delete-car" data-k="delete-car">${e(t('car.delete'))}</button>
      <button class="ck-btn" data-act="open" data-id="car" data-k="edit-car">${e(t('action.edit'))}</button>
    </div></section>`;
}

export function detailView(
  state: State,
  carId: string,
  drafts: Drafts,
  applianceLink: string,
  assets?: Rec[],
): string {
  const car = state.cars[carId];
  if (!car) {
    return `<div class="ck-empty" data-view="gone"><h2>${e(t('car.gone_title'))}</h2>
      <p>${e(t('car.gone_text'))}</p><button class="ck-btn" data-act="go" data-path="/" data-k="back">${e(
        t('action.back'),
      )}</button></div>`;
  }
  const sub = [car.make, car.model, car.year, car.plate].filter(Boolean).join(' · ');
  return `<div class="ck-head"><button class="ck-btn text" data-act="go" data-path="/" data-k="back">${e(
    t('action.back'),
  )}</button><h1>${e(car.name)}</h1>${chip(car.summary?.status ?? 'ok')}</div>
    <p class="ck-muted ck-sub">${e(sub)}</p>
    <div class="ck-columns" data-view="car">
      <div>${odometerCard(car, drafts)}${itemsCard(state, car, drafts, assets)}</div>
      <div>${historyCard(state, car, drafts)}${carCard(car, drafts, applianceLink)}</div>
    </div>`;
}

// ── Log service ─────────────────────────────────────────────────────────────

/** The fields of a service record, for a new one and for an old one. */
function serviceFields(key: string, car: Rec, value: (name: string) => unknown): string {
  return `${field(`${key}-date`, t('log.date'), value('date'), 'date')}
    ${field(`${key}-reading`, t('log.reading', { unit: car.unit }), value('reading'), 'number', 'min="0" step="0.1" inputmode="decimal"')}
    ${field(`${key}-cost`, t('log.cost'), value('cost'), 'number', 'min="0" step="0.01" inputmode="decimal"')}
    ${field(`${key}-shop`, t('log.shop'), value('shop'))}
    ${field(`${key}-notes`, t('log.notes'), value('notes'))}`;
}

export function logDialog(state: State, car: Rec, form: LogForm, error: string): string {
  const jobs = itemRows(state, car.id)
    .map(
      (item) => `<label class="ck-check"><input type="checkbox" data-act="log-toggle" data-id="${e(
        item.id,
      )}" data-k="log-item-${e(item.id)}" ${form.items.includes(item.id) ? 'checked' : ''}>${e(item.name)}</label>`,
    )
    .join('');
  return `<div class="ck-modal" data-log><div class="ck-dialog" role="dialog" aria-modal="true" aria-labelledby="ck-log-title">
    <h3 id="ck-log-title">${e(t('log.title', { car: car.name }))}</h3>
    <fieldset class="ck-jobs"><legend>${e(t('log.jobs'))}</legend>${jobs || e(t('car.no_jobs'))}</fieldset>
    ${serviceFields('log', car, (name) => form[name as keyof LogForm])}
    ${error ? `<p class="ck-error" role="alert">${e(t(`log.${error}`))}</p>` : ''}
    <div class="ck-actions">
      <button class="ck-btn" data-act="log-cancel" data-k="log-cancel">${e(t('action.cancel'))}</button>
      <button class="ck-btn primary" data-act="log-save" data-k="log-save">${e(t('action.save'))}</button>
    </div></div></div>`;
}

// ── Add car ─────────────────────────────────────────────────────────────────

export function addView(state: State, form: AddForm, error: string): string {
  let body = '';
  if (form.step === 1) {
    body = `${field('add-name', t('add.name'), form.name, 'text', 'required')}
      ${field('add-make', t('add.make'), form.make)}
      ${field('add-model', t('add.model'), form.model)}
      ${field('add-year', t('add.year'), form.year, 'number', 'min="1886" max="2200"')}
      ${select('add-fuel', t('add.fuel'), form.fuel, FUELS, 'fuel')}
      ${select('add-unit', t('add.unit'), form.unit, ['km', 'mi'], 'unit')}
      ${field('add-vin', t('car.vin'), form.vin)}
      ${field('add-plate', t('car.plate'), form.plate)}`;
  } else if (form.step === 2) {
    body = `${field('add-odometer', t('car.new_reading', { unit: form.unit }), form.odometer, 'number', 'min="0" step="0.1" inputmode="decimal"')}
      <p class="ck-muted">${e(t('add.odometer_help'))}</p>`;
  } else {
    const jobs = starterJobs(state, form.fuel, 'job')
      .map(
        (job) => `<label class="ck-check"><input type="checkbox" data-act="add-toggle" data-id="${e(
          job.id,
        )}" data-k="add-job-${e(job.id)}" ${form.jobs.includes(job.id) ? 'checked' : ''}>${e(
          t(`template.${job.id}`),
        )}</label>`,
      )
      .join('');
    const dates = starterJobs(state, form.fuel, 'date')
      .map((job) => field(`add-date-${job.id}`, t(`template.${job.id}`), form.dates[job.id], 'date'))
      .join('');
    body = `<p class="ck-note">${e(t('car.manual_note'))}</p><fieldset class="ck-jobs"><legend>${e(
      t('add.jobs'),
    )}</legend>${jobs}</fieldset>${
      dates
        ? `<fieldset class="ck-jobs ck-form" data-section="due-dates"><legend>${e(t('add.dates'))}</legend>
          ${help(t('add.dates_help'))}${dates}</fieldset>`
        : ''
    }`;
  }
  const last = form.step >= ADD_STEPS;
  return `<div class="ck-head"><button class="ck-btn text" data-act="go" data-path="/" data-k="back">${e(
    t('action.back'),
  )}</button><h1>${e(t('add.title'))}</h1></div>
    <section class="ck-card" data-view="add" data-step="${form.step}">
      <p class="ck-muted">${e(t('add.step', { step: form.step, steps: ADD_STEPS }))}</p>
      <div class="ck-form">${body}</div>
      ${error ? `<p class="ck-error" role="alert">${e(t(`add.${error}`))}</p>` : ''}
      <div class="ck-actions">
        ${form.step > 1 ? `<button class="ck-btn" data-act="add-back" data-k="add-back">${e(t('action.previous'))}</button>` : ''}
        <button class="ck-btn primary" data-act="${last ? 'add-save' : 'add-next'}" data-k="add-next">${e(
          last ? t('add.save') : t('action.next'),
        )}</button>
      </div></section>`;
}

// ── Settings ────────────────────────────────────────────────────────────────

export function settingsView(state: State, drafts: Drafts): string {
  const draft = drafts.forms.settings;
  const number = (key: string, stored: unknown, label: string): string =>
    `<input type="number" min="1" data-k="${e(key)}" value="${e(shown(draft, key, stored) ?? '')}" aria-label="${e(label)}">`;
  const rows = (state.starter_jobs ?? [])
    .map((job) => {
      const key = `tpl-${job.id}`;
      return `<tr data-job="${e(job.id)}"><td>${checkbox(
        `${key}-on`,
        t(`template.${job.id}`),
        shown(draft, `${key}-on`, job.enabled),
      )}</td>
      <td>${job.kind === 'date' ? '' : number(`${key}-km`, job.km, t('settings.km'))}</td>
      <td>${number(`${key}-months`, job.months, t('settings.months'))}</td></tr>`;
    })
    .join('');
  return `<div class="ck-head"><button class="ck-btn text" data-act="go" data-path="/" data-k="back">${e(
    t('action.back'),
  )}</button><h1>${e(t('settings.title'))}</h1></div>
    <section class="ck-card" data-view="settings" data-form="settings">
      ${select('set-unit', t('settings.unit'), String(shown(draft, 'set-unit', state.settings.unit)), ['km', 'mi'], 'unit')}
      <h2>${e(t('settings.starter_jobs'))}</h2><p class="ck-note">${e(t('car.manual_note'))}</p>
      <div class="ck-table-wrap"><table class="ck-table"><thead><tr><th>${e(t('settings.job'))}</th>
        <th>${e(t('settings.km'))}</th><th>${e(t('settings.months'))}</th></tr></thead><tbody>${rows}</tbody></table></div>
      ${errorLine(draft)}<div class="ck-actions"><button class="ck-btn primary" data-act="settings-save" data-k="settings-save">${e(
        t('action.save'),
      )}</button></div></section>
    ${presetsSection(state.presets ?? {})}`;
}

/** The line that says if Home Keeper holds the car presets. */
export function presetStatus(presets: Presets): string {
  const known = ['registered', 'no_service', 'failed', 'waiting'];
  // A status that this tab does not know yet shows the waiting text, not a raw key.
  const status = known.includes(presets.status ?? '') ? presets.status : 'waiting';
  if (status === 'registered') return tn('presets.status.registered', presets.preset_ids?.length ?? 0);
  if (status === 'failed') return t('presets.status.failed', { error: presets.error ?? '' });
  return t(`presets.status.${status}`);
}

/** The car integrations that have Home Keeper presets, and the tasks of each. */
export function presetsSection(presets: Presets): string {
  const rows = (presets.rows ?? [])
    .map(
      (row) => `<li data-preset="${e(row.domain)}"><span class="ck-preset-brand">${e(row.brand)}</span>
      <span class="ck-muted">${e(row.duties.map((duty) => t(`duty.${duty}`)).join(', '))}</span></li>`,
    )
    .join('');
  return `<section class="ck-card" data-section="presets">
      <h2>${e(t('presets.title'))}</h2>
      <p>${e(t('presets.intro'))}</p>
      <p class="ck-note" data-k="presets-status" data-status="${e(presets.status ?? 'waiting')}">${e(
        presetStatus(presets),
      )}</p>
      <ul class="ck-presets" aria-label="${e(t('presets.title'))}">${rows}</ul>
    </section>`;
}
