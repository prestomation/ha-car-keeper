import { describe, expect, it } from 'vitest';
import '../src/card-index.ts';
import { cleanConfig } from '../src/card.ts';
import { fakeHass, flush } from './fake-hass.js';
import GARAGE from './fixtures/garage.json';

function mount(tag, config, opts = {}) {
  const fake = fakeHass(opts);
  const el = document.createElement(tag);
  el.setConfig(config);
  document.body.appendChild(el);
  el.hass = fake.hass;
  const $ = (sel) => el.shadowRoot.querySelector(sel);
  return { el, fake, $ };
}

describe('cards', () => {
  it('are in the card picker', () => {
    const types = window.customCards.map((c) => c.type);
    expect(types).toContain('car-keeper-garage-card');
    expect(types).toContain('car-keeper-car-card');
  });

  it('check the config', () => {
    expect(() => cleanConfig(undefined, false)).toThrow('The card configuration is not valid.');
    expect(() => cleanConfig({ type: 'x', max_height: 0 }, false)).toThrow('max_height');
    expect(() => cleanConfig({ type: 'x', max_height: 'tall' }, false)).toThrow('max_height');
    expect(cleanConfig({ type: 'x', max_height: '240' }, false).max_height).toBe(240);
    expect(() => cleanConfig({ type: 'x', min_height: -1 }, false)).toThrow('min_height');
    expect(() => cleanConfig({ type: 'x', min_height: 'x' }, false)).toThrow('min_height');
    expect(() => cleanConfig({ type: 'x', min_height: 300, max_height: 200 }, false)).toThrow(
      'min_height',
    );
    expect(cleanConfig({ type: 'x', min_height: '200', max_height: 200 }, false).min_height).toBe(200);
    expect(() => cleanConfig({ type: 'x' }, true)).toThrow('car_id');
    expect(cleanConfig({ type: 'x', car_id: 'c' }, true).car_id).toBe('c');
  });
});

describe('live changes of a card', () => {
  it('subscribes again and reads again when the card comes back to the dashboard', async () => {
    document.body.replaceChildren();
    const state = structuredClone(GARAGE);
    const fake = fakeHass({ state });
    const live = new Set();
    fake.hass.connection.subscribeMessage = async (cb) => {
      live.add(cb);
      return () => live.delete(cb);
    };
    const el = document.createElement('car-keeper-garage-card');
    el.setConfig({ type: 'custom:car-keeper-garage-card' });
    document.body.appendChild(el);
    el.hass = fake.hass;
    await flush();
    expect(live.size).toBe(1);
    // A view switch of the dashboard takes the card out and puts it back.
    el.remove();
    await flush();
    expect(live.size).toBe(0);
    state.cars.civic.name = 'Away';
    document.body.appendChild(el);
    await flush();
    expect(live.size).toBe(1);
    expect(el.shadowRoot.textContent).toContain('Away');
    state.cars.civic.name = 'Back';
    for (const cb of live) cb({ type: 'changed' });
    await flush();
    expect(el.shadowRoot.textContent).toContain('Back');
  });
});

describe('garage card', () => {
  it('shows the title and the empty state', async () => {
    const { $ } = mount('car-keeper-garage-card', { type: 'custom:car-keeper-garage-card' });
    await flush();
    expect($('.ck-title').textContent).toBe('Garage');
    expect($('.ck-empty').textContent).toBe('No cars');
  });

  it('shows each car with its status and grows with no max_height', async () => {
    const { $, el } = mount(
      'car-keeper-garage-card',
      { type: 'custom:car-keeper-garage-card', title: 'Our cars' },
      { state: structuredClone(GARAGE) },
    );
    await flush();
    expect($('.ck-title').textContent).toBe('Our cars');
    const rows = [...el.shadowRoot.querySelectorAll('[data-car]')];
    expect(rows.map((r) => r.dataset.car)).toEqual(['civic', 'model3']);
    expect(rows[1].querySelector('.ck-chip').dataset.status).toBe('overdue');
    expect(rows[1].textContent).toContain('18,250 mi');
    expect($('.ck-scroll')).toBeNull();
  });

  it('scrolls inside the card with a max_height', async () => {
    const { $ } = mount(
      'car-keeper-garage-card',
      { type: 'custom:car-keeper-garage-card', max_height: 120 },
      { state: structuredClone(GARAGE) },
    );
    await flush();
    expect($('.ck-scroll').style.maxHeight).toBe('120px');
    expect($('.ck-scroll').style.minHeight).toBe('');
  });

  it('keeps a min_height, with or without a max_height', async () => {
    const both = mount(
      'car-keeper-garage-card',
      { type: 'custom:car-keeper-garage-card', min_height: 80, max_height: 120 },
      { state: structuredClone(GARAGE) },
    );
    await flush();
    expect(both.$('.ck-scroll').style.minHeight).toBe('80px');
    expect(both.$('.ck-scroll').style.maxHeight).toBe('120px');
    const grow = mount(
      'car-keeper-garage-card',
      { type: 'custom:car-keeper-garage-card', min_height: 300 },
      { state: structuredClone(GARAGE) },
    );
    await flush();
    expect(grow.$('.ck-scroll')).toBeNull();
    expect(grow.$('.ck-grow').style.minHeight).toBe('300px');
    expect(grow.$('.ck-grow').style.maxHeight).toBe('');
  });
});

