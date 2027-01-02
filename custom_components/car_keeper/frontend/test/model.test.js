// Unit tests and model tests of `model.ts`. The 2 form state machines (Log service
// and Add car) get fast-check model tests: a random list of actions runs against the
// reducer and against a small model, and the 2 must agree after each step.
import * as fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import {
  ADD_STEPS,
  addData,
  addError,
  addReduce,
  addStart,
  carRecordCounts,
  carData,
  carRows,
  correctData,
  distance,
  itemData,
  itemRows,
  logData,
  logError,
  logReduce,
  logStart,
  money,
  newItemData,
  nextItem,
  readingData,
  serviceRows,
  settingsData,
  starterJobs,
} from '../src/model.ts';
import GARAGE from './fixtures/garage.json';

// The seed and the run count come from tests/frontend/fc-profile.js (`CK_FC_PROFILE`).

describe('the fast-check profile', () => {
  it('is loaded, so the model tests run with a fixed count and seed', () => {
    // If `setupFiles` stops loading fc-profile.js, the model tests fall back to the
    // fast-check default of a random seed. This test fails first.
    expect(fc.readConfigureGlobal().numRuns).toBeGreaterThan(0);
  });
});

describe('carRecordCounts', () => {
  it('counts the jobs and the service records of 1 car', () => {
    expect(carRecordCounts(GARAGE, 'civic')).toEqual({ jobs: 3, services: 1 });
    expect(carRecordCounts(GARAGE, 'model3')).toEqual({ jobs: 2, services: 0 });
    expect(carRecordCounts(GARAGE, 'nope')).toEqual({ jobs: 0, services: 0 });
  });
});

describe('rows', () => {
  it('orders the cars by name', () => {
    expect(carRows(GARAGE).map((c) => c.id)).toEqual(['civic', 'model3']);
  });

  it('keeps the order of the backend, so the first job is the next job', () => {
    const state = structuredClone(GARAGE);
    // localeCompare puts the accent before Z, and casefold puts it after.
    state.items['civic-registration'].name = 'Éclair';
    state.items['civic-tire_rotation'].name = 'Zulu';
    for (const ids of [
      ['civic-tire_rotation', 'civic-registration', 'civic-engine_oil'],
      ['civic-engine_oil', 'civic-tire_rotation', 'civic-registration'],
    ]) {
      state.cars.civic.summary.item_ids = ids;
      expect(itemRows(state, 'civic').map((i) => i.id)).toEqual(ids);
    }
    expect(itemRows(GARAGE, 'civic')[0]).toBe(nextItem(GARAGE, GARAGE.cars.civic));
    expect(itemRows(GARAGE, 'nope')).toEqual([]);
    // A job that is not in the state has no row.
    state.cars.civic.summary.item_ids = ['gone', 'civic-engine_oil'];
    expect(itemRows(state, 'civic').map((i) => i.id)).toEqual(['civic-engine_oil']);
  });

  it('orders the services, the newest first', () => {
    const state = structuredClone(GARAGE);
    state.services.s2 = { ...state.services.s1, id: 's2', date: '2026-05-01' };
    state.services.s3 = { ...state.services.s1, id: 's3', logged: '2026-04-02T11:00:00+00:00' };
    expect(serviceRows(state, 'civic').map((s) => s.id)).toEqual(['s2', 's3', 's1']);
    expect(serviceRows(state, 'model3')).toEqual([]);
  });

  it('finds the next job and the starter jobs of a fuel', () => {
    expect(nextItem(GARAGE, GARAGE.cars.civic).id).toBe('civic-registration');
    expect(nextItem(GARAGE, { summary: {} })).toBeUndefined();
    const electric = starterJobs(GARAGE, 'electric', 'job').map((j) => j.id);
    expect(electric).toContain('tire_rotation');
    expect(electric).not.toContain('engine_oil');
    expect(electric).not.toContain('registration');
    expect(starterJobs(GARAGE, 'electric', 'date').map((j) => j.id)).toEqual([
      'registration',
      'insurance',
      'inspection',
    ]);
    const off = structuredClone(GARAGE);
    off.starter_jobs.find((j) => j.id === 'tire_rotation').enabled = false;
    expect(starterJobs(off, 'electric', 'job').map((j) => j.id)).not.toContain('tire_rotation');
    expect(starterJobs({}, 'gasoline', 'job')).toEqual([]);
  });

  it('writes a distance and a cost', () => {
    expect(distance(15000, 'km')).toBe('15,000 km');
    expect(distance(null, 'km')).toBe('');
    expect(distance(Number.NaN, 'mi')).toBe('');
    expect(money(84.5)).toBe('84.50');
    expect(money(undefined)).toBe('');
  });
});

