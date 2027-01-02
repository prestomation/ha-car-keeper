// Pure helpers of the tab and the cards: the rows that a view shows, the labels of a
// value, the 2 form state machines (Log service and Add car) and the service data of
// each form. Nothing here reads the DOM, so the unit tests, the model tests and the
// mutation gate cover it.
import type { State } from './api';
import type { DraftValue } from './drafts';
import { groupDigits } from './units';

export type Rec = Record<string, any>;

/** The cars, by name. */
export function carRows(state: State): Rec[] {
  return Object.values(state.cars).sort((a, b) =>
    String(a.name).localeCompare(String(b.name)),
  );
}

/**
 * The jobs of a car, in the order of the backend (`summary.item_ids`). The first job
 * with a limit is the next job, so a second sort here could show another one.
 */
export function itemRows(state: State, carId: string): Rec[] {
  const ids: string[] = state.cars[carId]?.summary?.item_ids ?? [];
  return ids.map((id) => state.items[id]).filter(Boolean);
}

/** How many jobs and service records a delete of the car takes with it. */
export function carRecordCounts(state: State, carId: string): { jobs: number; services: number } {
  const jobs = Object.values(state.items).filter((i) => i.car_id === carId).length;
  const services = Object.values(state.services).filter((s) => s.car_id === carId).length;
  return { jobs, services };
}

const loggedAt = (service: Rec): number => Date.parse(service.logged) || 0;

/** The service records of a car, the newest first. */
export function serviceRows(state: State, carId: string): Rec[] {
  return Object.values(state.services)
    .filter((s) => s.car_id === carId)
    .sort((a, b) =>
      // The text of a time does not sort when the clock goes back in autumn.
      a.date === b.date ? loggedAt(b) - loggedAt(a) : a.date < b.date ? 1 : -1,
    );
}

/** A distance with its unit: "15,000 km". An empty value gives "". */
export function distance(value: unknown, unit: string): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  return `${groupDigits(value)} ${unit}`;
}

/** A cost with 2 decimals, or "" for no cost. */
export function money(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : '';
}

/** The next job of a car, or undefined. */
export function nextItem(state: State, car: Rec): Rec | undefined {
  const id = car.summary?.next_item_id;
  return id ? state.items[id] : undefined;
}

/** The starter jobs that a car with *fuel* can take: the interval jobs or the date jobs. */
export function starterJobs(state: State, fuel: string, kind: 'job' | 'date'): Rec[] {
  return ((state as Rec).starter_jobs ?? []).filter(
    (job: Rec) => job.enabled && job.kind === kind && (job.fuels as string[]).includes(fuel),
  );
}

// ── Log service ─────────────────────────────────────────────────────────────

export interface LogForm {
  items: string[];
  date: string;
  reading: string;
  cost: string;
  shop: string;
  notes: string;
}

export type LogAction =
  | { type: 'toggle'; id: string }
  | { type: 'set'; field: Exclude<keyof LogForm, 'items'>; value: string };

/** A new Log service form, with the given jobs selected and today. */
export function logStart(items: string[], today: string, reading: number | null): LogForm {
  return {
    items: [...new Set(items)],
    date: today,
    reading: reading == null ? '' : String(reading),
    cost: '',
    shop: '',
    notes: '',
  };
}

/** The next form after *action*. A job toggles in or out, in the order of the clicks. */
export function logReduce(form: LogForm, action: LogAction): LogForm {
  if (action.type === 'toggle') {
    const items = form.items.includes(action.id)
      ? form.items.filter((id) => id !== action.id)
      : [...form.items, action.id];
    return { ...form, items };
  }
  return { ...form, [action.field]: action.value };
}

function numberOrNull(text: string): number | null | undefined {
  const clean = text.trim();
  if (!clean) return null;
  const value = Number(clean);
  return Number.isFinite(value) && value >= 0 ? value : undefined;
}

/** The error of the form (a key under `log.`), or "" when the form can be saved. */
export function logError(form: LogForm): string {
  if (form.items.length === 0) return 'need_job';
  if (!/^\d{4}-\d{2}-\d{2}$/.test(form.date)) return 'bad_date';
  if (numberOrNull(form.reading) === undefined) return 'bad_reading';
  if (numberOrNull(form.cost) === undefined) return 'bad_cost';
  return '';
}

/** The `log_service` data of a form that has no error. */
export function logData(form: LogForm, carId: string): Rec {
  const data: Rec = { car_id: carId, items: form.items, date: form.date };
  const reading = numberOrNull(form.reading);
  const cost = numberOrNull(form.cost);
  if (reading != null) data.reading = reading;
  if (cost != null) data.cost = cost;
  if (form.shop.trim()) data.shop = form.shop.trim();
  if (form.notes.trim()) data.notes = form.notes.trim();
  return data;
}

// ── Add car ─────────────────────────────────────────────────────────────────

export const ADD_STEPS = 3;