describe('car card', () => {
  const config = { type: 'custom:car-keeper-car-card', car_id: 'civic' };

  it('drops a typed reading when the unit of the car changes', async () => {
    const state = structuredClone(GARAGE);
    const { fake, $ } = mount('car-keeper-car-card', config, { state });
    await flush();
    $('[data-k="odometer"]').value = '42000';
    state.cars.civic.name = 'Other';
    fake.push();
    await flush();
    expect($('.ck-title').textContent).toBe('Other');
    expect($('[data-k="odometer"]').value).toBe('42000');
    expect($('[role="status"]')).toBeNull();
    state.cars.civic.unit = state.cars.civic.unit === 'km' ? 'mi' : 'km';
    fake.push();
    await flush();
    expect($('[data-k="odometer"]').value).toBe('');
    expect($('[role="status"]').textContent).toContain('unit of this car changed');
  });

  it('shows the car, its odometer and its jobs', async () => {
    const { $, el } = mount('car-keeper-car-card', config, { state: structuredClone(GARAGE) });
    await flush();
    expect($('.ck-title').textContent).toBe('Civic');
    expect($('.ck-big').textContent).toBe('41,800 km');
    const jobs = [...el.shadowRoot.querySelectorAll('[data-item]')].map((li) => li.dataset.item);
    expect(jobs[0]).toBe('civic-registration');
  });

  it('types a reading and marks a job done', async () => {
    const { $, fake } = mount('car-keeper-car-card', config, { state: structuredClone(GARAGE) });
    await flush();
    $('[data-k="odometer"]').value = '-1';
    $('[data-k="save-odometer"]').click();
    await flush();
    expect($('[role="status"]').textContent).toBe('Type a number that is 0 or more.');
    expect(fake.calls('set_odometer')).toEqual([]);
    $('[data-k="odometer"]').value = '42000';
    $('[data-k="save-odometer"]').click();
    await flush();
    expect(fake.calls('set_odometer')[0]).toMatchObject({ car_id: 'civic', value: 42000 });
    $('[data-k="done-civic-engine_oil"]').click();
    await flush();
    expect(fake.calls('log_service')[0]).toMatchObject({ car_id: 'civic', items: ['civic-engine_oil'] });
    expect($('[role="status"]').textContent).toBe('Service logged');
  });

  it('shows the error of the server', async () => {
    const { $ } = mount('car-keeper-car-card', config, {
      state: structuredClone(GARAGE),
      replies: { set_odometer: () => Promise.reject(new Error('The reading is below the last reading.')) },
    });
    await flush();
    $('[data-k="odometer"]').value = '5';
    $('[data-k="save-odometer"]').click();
    await flush();
    expect($('[role="status"]').textContent).toBe('The reading is below the last reading.');
  });

  it('shows a notice for a car that is gone', async () => {
    const { $ } = mount('car-keeper-car-card', { ...config, car_id: 'nope' }, { state: structuredClone(GARAGE) });
    await flush();
    expect($('.ck-empty').textContent).toBe('This car is gone.');
  });
});

describe.each([
  ['car-keeper-garage-card', {}],
  ['car-keeper-car-card', { car_id: 'civic' }],
])('the states of %s', (tag, extra) => {
  const config = { type: `custom:${tag}`, ...extra };

  it('says that it loads, and not that there is no car', async () => {
    let done;
    const { $, el } = mount(tag, config, {
      replies: { get_state: () => new Promise((resolve) => (done = resolve)) },
    });
    await flush();
    expect($('ha-card').textContent.trim()).toBe('Loading');
    expect($('[role="status"]')).not.toBeNull();
    done(structuredClone(GARAGE));
    await flush();
    expect(el.shadowRoot.textContent).toContain('Civic');
    expect(el.shadowRoot.textContent).not.toContain('Loading');
  });

  it('shows the error of a failed read, and the cars after the next one', async () => {
    let fail = true;
    const { $, el, fake } = mount(tag, config, {
      replies: {
        get_state: () => (fail ? Promise.reject(new Error('boom <b>')) : structuredClone(GARAGE)),
      },
    });
    await flush();
    expect($('[role="alert"]').textContent).toBe('Car Keeper is not available: boom <b>');
    expect(el.shadowRoot.textContent).not.toContain('No cars');
    expect(el.shadowRoot.textContent).not.toContain('Loading');
    fail = false;
    fake.push();
    await flush();
    expect($('[role="alert"]')).toBeNull();
    expect(el.shadowRoot.textContent).toContain('Civic');
    // A later error shows above the cars, which stay.
    fail = true;
    fake.push();
    await flush();
    expect($('ha-card').firstElementChild.getAttribute('role')).toBe('alert');
    expect(el.shadowRoot.textContent).toContain('Civic');
  });
});