describe('Log service form', () => {
  it('starts with the jobs and the reading', () => {
    expect(logStart(['a', 'a', 'b'], '2026-10-15', 41800)).toEqual({
      items: ['a', 'b'],
      date: '2026-10-15',
      reading: '41800',
      cost: '',
      shop: '',
      notes: '',
    });
    expect(logStart([], 'x', null).reading).toBe('');
  });

  it('finds each error', () => {
    const ok = logStart(['a'], '2026-10-15', 1);
    expect(logError(ok)).toBe('');
    expect(logError({ ...ok, items: [] })).toBe('need_job');
    expect(logError({ ...ok, date: '15.10.2026' })).toBe('bad_date');
    expect(logError({ ...ok, reading: '-1' })).toBe('bad_reading');
    expect(logError({ ...ok, reading: 'x' })).toBe('bad_reading');
    expect(logError({ ...ok, cost: '-2' })).toBe('bad_cost');
    expect(logError({ ...ok, reading: '  ', cost: '' })).toBe('');
  });

  it('gives the service data', () => {
    const form = { ...logStart(['a'], '2026-10-15', 1), cost: '12.5', shop: ' Shop ', notes: ' n ' };
    expect(logData(form, 'c')).toEqual({
      car_id: 'c',
      items: ['a'],
      date: '2026-10-15',
      reading: 1,
      cost: 12.5,
      shop: 'Shop',
      notes: 'n',
    });
    expect(logData({ ...form, reading: '', cost: '', shop: ' ', notes: '' }, 'c')).toEqual({
      car_id: 'c',
      items: ['a'],
      date: '2026-10-15',
    });
  });

  it('matches its model for each list of actions', async () => {
    const ids = fc.constantFrom('a', 'b', 'c');
    const action = fc.oneof(
      ids.map((id) => ({ type: 'toggle', id })),
      fc.record({
        type: fc.constant('set'),
        field: fc.constantFrom('date', 'reading', 'cost', 'shop', 'notes'),
        value: fc.string({ maxLength: 6 }),
      }),
    );
    await fc.assert(
      fc.property(fc.array(action, { maxLength: 30 }), (actions) => {
        let form = logStart([], '2026-01-01', null);
        const model = { items: new Set(), fields: { date: '2026-01-01', reading: '', cost: '', shop: '', notes: '' } };
        for (const a of actions) {
          form = logReduce(form, a);
          if (a.type === 'toggle') {
            if (model.items.has(a.id)) model.items.delete(a.id);
            else model.items.add(a.id);
          } else {
            model.fields[a.field] = a.value;
          }
          // The selected jobs are the model set, with no repeat.
          expect(new Set(form.items)).toEqual(model.items);
          expect(form.items.length).toBe(model.items.size);
          for (const key of Object.keys(model.fields)) expect(form[key]).toBe(model.fields[key]);
          // A form with no error always gives data with its jobs.
          if (!logError(form)) expect(logData(form, 'c').items).toEqual(form.items);
        }
      }),
    );
  });
});