export interface AddForm {
  step: number;
  name: string;
  make: string;
  model: string;
  year: string;
  fuel: string;
  unit: string;
  vin: string;
  plate: string;
  odometer: string;
  /** The selected interval jobs. */
  jobs: string[];
  /** The typed due date of each date job. A job with no date is not added. */
  dates: Record<string, string>;
}

export type AddAction =
  | { type: 'next' }
  | { type: 'back' }
  | { type: 'set'; field: Exclude<keyof AddForm, 'step' | 'jobs' | 'dates'>; value: string }
  | { type: 'date'; id: string; value: string }
  | { type: 'toggle'; id: string }
  | { type: 'jobs'; ids: string[] };

export function addStart(unit: string, jobs: string[]): AddForm {
  return {
    step: 1,
    name: '',
    make: '',
    model: '',
    year: '',
    fuel: 'gasoline',
    unit,
    vin: '',
    plate: '',
    odometer: '',
    jobs: [...new Set(jobs)],
    dates: {},
  };
}

/** The error of the current step (a key under `add.`), or "". */
export function addError(form: AddForm): string {
  if (form.step === 1) {
    if (!form.name.trim()) return 'need_name';
    if (form.year.trim() && !/^\d{4}$/.test(form.year.trim())) return 'bad_year';
  }
  if (form.step === 2 && numberOrNull(form.odometer) === undefined) return 'bad_odometer';
  return '';
}

/**
 * The next form after *action*. Next moves on only from a step with no error, and
 * never past the last step. Back never goes before the first step.
 */
export function addReduce(form: AddForm, action: AddAction): AddForm {
  switch (action.type) {
    case 'next':
      return addError(form) || form.step >= ADD_STEPS ? form : { ...form, step: form.step + 1 };
    case 'back':
      return form.step > 1 ? { ...form, step: form.step - 1 } : form;
    case 'toggle': {
      const jobs = form.jobs.includes(action.id)
        ? form.jobs.filter((id) => id !== action.id)
        : [...form.jobs, action.id];
      return { ...form, jobs };
    }
    case 'date':
      return { ...form, dates: { ...form.dates, [action.id]: action.value } };
    case 'jobs':
      return { ...form, jobs: [...new Set(action.ids)] };
    default:
      return { ...form, [action.field]: action.value };
  }
}

/** The `add_car` data of a form on its last step. */
export function addData(form: AddForm): Rec {
  const dated = Object.entries(form.dates).filter(([, date]) => date);
  const data: Rec = {
    name: form.name.trim(),
    fuel: form.fuel,
    unit: form.unit,
    starter_jobs: [...form.jobs, ...dated.map(([id]) => id)],
  };
  if (dated.length) data.due_dates = Object.fromEntries(dated);
  for (const key of ['make', 'model', 'vin', 'plate'] as const) {
    if (form[key].trim()) data[key] = form[key].trim();
  }
  if (form.year.trim()) data.year = Number(form.year.trim());
  const odometer = numberOrNull(form.odometer);
  if (odometer != null) data.odometer = odometer;
  return data;
}

// ── The forms of the car page and of the settings ───────────────────────────
//
// The values of a form are the controls that the user touched, by their `data-k`
// (`drafts.ts`). So a save sends no field that another admin changed in the meantime.

type Values = Record<string, DraftValue>;

/** The service field of each control, and how its text becomes the value of it. */
type Fields = Record<string, [field: string, kind: 'text' | 'number' | 'optional' | 'flag']>;

const CAR_FIELDS: Fields = {
  name: ['name', 'text'],
  make: ['make', 'text'],
  model: ['model', 'text'],
  year: ['year', 'number'],
  fuel: ['fuel', 'text'],
  unit: ['unit', 'text'],
  vin: ['vin', 'text'],
  plate: ['plate', 'text'],
  engine: ['engine_code', 'text'],
  transmission: ['transmission_code', 'text'],
  registered: ['first_registered', 'optional'],
  'lead-distance': ['lead_distance', 'number'],
  'lead-days': ['lead_days', 'number'],
  source: ['odometer_source', 'text'],
  entity: ['odometer_entity_id', 'optional'],
};

/** The override of 1 starter job in the settings. */
const TEMPLATE_FIELDS: Fields = {
  on: ['enabled', 'flag'],
  km: ['km', 'number'],
  months: ['months', 'number'],
};

const ITEM_FIELDS: Fields = {
  name: ['name', 'text'],
  kind: ['kind', 'text'],
  distance: ['interval_distance', 'number'],
  months: ['interval_months', 'number'],
  due: ['due_date', 'optional'],
  'lead-distance': ['lead_distance', 'number'],
  'lead-days': ['lead_days', 'number'],
  notes: ['notes', 'text'],
  task: ['add_task', 'flag'],
  enabled: ['enabled', 'flag'],
};