describe('the service history of the car card', () => {
  const config = { type: 'custom:car-keeper-car-card', car_id: 'civic' };
  const LINE = '[data-act="history"]';
  const OPEN = '[data-section="history"]';
  const show = async (change = () => undefined, more = {}) => {
    document.body.replaceChildren();
    const state = structuredClone(GARAGE);
    change(state);
    const card = mount('car-keeper-car-card', { ...config, ...more }, { state });
    await flush();
    const tap = async () => {
      card.$(LINE).click();
      await flush();
    };
    return { ...card, state, tap };
  };

  it('is closed at the start, and a closed history has no rows', async () => {
    const { el, $, fake } = await show((state) => {
      for (let i = 0; i < 200; i++) state.services[`x${i}`] = { ...state.services.s1, id: `x${i}` };
    });
    expect($(LINE).textContent).toBe('Service history');
    expect($(LINE).getAttribute('aria-expanded')).toBe('false');
    expect(el.shadowRoot.querySelectorAll('[data-service]')).toHaveLength(0);
    const calls = fake.send.mock.calls.length;
    $(LINE).click();
    await flush();
    expect(el.shadowRoot.querySelectorAll('[data-service]')).toHaveLength(201);
    expect(fake.send.mock.calls).toHaveLength(calls);
  });

  it('shows each service with the total cost, and no control', async () => {
    const { $, tap } = await show((state) => {
      state.services.s2 = { ...state.services.s1, id: 's2', date: '2026-05-02', items: ['gone'], notes: 'By hand' };
    });
    await tap();
    const text = $(OPEN).textContent.replace(/\s+/g, ' ');
    expect(text).toContain('Total cost: 84.50');
    expect(text).toContain('35,000 km · Main Street Garage · 84.50 Engine oil');
    // The job of this service was deleted.
    expect(text).toContain('No jobs By hand');
    expect([...$(OPEN).querySelectorAll('[data-service]')].map((r) => r.dataset.service)).toEqual(['s2', 's1']);
    expect($(OPEN).querySelectorAll('button, a, input, [data-act]')).toHaveLength(0);
    expect(text).not.toContain('1HGFC2F59JA000000');
  });

  it('stays open when the state changes, until the next tap', async () => {
    const { $, tap, fake, state } = await show();
    await tap();
    for (let i = 1; i <= 3; i++) {
      state.cars.civic.odometer.value += i;
      fake.push();
      await flush();
      expect($(OPEN)).not.toBeNull();
      expect($(LINE).getAttribute('aria-expanded')).toBe('true');
    }
    await tap();
    expect($(OPEN)).toBeNull();
  });

  it('is closed again for another car', async () => {
    const { $, el, tap } = await show();
    await tap();
    el.setConfig({ ...config, title: 'My car' });
    expect($(OPEN)).not.toBeNull();
    el.setConfig({ ...config, car_id: 'model3' });
    expect($(OPEN)).toBeNull();
  });

  it('comes to the top of the part that scrolls when it opens', async () => {
    const { $, tap } = await show(undefined, { max_height: 100 });
    const tops = { 'ck-scroll': 50, 'ck-history': 140 };
    const real = Element.prototype.getBoundingClientRect;
    Element.prototype.getBoundingClientRect = function () {
      return { ...real.call(this), top: tops[this.className] ?? 0 };
    };
    try {
      await tap();
      expect($('.ck-scroll').scrollTop).toBe(90);
      await tap();
      expect($('.ck-scroll').scrollTop).toBe(90);
    } finally {
      Element.prototype.getBoundingClientRect = real;
    }
  });

  it('escapes the text of a user', async () => {
    const bad = '<img src=x onerror=alert(1)>';
    const { $, tap } = await show((state) => {
      Object.assign(state.services.s1, { shop: bad, notes: bad });
      state.items['civic-engine_oil'].name = bad;
    });
    await tap();
    expect($(OPEN).querySelector('img')).toBeNull();
    expect($(OPEN).textContent.split(bad)).toHaveLength(4);
  });

  it('is in the part that scrolls, and a render keeps the scroll position', async () => {
    const { $, tap, fake } = await show(undefined, { max_height: 100 });
    await tap();
    expect($('.ck-scroll').contains($(OPEN))).toBe(true);
    $('.ck-scroll').scrollTop = 40;
    fake.push();
    await flush();
    expect($('.ck-scroll').scrollTop).toBe(40);
  });

  it('shows for a car with no service and no job', async () => {
    const { $, tap } = await show((state) => {
      state.services = {};
      state.cars.civic.summary = { item_ids: [] };
    });
    await tap();
    expect($(OPEN).textContent).toContain('No services yet.');
    expect($(OPEN).textContent).toContain('Total cost: 0.00');
  });
});