describe('Add car form', () => {
  it('steps only from a step with no error', () => {
    let form = addStart('km', ['engine_oil', 'engine_oil']);
    expect(form.jobs).toEqual(['engine_oil']);
    expect(addError(form)).toBe('need_name');
    expect(addReduce(form, { type: 'next' }).step).toBe(1);
    form = addReduce(form, { type: 'set', field: 'name', value: 'Civic' });
    form = addReduce(form, { type: 'set', field: 'year', value: '18' });
    expect(addError(form)).toBe('bad_year');
    form = addReduce(form, { type: 'set', field: 'year', value: '2018' });
    form = addReduce(form, { type: 'next' });
    expect(form.step).toBe(2);
    form = addReduce(form, { type: 'set', field: 'odometer', value: '-5' });
    expect(addError(form)).toBe('bad_odometer');
    expect(addReduce(form, { type: 'next' }).step).toBe(2);
    form = addReduce(form, { type: 'set', field: 'odometer', value: '1200' });
    form = addReduce(addReduce(form, { type: 'next' }), { type: 'next' });
    expect(form.step).toBe(ADD_STEPS);
    expect(addReduce(addStart('km', []), { type: 'back' }).step).toBe(1);
  });

  it('gives the car data', () => {
    const form = {
      ...addStart('mi', ['a']),
      name: ' Civic ',
      make: 'Honda',
      model: '',
      year: '2018',
      vin: ' v ',
      plate: '',
      odometer: '12',
    };
    expect(addData(form)).toEqual({
      name: 'Civic',
      fuel: 'gasoline',
      unit: 'mi',
      starter_jobs: ['a'],
      make: 'Honda',
      vin: 'v',
      year: 2018,
      odometer: 12,
    });
    expect(addData({ ...form, year: '', odometer: '' })).not.toHaveProperty('year');
    expect(addData(form)).not.toHaveProperty('due_dates');
  });

  it('matches its model for each list of actions', async () => {
    const action = fc.oneof(
      fc.constant({ type: 'next' }),
      fc.constant({ type: 'back' }),
      fc.constantFrom('x', 'y').map((id) => ({ type: 'toggle', id })),
      fc.record({
        type: fc.constant('date'),
        id: fc.constantFrom('registration', 'insurance'),
        value: fc.constantFrom('', '2027-03-01', '2027-04-01'),
      }),
      fc.record({
        type: fc.constant('set'),
        field: fc.constantFrom('name', 'year', 'odometer', 'make'),
        value: fc.constantFrom('', 'Civic', '2018', '18', '-1', '500'),
      }),
    );
    await fc.assert(
      fc.property(fc.array(action, { maxLength: 40 }), (actions) => {
        let form = addStart('km', []);
        let step = 1;
        const dates = new Map();
        for (const a of actions) {
          const before = form;
          form = addReduce(form, a);
          if (a.type === 'next' && !addError(before) && step < ADD_STEPS) step += 1;
          if (a.type === 'back' && step > 1) step -= 1;
          expect(form.step).toBe(step);
          // The step stays in range, and a move past the first step needs a name.
          expect(form.step >= 1 && form.step <= ADD_STEPS).toBe(true);
          if (before.step === 1 && form.step === 2) expect(before.name.trim()).not.toBe('');
          expect(new Set(form.jobs).size).toBe(form.jobs.length);
          // A date job is in the data only with its date: no job starts overdue.
          if (a.type === 'date') dates.set(a.id, a.value);
          const due = Object.fromEntries([...dates].filter(([, date]) => date));
          const data = addData(form);
          expect(data.due_dates ?? {}).toEqual(due);
          expect(data.starter_jobs).toEqual([...form.jobs, ...Object.keys(due)]);
        }
      }),
    );
  });
});