function touched(form: string, fields: Fields, values: Values): Rec {
  const data: Rec = {};
  for (const [key, [name, kind]] of Object.entries(fields)) {
    const value = values[`${form}-${key}`];
    if (value === undefined) continue;
    const text = String(value).trim();
    if (kind === 'flag') data[name] = value;
    else if (kind === 'text') data[name] = text;
    // An empty number, date or sensor clears the field.
    else if (!text) data[name] = null;
    else data[name] = kind === 'number' ? Number(text) : text;
  }
  return data;
}

/** The `update_car` data of the touched controls, or null when there is no change. */
export function carData(car: Rec, values: Values): Rec | null {
  const data = touched('car', CAR_FIELDS, values);
  return Object.keys(data).length ? { car_id: car.id, ...data } : null;
}

const SERVICE_FIELDS: Fields = {
  date: ['date', 'text'],
  reading: ['reading', 'number'],
  cost: ['cost', 'number'],
  shop: ['shop', 'text'],
  notes: ['notes', 'text'],
};

/**
 * What the form of a service record shows in a field. A reading that Car Keeper filled in
 * belongs to its date (`models.update_service` removes it with the date), so a new date
 * shows an empty reading.
 */
export function serviceValue(service: Rec, name: string, values: Values): unknown {
  const typed = values[`service-${service.id}-${name}`];
  if (typed !== undefined) return typed;
  const date = values[`service-${service.id}-date`] ?? service.date;
  return name === 'reading' && service.reading_filled && date !== service.date ? '' : service[name];
}

/** Whether the form of a service record has the check mark at a job. */
export function serviceHas(service: Rec, itemId: string, values: Values): boolean {
  return Boolean(values[`service-${service.id}-job-${itemId}`] ?? service.items.includes(itemId));
}

/**
 * The `update_service` data of the touched controls, null when there is no change, or the
 * key of its error (under `log.`). Each job in *itemIds* is still a job of the car.
 */
export function serviceData(service: Rec, itemIds: string[], values: Values): Rec | null | string {
  const form = `service-${service.id}`;
  const data = touched(form, SERVICE_FIELDS, values);
  const items = itemIds.filter((id) => serviceHas(service, id, values));
  const isSame = items.length === service.items.length && items.every((id) => service.items.includes(id));
  if (!isSame) data.items = items;
  // A record of jobs that are all deleted has no job, and its other fields can change.
  if (!isSame && !items.length) return 'need_job';
  if ('date' in data && !/^\d{4}-\d{2}-\d{2}$/.test(data.date)) return 'bad_date';
  for (const key of ['reading', 'cost'] as const) {
    if (data[key] != null && !(data[key] >= 0 && Number.isFinite(data[key]))) return `bad_${key}`;
  }
  return Object.keys(data).length ? { service_id: service.id, ...data } : null;
}

/** The `update_item` data of the touched controls, or null when there is no change. */
export function itemData(itemId: string, values: Values, parts?: Rec[]): Rec | null {
  const data = touched(`item-${itemId}`, ITEM_FIELDS, values);
  if (parts) data.parts = parts;
  return Object.keys(data).length ? { item_id: itemId, ...data } : null;
}

/** The `add_item` data of the new job form. */
export function newItemData(carId: string, values: Values, parts?: Rec[]): Rec {
  const data = { car_id: carId, name: '', ...touched('item-new', ITEM_FIELDS, values) };
  return parts ? { ...data, parts } : data;
}

/** The `set_settings` data of the touched controls, or null when there is no change. */
export function settingsData(state: State, values: Values): Rec | null {
  const templates: Rec = {};
  for (const job of ((state as Rec).starter_jobs ?? []) as Rec[]) {
    const override = touched(`tpl-${job.id}`, TEMPLATE_FIELDS, values);
    if (Object.keys(override).length) templates[job.id] = override;
  }
  const data: Rec = {};
  if (values['set-unit'] !== undefined) data.unit = values['set-unit'];
  if (Object.keys(templates).length) data.templates = templates;
  return Object.keys(data).length ? data : null;
}

/** The `set_odometer` data, or null when the typed reading is not valid. */
export function readingData(carId: string, values: Values): Rec | null {
  const value = numberOrNull(String(values.odometer ?? ''));
  return value == null ? null : { car_id: carId, value };
}

/**
 * The `correct_odometer` data of the touched controls, null when there is no change, or
 * the key of its error. An offset is a number that can be below 0, and only a car with a
 * sensor has one.
 */
export function correctData(car: Rec, values: Values): Rec | null | 'bad_reading' | 'bad_offset' {
  const { 'correct-value': typed, 'correct-offset': typedOffset } = values;
  const data: Rec = {};
  if (typed !== undefined) {
    data.value = numberOrNull(String(typed));
    if (data.value == null) return 'bad_reading';
  }
  if (typedOffset !== undefined && car.odometer.source === 'entity') {
    const offset = String(typedOffset);
    // A number field gives "" for partial text. An empty field is not the offset 0.
    data.offset = Number(offset);
    if (!offset.trim() || !Number.isFinite(data.offset)) return 'bad_offset';
  }
  return Object.keys(data).length ? { car_id: car.id, ...data } : null;
}