describe('the data of the car page forms', () => {
  const civic = GARAGE.cars.civic;
  const sensor = { ...civic, odometer: { ...civic.odometer, source: 'entity', entity_id: 'sensor.a', offset: 40 } };

  it('sends only the controls of a car that the user touched', () => {
    expect(carData(civic, {})).toBeNull();
    expect(
      carData(civic, {
        'car-name': ' Civic 2 ',
        'car-make': '',
        'car-model': 'X',
        'car-year': '2019',
        'car-fuel': 'hybrid',
        'car-unit': 'mi',
        'car-vin': 'v',
        'car-plate': 'p',
        'car-engine': 'K20C',
        'car-transmission': 'T',
        'car-registered': '2018-03-01',
        'car-lead-distance': '500',
        'car-lead-days': '10',
      }),
    ).toEqual({
      car_id: 'civic',
      name: 'Civic 2',
      make: '',
      model: 'X',
      year: 2019,
      fuel: 'hybrid',
      unit: 'mi',
      vin: 'v',
      plate: 'p',
      engine_code: 'K20C',
      transmission_code: 'T',
      first_registered: '2018-03-01',
      lead_distance: 500,
      lead_days: 10,
    });
    expect(carData(civic, { 'car-year': ' ', 'car-registered': '' })).toEqual({
      car_id: 'civic',
      year: null,
      first_registered: null,
    });
  });

  it('sends the source and the sensor of the odometer together', () => {
    const data = (car, values) => {
      const { car_id: _id, ...rest } = carData(car, values);
      return rest;
    };
    expect(data(sensor, { 'car-source': 'manual' })).toEqual({
      odometer_source: 'manual',
      odometer_entity_id: 'sensor.a',
    });
    expect(data(civic, { 'car-entity': ' sensor.b ' })).toEqual({
      odometer_source: 'manual',
      odometer_entity_id: 'sensor.b',
    });
    expect(data(civic, { 'car-source': 'entity' })).toEqual({
      odometer_source: 'entity',
      odometer_entity_id: null,
    });
    expect(data(sensor, { 'car-entity': '' })).toEqual({
      odometer_source: 'entity',
      odometer_entity_id: null,
    });
  });

  it('sends only the controls of a job that the user touched', () => {
    expect(itemData('a', { 'item-b-name': 'other form' })).toBeNull();
    expect(
      itemData('a', {
        'item-a-name': 'N',
        'item-a-distance': '',
        'item-a-months': '6',
        'item-a-due': '2027-01-02',
        'item-a-lead-distance': '0',
        'item-a-lead-days': '',
        'item-a-notes': ' n ',
        'item-a-task': false,
        'item-a-enabled': true,
      }),
    ).toEqual({
      item_id: 'a',
      name: 'N',
      interval_distance: null,
      interval_months: 6,
      due_date: '2027-01-02',
      lead_distance: 0,
      lead_days: null,
      notes: 'n',
      add_task: false,
      enabled: true,
    });
    expect(newItemData('c', {})).toEqual({ car_id: 'c', name: '' });
    expect(newItemData('c', { 'item-new-kind': 'date', 'item-new-name': 'Tax' })).toEqual({
      car_id: 'c',
      name: 'Tax',
      kind: 'date',
    });
  });

  it('sends each starter job of the settings, with the touched controls on top', () => {
    const stored = settingsData(GARAGE, {});
    expect(stored.unit).toBe(GARAGE.settings.unit);
    expect(Object.keys(stored.templates)).toEqual(GARAGE.starter_jobs.map((j) => j.id));
    expect(stored.templates.engine_oil).toEqual({ enabled: true, km: 15000, months: 12 });
    expect(stored.templates.adblue).toEqual({ enabled: true, km: 10000, months: null });
    expect(stored.templates.registration).toEqual({ enabled: true, months: 12 });
    const typed = settingsData(GARAGE, {
      'set-unit': 'mi',
      'tpl-engine_oil-on': false,
      'tpl-engine_oil-km': ' 9000 ',
      'tpl-engine_oil-months': '',
    });
    expect(typed.unit).toBe('mi');
    expect(typed.templates.engine_oil).toEqual({ enabled: false, km: 9000, months: null });
    expect(settingsData({ settings: { unit: 'km' } }, {})).toEqual({ unit: 'km', templates: {} });
  });

  it('checks a typed reading', () => {
    expect(readingData('c', { odometer: '12.5' })).toEqual({ car_id: 'c', value: 12.5 });
    for (const bad of [undefined, '', ' ', '-1', 'x']) {
      expect(readingData('c', { odometer: bad })).toBeNull();
    }
  });

  it('checks a correction, with an offset only for a sensor', () => {
    expect(correctData(civic, {})).toEqual({ car_id: 'civic', value: civic.odometer.value });
    expect(correctData(civic, { 'correct-value': '5', 'correct-offset': '9' })).toEqual({
      car_id: 'civic',
      value: 5,
    });
    expect(correctData(sensor, { 'correct-value': '5' })).toEqual({ car_id: 'civic', value: 5, offset: 40 });
    expect(correctData(sensor, { 'correct-offset': '-3' }).offset).toBe(-3);
    // A number field also gives '' for partial text, such as '-'.
    expect(correctData(sensor, { 'correct-offset': '' })).toBe('bad_offset');
    expect(correctData(sensor, { 'correct-offset': ' ' })).toBe('bad_offset');
    expect(correctData(sensor, { 'correct-offset': '0' }).offset).toBe(0);
    expect(correctData(sensor, { 'correct-offset': 'x' })).toBe('bad_offset');
    const fresh = { id: 'c', odometer: { source: 'entity', value: null } };
    expect(correctData(fresh, {})).toBe('bad_reading');
    expect(correctData(fresh, { 'correct-value': '-1' })).toBe('bad_reading');
    expect(correctData(fresh, { 'correct-value': '1' })).toEqual({ car_id: 'c', value: 1, offset: 0 });
  });
});
