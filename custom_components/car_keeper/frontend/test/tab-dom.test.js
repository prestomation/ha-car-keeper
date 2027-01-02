import { describe, expect, it, vi } from 'vitest';
import '../src/tab-index.ts';
import { fakeHass, fixture, flush } from './fake-hass.js';
import GARAGE from './fixtures/garage.json';

// The host moves the tab the same way as the Home Keeper panel: `navigate` sets the
// route of the element.
function mount(opts = {}, path = '') {
  const fake = fakeHass(opts);
  const el = document.createElement('home-keeper-cars-tab');
  document.body.appendChild(el);
  const nav = [];
  const toasts = [];
  el.host = {
    apiVersion: 1,
    navigate: (p, o) => {
      nav.push([p, Boolean(o?.replace)]);
      el.route = { path: p };
    },
    showToast: (text) => toasts.push(text),
    applianceLink: (id) => `/home-keeper/appliances/${id}`,
  };
  el.route = { path };
  el.hass = fake.hass;
  const $ = (sel) => el.shadowRoot.querySelector(sel);
  const $$ = (sel) => [...el.shadowRoot.querySelectorAll(sel)];
  const click = async (sel) => {
    $(sel).click();
    await flush();
  };
  const type = (key, value) => {
    const input = $(`[data-k="${key}"]`);
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  };
  return { el, fake, nav, toasts, $, $$, click, type };
}

const garage = () => structuredClone(GARAGE);

describe('Cars tab', () => {
  it('shows the empty garage', async () => {
    const { $ } = mount();
    await flush();
    expect($('.ck-empty h2').textContent).toBe('No cars');
  });

  it('loads again after a change message', async () => {
    const { fake } = mount();
    await flush();
    const before = fake.calls('get_state').length;
    fake.push();
    await flush();
    expect(fake.calls('get_state').length).toBe(before + 1);
  });

  it('shows the newest state when an older reply comes back last', async () => {
    document.body.replaceChildren();
    const pending = [];
    let n = 0;
    const { el, fake } = mount({
      replies: {
        get_state: () => {
          n += 1;
          if (n === 1) return garage();
          return new Promise((resolve) => pending.push(resolve));
        },
      },
    });
    await flush();
    fake.push();
    fake.push();
    await flush();
    // 1 read is in flight. The second change waits for it instead of a second read.
    expect(pending).toHaveLength(1);
    const old = garage();
    old.cars.civic.name = 'Old name';
    pending[0](old);
    await flush();
    expect(pending).toHaveLength(2);
    const fresh = garage();
    fresh.cars.civic.name = 'New name';
    pending[1](fresh);
    await flush();
    expect(el.shadowRoot.textContent).toContain('New name');
    expect(el.shadowRoot.textContent).not.toContain('Old name');
    expect(fake.calls('get_state')).toHaveLength(3);
  });

  it('reads again when the subscription opens after a change that it missed', async () => {
    document.body.replaceChildren();
    const state = garage();
    const fake = fakeHass({ state });
    let open;
    fake.hass.connection.subscribeMessage = () =>
      new Promise((resolve) => {
        open = () => resolve(() => undefined);
      });
    const el = document.createElement('home-keeper-cars-tab');
    document.body.appendChild(el);
    el.host = { apiVersion: 1, navigate: () => undefined, showToast: () => undefined };
    el.route = { path: '' };
    el.hass = fake.hass;
    await flush();
    expect(el.shadowRoot.textContent).toContain('Civic');
    // The store changes before the subscription is open, so no change message comes.
    state.cars.civic.name = 'Renamed';
    open();
    await flush();
    expect(el.shadowRoot.textContent).toContain('Renamed');
  });

  it('closes a subscription that opens after the tab left the document', async () => {
    document.body.replaceChildren();
    const fake = fakeHass({ state: garage() });
    let open;
    let closed = 0;
    fake.hass.connection.subscribeMessage = () =>
      new Promise((resolve) => {
        open = () =>
          resolve(() => {
            closed += 1;
          });
      });
    const el = document.createElement('home-keeper-cars-tab');
    document.body.appendChild(el);
    el.host = { apiVersion: 1, navigate: () => undefined, showToast: () => undefined };
    el.route = { path: '' };
    el.hass = fake.hass;
    await flush();
    el.remove();
    open();
    await flush();
    expect(closed).toBe(1);
  });

  it('subscribes again and reads again when the tab comes back to the document', async () => {
    document.body.replaceChildren();
    const state = garage();
    const fake = fakeHass({ state });
    const live = new Set();
    fake.hass.connection.subscribeMessage = async (cb) => {
      live.add(cb);
      return () => live.delete(cb);
    };
    const el = document.createElement('home-keeper-cars-tab');
    document.body.appendChild(el);
    el.host = { apiVersion: 1, navigate: () => undefined, showToast: () => undefined };
    el.route = { path: '' };
    el.hass = fake.hass;
    await flush();
    expect(live.size).toBe(1);
    el.remove();
    await flush();
    expect(live.size).toBe(0);
    // A change while the tab is away: the tab reads it when it comes back.
    state.cars.civic.name = 'Away';
    document.body.appendChild(el);
    await flush();
    expect(live.size).toBe(1);
    expect(el.shadowRoot.textContent).toContain('Away');
    // The new subscription brings the next change.
    state.cars.civic.name = 'Back';
    for (const cb of live) cb({ type: 'changed' });
    await flush();
    expect(el.shadowRoot.textContent).toContain('Back');
  });

  it('shows the error of a failed read', async () => {
    const { $ } = mount({ replies: { get_state: () => Promise.reject(new Error('boom <b>')) } });
    await flush();
    const alert = $('[role="alert"]');
    expect(alert.textContent).toContain('boom <b>');
    expect(alert.querySelector('b')).toBeNull();
  });

  it('shows each car of the garage with its status and its next job', async () => {
    const { $$, $, click, nav } = mount({ state: garage() });
    await flush();
    const tiles = $$('.ck-car');
    expect(tiles.map((b) => b.dataset.car)).toEqual(['civic', 'model3']);
    expect(tiles[1].querySelector('.ck-chip').dataset.status).toBe('overdue');
    expect(tiles[0].textContent).toContain('41,800 km');
    expect(tiles[0].textContent).toContain('Registration');
    await click('[data-car="model3"]');
    expect(nav.at(-1)).toEqual(['/car/model3', false]);
    expect($('[data-view="car"]')).not.toBeNull();
  });

  it('escapes the name of a car', async () => {
    const state = garage();
    state.cars.civic.name = '<img src=x onerror=alert(1)>';
    const { $ } = mount({ state });
    await flush();
    expect($('.ck-car img')).toBeNull();
    expect($('.ck-car-name').textContent).toBe('<img src=x onerror=alert(1)>');
  });

  it('shows a car with its jobs, its history and its details', async () => {
    const { $, $$ } = mount({ state: garage() }, '/car/civic');
    await flush();
    expect($('h1').textContent).toBe('Civic');
    expect($$('[data-item]').map((li) => li.dataset.item)).toEqual([
      'civic-registration',
      'civic-tire_rotation',
      'civic-engine_oil',
    ]);
    expect($('[data-item="civic-engine_oil"]').textContent).toContain('in 8,200 km or in 169 days');
    expect($('[data-section="history"]').textContent).toContain('Total cost: 84.50');
    expect($('[data-section="car"]').textContent).toContain('1HGFC2F59JA000000');
    expect($('[data-k="appliance"]')).toBeNull();
  });

  it('links the appliance of a car in Home Keeper', async () => {
    const state = garage();
    state.cars.civic.hk_asset_id = 'a1';
    const { $ } = mount({ state }, '/car/civic');
    await flush();
    expect($('[data-k="appliance"]').getAttribute('href')).toBe('/home-keeper/appliances/a1');
  });

  it('links only a path of Home Assistant', async () => {
    const state = garage();
    state.cars.civic.hk_asset_id = 'a1';
    const { el, $ } = mount({ state }, '/car/civic');
    el.host.applianceLink = () => 'javascript:alert(1)';
    el.route = { path: '/car/civic' };
    await flush();
    expect($('[data-k="appliance"]')).toBeNull();
    el.host.applianceLink = () => '//evil.example/x';
    el.route = { path: '/car/civic' };
    expect($('[data-k="appliance"]')).toBeNull();
  });

  it('closes a question on Escape, and stops listening when the tab is gone', async () => {
    const { el, $, click, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect($('[data-confirm]')).toBeNull();
    await click('[data-k="delete-car"]');
    const dialog = $('[data-confirm]');
    dialog.remove();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    el.shadowRoot.appendChild(dialog);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect($('[data-confirm]')).not.toBeNull();
    expect(fake.calls('delete_car')).toEqual([]);
  });

  it('shows the gone notice for a car that is not there', async () => {
    const { $, click, nav } = mount({ state: garage() }, '/car/nope');
    await flush();
    expect($('[data-view="gone"]')).not.toBeNull();
    await click('[data-k="back"]');
    expect(nav.at(-1)).toEqual(['/', false]);
  });

  it('saves a reading, and shows the error of a bad one', async () => {
    const { $, click, type, fake, toasts } = mount({ state: garage() }, '/car/civic');
    await flush();
    type('odometer', '-3');
    await click('[data-k="save-odometer"]');
    expect($('.ck-error').textContent).toBe('Type a number that is 0 or more.');
    expect(fake.calls('set_odometer')).toEqual([]);
    type('odometer', '42000');
    await click('[data-k="save-odometer"]');
    expect(fake.calls('set_odometer')[0]).toMatchObject({ car_id: 'civic', value: 42000 });
    expect(toasts).toContain('Reading saved');
    expect($('.ck-error')).toBeNull();
  });

  it('shows the error of the server for a lower reading', async () => {
    const { $, click, type } = mount(
      {
        state: garage(),
        replies: { set_odometer: () => Promise.reject(new Error('The reading is below the last reading.')) },
      },
      '/car/civic',
    );
    await flush();
    type('odometer', '10');
    await click('[data-k="save-odometer"]');
    expect($('.ck-error').textContent).toBe('The reading is below the last reading.');
  });

  it('logs a service with the jobs of the dialog', async () => {
    const { $, click, type, fake, nav } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="done-civic-engine_oil"]');
    expect(nav.at(-1)).toEqual(['/car/civic/log', false]);
    expect($('[data-log]')).not.toBeNull();
    expect($('[data-k="log-item-civic-engine_oil"]').checked).toBe(true);
    await click('[data-k="log-item-civic-tire_rotation"]');
    type('log-cost', '120');
    type('log-shop', 'Main Street Garage');
    await click('[data-k="log-save"]');
    expect(fake.calls('log_service')[0]).toMatchObject({
      car_id: 'civic',
      items: ['civic-engine_oil', 'civic-tire_rotation'],
      cost: 120,
      shop: 'Main Street Garage',
      reading: 41800,
    });
    expect(nav.at(-1)).toEqual(['/car/civic', true]);
    expect($('[data-log]')).toBeNull();
  });

  it('keeps the Log dialog open with the error of a form with no job', async () => {
    const { $, click, fake } = mount({ state: garage() }, '/car/civic/log');
    await flush();
    await click('[data-k="log-save"]');
    expect($('[data-log] .ck-error').textContent).toBe('Select 1 job or more.');
    expect(fake.calls('log_service')).toEqual([]);
    await click('[data-k="log-cancel"]');
    expect($('[data-log]')).toBeNull();
  });

  it('asks before it deletes a job, a service or a car', async () => {
    const { $, click, fake, nav } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-civic-engine_oil"]');
    expect($('[data-confirm] h3').textContent).toBe('Delete Engine oil?');
    await click('[data-confirm-act="cancel"]');
    expect($('[data-confirm]')).toBeNull();
    expect(fake.calls('delete_item')).toEqual([]);
    await click('[data-k="delete-civic-engine_oil"]');
    await click('[data-confirm-act="ok"]');
    expect(fake.calls('delete_item')[0]).toMatchObject({ item_id: 'civic-engine_oil' });
    await click('[data-k="delete-service-s1"]');
    await click('[data-confirm-act="ok"]');
    expect(fake.calls('delete_service')[0]).toMatchObject({ service_id: 's1' });
    await click('[data-k="delete-car"]');
    expect($('[data-confirm] p').textContent).toContain('appliance stays');
    await click('[data-confirm-act="ok"]');
    expect(fake.calls('delete_car')[0]).toMatchObject({ car_id: 'civic' });
    expect(nav.at(-1)).toEqual(['/', true]);
  });

  it('names the action on the confirm button and counts the records of a car', async () => {
    const { $, click } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-civic-engine_oil"]');
    expect($('[data-confirm-act="ok"]').textContent).toBe('Delete job');
    expect($('#ck-confirm-detail')).toBeNull();
    expect($('[role="alertdialog"]').getAttribute('aria-describedby')).toBe('ck-confirm-text');
    await click('[data-confirm-act="cancel"]');
    await click('[data-k="delete-service-s1"]');
    expect($('[data-confirm-act="ok"]').textContent).toBe('Delete service record');
    await click('[data-confirm-act="cancel"]');
    await click('[data-k="delete-car"]');
    expect($('[data-confirm-act="ok"]').textContent).toBe('Delete car');
    expect($('#ck-confirm-detail').textContent).toBe('This also deletes 3 jobs and 1 service record.');
    const dialog = $('[role="alertdialog"]');
    expect(dialog.getAttribute('aria-describedby')).toBe('ck-confirm-text ck-confirm-detail');
    for (const id of dialog.getAttribute('aria-describedby').split(' ')) expect($(`#${id}`)).not.toBeNull();
  });

  it('saves a date that the user deleted with no event', async () => {
    const state = structuredClone(GARAGE);
    state.cars.civic.first_registered = '2020-02-02';
    const { fake, $, click } = mount({ state }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    $('[data-k="car-registered"]').value = '';
    // A refresh does not bring the date back.
    fake.push();
    await flush();
    expect($('[data-k="car-registered"]').value).toBe('');
    await click('[data-k="car-save"]');
    expect(fake.calls('update_car')[0]).toMatchObject({ first_registered: null });
    // An empty field that the user did not touch sends nothing.
    state.cars.civic.first_registered = null;
    fake.push();
    await flush();
    await click('[data-k="edit-car"]');
    await click('[data-k="car-save"]');
    expect(fake.calls('update_car').slice(1).every((c) => !('first_registered' in c))).toBe(true);
  });

  it('logs and adds no date that the user typed and then deleted', async () => {
    const { el, fake, $, click, type } = mount({ state: structuredClone(GARAGE) }, '/car/civic');
    await flush();
    await click('[data-k="done-civic-engine_oil"]');
    $('[data-k="log-date"]').value = '';
    await click('[data-k="log-save"]');
    expect(fake.calls('log_service')).toEqual([]);
    el.route = { path: '/add' };
    await flush();
    type('add-name', 'Wiped');
    await click('[data-k="add-next"]');
    await click('[data-k="add-next"]');
    type('add-date-registration', '2030-05-05');
    $('[data-k="add-date-registration"]').value = '';
    await click('[data-k="add-next"]');
    expect(fake.calls('add_car')).toHaveLength(1);
    expect(fake.calls('add_car')[0]).not.toHaveProperty('due_dates');
  });

  it('never saves a half-edited date', async () => {
    const { fake, $, click, type } = mount({ state: structuredClone(GARAGE) }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    type('car-name', 'New name');
    const date = $('[data-k="car-registered"]');
    let badInput = true;
    Object.defineProperty(date, 'validity', { value: { get badInput() { return badInput; } } });
    date.reportValidity = vi.fn();
    type('car-registered', '');
    await click('[data-k="car-save"]');
    expect(date.reportValidity).toHaveBeenCalledTimes(1);
    expect(fake.calls('update_car')).toEqual([]);
    badInput = false;
    await click('[data-k="car-save"]');
    expect(fake.calls('update_car')).toEqual([expect.objectContaining({ name: 'New name' })]);
    expect(fake.calls('update_car')[0]).not.toHaveProperty('first_registered');
  });

  it('keeps the focus on the 2 buttons of a question', async () => {
    // A tab of an earlier test can still hold an open question with its own listener.
    document.body.replaceChildren();
    const { el, $, click } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    const cancel = $('[data-confirm-act="cancel"]');
    const ok = $('[data-confirm-act="ok"]');
    const focused = () => el.shadowRoot.activeElement;
    const tab = (shiftKey = false) => {
      const ev = new KeyboardEvent('keydown', { key: 'Tab', shiftKey, cancelable: true });
      document.dispatchEvent(ev);
      return ev;
    };
    expect(focused()).toBe(cancel);
    expect(tab().defaultPrevented).toBe(true);
    expect(focused()).toBe(ok);
    tab();
    expect(focused()).toBe(cancel);
    tab(true);
    expect(focused()).toBe(ok);
    tab(true);
    expect(focused()).toBe(cancel);
    // Focus outside the dialog: Tab goes to the first button, Shift+Tab to the last.
    $('[data-k="delete-car"]').focus();
    tab();
    expect(focused()).toBe(cancel);
    $('[data-k="delete-car"]').focus();
    tab(true);
    expect(focused()).toBe(ok);
    // A key that is not Tab or Escape does not move the focus.
    const enter = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true });
    document.dispatchEvent(enter);
    expect(enter.defaultPrevented).toBe(false);
    expect(focused()).toBe(ok);
  });

  it('ends the listener of a question that a new question replaces', async () => {
    document.body.replaceChildren();
    const { $, click } = mount({ state: garage() }, '/car/civic');
    await flush();
    const added = [];
    const removed = [];
    const add = document.addEventListener;
    const remove = document.removeEventListener;
    document.addEventListener = function (type, fn, ...rest) {
      if (type === 'keydown') added.push(fn);
      return add.call(this, type, fn, ...rest);
    };
    document.removeEventListener = function (type, fn, ...rest) {
      if (type === 'keydown') removed.push(fn);
      return remove.call(this, type, fn, ...rest);
    };
    try {
      await click('[data-k="delete-car"]');
      await click('[data-k="delete-civic-engine_oil"]');
      // The first question's listener is gone before the second one listens.
      expect(added).toHaveLength(2);
      expect(removed).toEqual([added[0]]);
      expect($('[data-confirm-act="ok"]').textContent).toBe('Delete job');
    } finally {
      document.addEventListener = add;
      document.removeEventListener = remove;
    }
  });

  it('stops the Escape that closes a question', async () => {
    // A tab of an earlier test can still hold an open question with its own listener.
    document.body.replaceChildren();
    const { $, click } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    let later = 0;
    const after = () => {
      later += 1;
    };
    document.addEventListener('keydown', after);
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    document.removeEventListener('keydown', after);
    expect($('[data-confirm]')).toBeNull();
    expect(later).toBe(0);
  });

  it('keeps the focus in an open question when the store changes', async () => {
    document.body.replaceChildren();
    const { el, $, click, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    const focused = () => el.shadowRoot.activeElement;
    expect(focused()).toBe($('[data-confirm-act="cancel"]'));
    fake.push();
    await flush();
    expect(focused()).toBe($('[data-confirm-act="cancel"]'));
    $('[data-confirm-act="ok"]').focus();
    fake.push();
    await flush();
    expect(focused()).toBe($('[data-confirm-act="ok"]'));
    // A second change with no new focus call keeps the same button.
    fake.push();
    await flush();
    expect(focused()).toBe($('[data-confirm-act="ok"]'));
  });

  it('keeps the focus in the question when its button has a key of the view', async () => {
    document.body.replaceChildren();
    const { el, $, click, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    // A button of the question with the data-k of a control of the view behind it.
    const cancel = $('[data-confirm-act="cancel"]');
    cancel.dataset.k = 'delete-car';
    fake.push();
    await flush();
    expect(el.shadowRoot.activeElement).toBe(cancel);
  });

  it('keeps an open question when the store changes', async () => {
    const { $, click, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    fake.push();
    await flush();
    expect($('[data-confirm]')).not.toBeNull();
  });

  it('edits and adds a job', async () => {
    const { $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-civic-engine_oil"]');
    type('item-civic-engine_oil-distance', '10000');
    await click('[data-k="item-civic-engine_oil-save"]');
    expect(fake.calls('update_item')[0]).toMatchObject({
      item_id: 'civic-engine_oil',
      interval_distance: 10000,
    });
    // The save sends no field that the user did not touch.
    expect(fake.calls('update_item')[0]).not.toHaveProperty('interval_months');
    await click('[data-k="add-item"]');
    type('item-new-name', 'Wax');
    type('item-new-months', '6');
    await click('[data-k="item-new-save"]');
    expect(fake.calls('add_item')[0]).toMatchObject({
      car_id: 'civic',
      name: 'Wax',
      interval_months: 6,
    });
    await click('[data-k="add-item"]');
    await click('[data-k="item-new-cancel"]');
    expect($('[data-form="item-new"]')).toBeNull();
  });

  it('edits a car', async () => {
    const { click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    type('car-engine', 'K20C');
    type('car-registered', '2018-03-01');
    await click('[data-k="car-save"]');
    expect(fake.calls('update_car')[0]).toMatchObject({
      car_id: 'civic',
      engine_code: 'K20C',
      first_registered: '2018-03-01',
    });
    expect(fake.calls('update_car')[0]).not.toHaveProperty('name');
  });

  it('adds a car in 3 steps', async () => {
    const { $, click, type, fake, nav } = mount(
      { state: garage(), replies: { add_car: { car: { id: 'fit' } } } },
      '/add',
    );
    await flush();
    await click('[data-k="add-next"]');
    expect($('.ck-error').textContent).toBe('Type a name.');
    type('add-name', 'Fit');
    await click('[data-k="add-next"]');
    expect($('[data-step]').dataset.step).toBe('2');
    type('add-odometer', '5000');
    await click('[data-k="add-next"]');
    expect($('[data-step]').dataset.step).toBe('3');
    expect($('[data-k="add-job-engine_oil"]').checked).toBe(true);
    await click('[data-k="add-job-engine_oil"]');
    await click('[data-k="add-next"]');
    const sent = fake.calls('add_car')[0];
    expect(sent).toMatchObject({ name: 'Fit', odometer: 5000, unit: 'km' });
    expect(sent.starter_jobs).not.toContain('engine_oil');
    expect(nav.at(-1)).toEqual(['/car/fit', true]);
  });

  it('changes the starter jobs with the fuel', async () => {
    const { $, $$, click, type } = mount({ state: garage() }, '/add');
    await flush();
    type('add-name', 'EV');
    const fuel = $('[data-k="add-fuel"]');
    fuel.value = 'electric';
    fuel.dispatchEvent(new Event('change', { bubbles: true }));
    await click('[data-k="add-next"]');
    await click('[data-k="add-next"]');
    const jobs = $$('[data-act="add-toggle"]').map((i) => i.dataset.id);
    expect(jobs).not.toContain('engine_oil');
    expect(jobs).toContain('tire_rotation');
  });

  it('saves the settings with the starter job overrides', async () => {
    const { $, click, type, fake } = mount({ state: garage() }, '/settings');
    await flush();
    $('[data-k="tpl-wipers-on"]').click();
    type('tpl-engine_oil-km', '12000');
    await click('[data-k="settings-save"]');
    const call = fake.calls('set_settings')[0];
    expect(call).not.toHaveProperty('unit');
    expect(call.templates).toEqual({ wipers: { enabled: false }, engine_oil: { km: 12000 } });
  });

  it('lists the car presets and says that Home Keeper holds them', async () => {
    const state = garage();
    state.presets = {
      status: 'registered',
      preset_ids: ['car_keeper/volvo_life_low', 'car_keeper/volvo_alert_binary_sensor_on'],
      error: null,
      rows: [{ domain: 'volvo', brand: 'Volvo <Cars>', duties: ['annual_service', 'check_tires'] }],
    };
    const { $, $$ } = mount({ state }, '/settings');
    await flush();
    expect($('[data-k="presets-status"]').textContent).toBe('2 presets are in Home Keeper.');
    expect($('[data-k="presets-status"]').dataset.status).toBe('registered');
    const row = $$('[data-preset]')[0];
    expect(row.dataset.preset).toBe('volvo');
    expect(row.textContent).toContain('Volvo <Cars>');
    expect(row.innerHTML).not.toContain('<Cars>');
    expect(row.textContent).toContain('Annual service, Check the tires');
  });

  it.each([
    [{ status: 'registered', preset_ids: ['a'] }, '1 preset is in Home Keeper.'],
    [{ status: 'no_service' }, 'Your Home Keeper cannot take presets from a companion.'],
    [{ status: 'failed', error: 'rows[0]: bad' }, 'Home Keeper refused the presets: rows[0]: bad'],
    [{ status: 'waiting' }, 'Car Keeper is sending the presets to Home Keeper.'],
    [{}, 'Car Keeper is sending the presets to Home Keeper.'],
    [{ status: 'paused' }, 'Car Keeper is sending the presets to Home Keeper.'],
  ])('says the preset status %o', async (presets, text) => {
    const state = garage();
    state.presets = presets;
    const { $ } = mount({ state }, '/settings');
    await flush();
    expect($('[data-k="presets-status"]').textContent).toContain(text);
  });

  it('shows the error of a refused call as a toast', async () => {
    const { click, toasts } = mount(
      { state: garage(), replies: { delete_item: () => Promise.reject(new Error('Only an admin can do this.')) } },
      '/car/civic',
    );
    await flush();
    await click('[data-k="delete-civic-engine_oil"]');
    await click('[data-confirm-act="ok"]');
    expect(toasts).toContain('Only an admin can do this.');
  });

  it('opens the garage of an old fixture with no car', async () => {
    const { $ } = mount({ state: fixture() }, '/car/x');
    await flush();
    expect($('[data-view="gone"]')).not.toBeNull();
  });

  // ── The open forms ────────────────────────────────────────────────────────

  /** A service call that waits for the test. */
  const waiting = () => {
    const calls = [];
    const reply = () => new Promise((resolve, reject) => calls.push({ resolve, reject }));
    return { calls, reply };
  };

  it('shows the error of a save as a toast when its form is closed', async () => {
    const { calls, reply } = waiting();
    const { el, click, type, toasts } = mount(
      { state: garage(), replies: { set_odometer: reply, update_car: reply } },
      '/car/civic',
    );
    await flush();
    await click('[data-k="edit-car"]');
    type('car-name', 'New');
    await click('[data-k="car-save"]');
    await click('[data-form="car"] [data-act="cancel"]');
    calls[0].reject(new Error('No car.'));
    await flush();
    expect(toasts).toEqual(['No car.']);
    type('odometer', '50000');
    await click('[data-act="odometer"]');
    el.route = { path: '/' };
    calls[1].reject(new Error('No reading.'));
    await flush();
    expect(toasts).toEqual(['No car.', 'No reading.']);
  });

  it('closes a saved form when a second Save with a bad value came before the reply', async () => {
    const { calls, reply } = waiting();
    const { $, click, type } = mount({ state: garage(), replies: { correct_odometer: reply } }, '/car/civic');
    await flush();
    await click('[data-k="correct-odometer"]');
    type('correct-value', '40000');
    await click('[data-k="correct-save"]');
    type('correct-value', '');
    await click('[data-k="correct-save"]');
    expect(calls.length).toBe(1);
    expect($('[data-form="correct"] .ck-error')).toBeNull();
    type('correct-value', '40000');
    calls[0].resolve({});
    await flush();
    expect($('[data-form="correct"]')).toBeNull();
  });

  it('drops the typed text of a car when its unit changes, with a message', async () => {
    const { $, click, type, fake, toasts } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-civic-engine_oil"]');
    type('item-civic-engine_oil-distance', '12000');
    await click('[data-k="correct-odometer"]');
    fake.state.cars.civic.notes = 'Other';
    fake.push();
    await flush();
    expect($('[data-k="item-civic-engine_oil-distance"]').value).toBe('12000');
    expect(toasts).toEqual([]);
    Object.assign(fake.state.cars.civic, { unit: 'mi' });
    fake.push();
    await flush();
    expect($('[data-k="item-civic-engine_oil-distance"]')).toBeNull();
    // A form with no typed text has nothing in the old unit.
    expect($('[data-form="correct"]')).not.toBeNull();
    const text = 'The distance unit of this car changed. Type your changes again.';
    expect(toasts).toEqual([text]);
    fake.push();
    await flush();
    expect(toasts).toEqual([text]);
  });

  it('shows no message when the admin saves a new unit', async () => {
    const { $, click, type, fake, toasts } = mount(
      {
        state: garage(),
        replies: {
          update_car: () => {
            fake.state.cars.civic.unit = 'mi';
            return {};
          },
        },
      },
      '/car/civic',
    );
    await flush();
    await click('[data-k="edit-car"]');
    type('car-unit', 'mi');
    await click('[data-k="car-save"]');
    expect($('[data-form="car"]')).toBeNull();
    expect(toasts).toEqual(['Saved']);
  });

  it('puts the new odometer in an open Log service form when the unit changes', async () => {
    const { $, type, fake, toasts } = mount({ state: garage() }, '/car/civic/log');
    await flush();
    type('log-reading', '41900');
    type('log-shop', 'Joe');
    fake.state.cars.civic.unit = 'mi';
    fake.state.cars.civic.odometer.value = 25973.3;
    fake.push();
    await flush();
    expect($('[data-k="log-reading"]').value).toBe('25973.3');
    expect($('[data-k="log-shop"]').value).toBe('Joe');
    expect(toasts.length).toBe(1);
  });

  it('keeps the typed text of each form when the store changes', async () => {
    const { $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    await click('[data-k="edit-civic-engine_oil"]');
    await click('[data-k="add-item"]');
    type('car-name', 'Civic Type');
    type('item-civic-engine_oil-months', '9');
    type('item-new-name', 'Wax');
    type('odometer', '42');
    $('[data-k="item-civic-engine_oil-task"]').click();
    // A sensor reading and a write of the sync arrive.
    fake.state.cars.civic.odometer.value = 41900;
    fake.state.cars.civic.plate = 'NEW 1';
    fake.push();
    await flush();
    expect($('.ck-big').textContent).toBe('41,900 km');
    expect($('[data-k="car-name"]').value).toBe('Civic Type');
    // A control that the user did not touch shows the new value.
    expect($('[data-k="car-plate"]').value).toBe('NEW 1');
    expect($('[data-k="item-civic-engine_oil-months"]').value).toBe('9');
    expect($('[data-k="item-civic-engine_oil-task"]').checked).toBe(false);
    expect($('[data-k="item-new-name"]').value).toBe('Wax');
    expect($('[data-k="odometer"]').value).toBe('42');
  });

  // A different admin or an import changed the record, and this tab does not know it yet.
  it('sends only the changed controls of each form', async () => {
    const { el, $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    await click('[data-k="edit-civic-engine_oil"]');
    type('car-plate', 'NEW 1');
    $('[data-k="item-civic-engine_oil-task"]').click();
    Object.assign(fake.state.cars.civic, { name: 'Other', vin: 'OTHER' });
    await click('[data-k="car-save"]');
    const { type: _t, id: _i, ...car } = fake.calls('update_car')[0];
    expect(car).toEqual({ car_id: 'civic', plate: 'NEW 1' });
    await click('[data-k="item-civic-engine_oil-save"]');
    const { type: _u, id: _j, ...item } = fake.calls('update_item')[0];
    expect(Object.keys(item).sort()).toEqual(['add_task', 'item_id']);
    el.route = { path: '/settings' };
    await flush();
    await click('[data-k="settings-save"]');
    expect(fake.calls('set_settings')).toEqual([]);
    type('tpl-engine_oil-km', '12000');
    await click('[data-k="settings-save"]');
    const { type: _v, id: _k, ...settings } = fake.calls('set_settings')[0];
    expect(settings).toEqual({ templates: { engine_oil: { km: 12000 } } });
  });

  it('keeps the typed settings when the store changes', async () => {
    const { $, type, fake } = mount({ state: garage() }, '/settings');
    await flush();
    type('tpl-engine_oil-km', '12000');
    $('[data-k="tpl-wipers-on"]').click();
    fake.push();
    await flush();
    expect($('[data-k="tpl-engine_oil-km"]').value).toBe('12000');
    expect($('[data-k="tpl-wipers-on"]').checked).toBe(false);
  });

  it('keeps a form with its text and the error when the save fails', async () => {
    const { $, click, type } = mount(
      { state: garage(), replies: { update_car: () => Promise.reject(new Error('The year is <b>bad</b>.')) } },
      '/car/civic',
    );
    await flush();
    await click('[data-k="edit-car"]');
    type('car-year', '1');
    await click('[data-k="car-save"]');
    expect($('[data-form="car"] [role="alert"]').textContent).toBe('The year is <b>bad</b>.');
    expect($('[data-k="car-year"]').value).toBe('1');
    await click('[data-k="car-cancel"]');
    expect($('[data-form="car"]')).toBeNull();
  });

  it('sends a form 1 time for 2 clicks on Save', async () => {
    let done;
    const { $, type, click, fake } = mount(
      { state: garage(), replies: { add_item: () => new Promise((resolve) => (done = resolve)) } },
      '/car/civic',
    );
    await flush();
    await click('[data-k="add-item"]');
    type('item-new-name', 'Wax');
    await click('[data-k="item-new-save"]');
    await click('[data-k="item-new-save"]');
    expect(fake.calls('add_item')).toHaveLength(1);
    done({});
    await flush();
    expect($('[data-form="item-new"]')).toBeNull();
  });

  it('closes a form with no change, with no call, and drops the text on another page', async () => {
    const { el, $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-civic-engine_oil"]');
    await click('[data-k="item-civic-engine_oil-save"]');
    expect($('[data-form="item-civic-engine_oil"]')).toBeNull();
    expect(fake.calls('update_item')).toEqual([]);
    await click('[data-k="edit-car"]');
    type('car-name', 'X');
    // The Log dialog is on the same page.
    el.route = { path: '/car/civic/log' };
    expect($('[data-k="car-name"]').value).toBe('X');
    el.route = { path: '/car/model3' };
    el.route = { path: '/car/civic' };
    expect($('[data-form="car"]')).toBeNull();
  });

  it('shows a change that came while the connection was away', async () => {
    const { el, $, fake } = mount({ state: garage() });
    await flush();
    fake.state.cars.civic.name = 'Changed away';
    fake.reconnect();
    await flush();
    expect($('[data-car="civic"]').textContent).toContain('Changed away');
    el.remove();
    expect(fake.listeners()).toBe(0);
  });

  it('keeps the page with an open form when a later read fails', async () => {
    let fail = false;
    const { $, click, type, fake } = mount(
      { replies: { get_state: () => (fail ? Promise.reject(new Error('boom')) : garage()) } },
      '/car/civic',
    );
    await flush();
    await click('[data-k="edit-car"]');
    type('car-name', 'X');
    fail = true;
    fake.push();
    await flush();
    expect($('[role="alert"]').textContent).toContain('boom');
    expect($('[data-k="car-name"]').value).toBe('X');
    fail = false;
    fake.push();
    await flush();
    expect($('[role="alert"]')).toBeNull();
  });

  it('corrects the due date of a date job, and adds a date job', async () => {
    const { $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-civic-registration"]');
    expect($('[data-k="item-civic-registration-due"]').value).toBe('2026-11-01');
    expect($('[data-k="item-civic-registration-distance"]')).toBeNull();
    type('item-civic-registration-due', '2027-02-03');
    await click('[data-k="item-civic-registration-save"]');
    expect(fake.calls('update_item')[0]).toMatchObject({
      item_id: 'civic-registration',
      due_date: '2027-02-03',
    });
    await click('[data-k="add-item"]');
    expect($('[data-k="item-new-due"]')).toBeNull();
    const kind = $('[data-k="item-new-kind"]');
    kind.value = 'date';
    kind.dispatchEvent(new Event('change', { bubbles: true }));
    type('item-new-name', 'Road tax');
    type('item-new-due', '2027-05-01');
    await click('[data-k="item-new-save"]');
    expect(fake.calls('add_item')[0]).toMatchObject({ kind: 'date', due_date: '2027-05-01' });
  });

  it('shows the next due date of a date job that was done', async () => {
    const state = garage();
    state.items['civic-registration'].due.date_limit = '2027-11-01';
    const { $, click } = mount({ state }, '/car/civic');
    await flush();
    await click('[data-k="edit-civic-registration"]');
    expect($('[data-k="item-civic-registration-due"]').value).toBe('2027-11-01');
  });

  it('has the warning window of a car and of a job behind Advanced', async () => {
    const { $, click, type, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="edit-car"]');
    expect($('[data-k="car-lead-days"]')).toBeNull();
    expect($('[data-k="car-advanced"]').getAttribute('aria-expanded')).toBe('false');
    await click('[data-k="car-advanced"]');
    expect($('[data-k="car-advanced"]').getAttribute('aria-expanded')).toBe('true');
    expect($('[data-k="car-lead-days"]').value).toBe(String(GARAGE.cars.civic.lead_days));
    type('car-lead-days', '10');
    type('car-lead-distance', '300');
    await click('[data-k="car-save"]');
    expect(fake.calls('update_car')[0]).toMatchObject({ lead_days: 10, lead_distance: 300 });
    await click('[data-k="edit-civic-engine_oil"]');
    await click('[data-k="item-civic-engine_oil-advanced"]');
    const days = $('[data-k="item-civic-engine_oil-lead-days"]');
    expect(days.value).toBe('');
    expect(days.placeholder).toBe(String(GARAGE.cars.civic.lead_days));
    type('item-civic-engine_oil-lead-days', '5');
    await click('[data-k="item-civic-engine_oil-save"]');
    expect(fake.calls('update_item')[0]).toMatchObject({ lead_days: 5 });
  });

  it('corrects the odometer, with an offset only for a sensor', async () => {
    const state = garage();
    const { el, $, click, type, fake } = mount({ state }, '/car/civic');
    await flush();
    await click('[data-k="correct-odometer"]');
    expect($('[data-k="correct-value"]').value).toBe('41800');
    expect($('[data-k="correct-offset"]')).toBeNull();
    type('correct-value', '-1');
    await click('[data-k="correct-save"]');
    expect($('.ck-error').textContent).toBe('Type a number that is 0 or more.');
    type('correct-value', '40000');
    await click('[data-k="correct-save"]');
    expect(fake.calls('correct_odometer')[0]).toMatchObject({ car_id: 'civic', value: 40000 });
    expect($('[data-form="correct"]')).toBeNull();
    Object.assign(fake.state.cars.civic.odometer, { source: 'entity', entity_id: 'sensor.a', offset: 5 });
    fake.push();
    await flush();
    await click('[data-k="correct-odometer"]');
    expect($('[data-k="correct-offset"]').value).toBe('5');
    // A new reading arrives while the form is open.
    fake.state.cars.civic.odometer.value = 42000;
    fake.push();
    await flush();
    expect($('[data-k="correct-value"]').value).toBe('42000');
    type('correct-offset', '120000');
    await click('[data-k="correct-save"]');
    const { type: _t, id: _i, ...sent } = fake.calls('correct_odometer')[1];
    expect(sent).toEqual({ car_id: 'civic', offset: 120000 });
    await click('[data-k="correct-odometer"]');
    await click('[data-k="correct-save"]');
    expect($('[data-form="correct"]')).toBeNull();
    expect(fake.calls('correct_odometer')).toHaveLength(2);
    el.remove();
  });

  it('asks for the due dates of a new car, and adds only the jobs with a date', async () => {
    const { $, $$, click, type, fake } = mount(
      { state: garage(), replies: { add_car: { car: { id: 'fit' } } } },
      '/add',
    );
    await flush();
    type('add-name', 'Fit');
    await click('[data-k="add-next"]');
    await click('[data-k="add-next"]');
    const dates = $$('[data-section="due-dates"] input').map((i) => i.dataset.k);
    expect(dates).toEqual(['add-date-registration', 'add-date-insurance', 'add-date-inspection']);
    expect($('[data-k="add-job-registration"]')).toBeNull();
    type('add-date-insurance', '2027-03-01');
    fake.push();
    await flush();
    expect($('[data-k="add-date-insurance"]').value).toBe('2027-03-01');
    await click('[data-k="add-next"]');
    const sent = fake.calls('add_car')[0];
    expect(sent.due_dates).toEqual({ insurance: '2027-03-01' });
    expect(sent.starter_jobs).toContain('insurance');
    expect(sent.starter_jobs).not.toContain('registration');
  });

  // ── The dialogs and the keyboard ──────────────────────────────────────────

  const press = (key, shiftKey = false) => {
    const ev = new KeyboardEvent('keydown', { key, shiftKey, cancelable: true });
    document.dispatchEvent(ev);
    return ev;
  };

  it('closes an open question when the page changes or the tab goes', async () => {
    document.body.replaceChildren();
    const { el, $, click, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    await click('[data-k="delete-car"]');
    el.route = { path: '/car/civic' };
    expect($('[data-confirm]')).not.toBeNull();
    el.route = { path: '/car/model3' };
    expect($('[data-confirm]')).toBeNull();
    await click('[data-k="delete-car"]');
    el.remove();
    expect($('[data-confirm]')).toBeNull();
    expect(fake.calls('delete_car')).toEqual([]);
  });

  it('gives the Log dialog the focus, Escape and a Tab trap', async () => {
    document.body.replaceChildren();
    const { el, $, click, nav, fake } = mount({ state: garage() }, '/car/civic');
    await flush();
    const focused = () => el.shadowRoot.activeElement?.dataset.k;
    $('[data-k="done-civic-engine_oil"]').focus();
    await click('[data-k="done-civic-engine_oil"]');
    expect(focused()).toBe('log-item-civic-registration');
    // Shift+Tab goes from the first control to the last one, and Tab goes back.
    expect(press('Tab', true).defaultPrevented).toBe(true);
    expect(focused()).toBe('log-save');
    press('Tab');
    expect(focused()).toBe('log-item-civic-registration');
    // In the middle, the browser moves the focus.
    $('[data-k="log-date"]').focus();
    expect(press('Tab').defaultPrevented).toBe(false);
    // The page behind never keeps the focus.
    $('[data-k="edit-car"]').focus();
    press('Tab');
    expect(focused()).toBe('log-item-civic-registration');
    // A change of the store does not move the focus.
    $('[data-k="log-shop"]').focus();
    fake.push();
    await flush();
    expect(focused()).toBe('log-shop');
    expect(press('Enter').defaultPrevented).toBe(false);
    let later = 0;
    const after = () => (later += 1);
    document.addEventListener('keydown', after);
    press('Escape');
    document.removeEventListener('keydown', after);
    expect(later).toBe(0);
    expect($('[data-log]')).toBeNull();
    expect(nav.at(-1)).toEqual(['/car/civic', true]);
    expect(focused()).toBe('done-civic-engine_oil');
  });

  it('leaves the keys alone with no dialog, and when the tab is gone', async () => {
    document.body.replaceChildren();
    const { el, $, nav } = mount({ state: garage() }, '/car/civic');
    await flush();
    const moves = nav.length;
    expect(press('Tab').defaultPrevented).toBe(false);
    press('Escape');
    expect(nav).toHaveLength(moves);
    el.route = { path: '/car/civic/log' };
    expect($('[data-log]')).not.toBeNull();
    el.remove();
    press('Escape');
    expect(nav).toHaveLength(moves);
  });
});

describe('the editor of a service record', () => {
  const open = async (opts) => {
    document.body.replaceChildren();
    const page = mount({ state: garage(), ...opts }, '/car/civic');
    await flush();
    await page.click('[data-k="edit-service-s1"]');
    return page;
  };

  it('opens in the place of the record, and sends only the changed field', async () => {
    const { $, $$, fake, click, type } = await open();
    expect($$('[data-service="s1"]')).toHaveLength(1);
    expect($('[data-service="s1"] [data-act="delete-service"]')).toBeNull();
    expect($('[data-k="service-s1-date"]').value).toBe('2026-04-02');
    expect($('[data-k="service-s1-reading"]').value).toBe('35000');
    expect($('[data-k="service-s1-shop"]').value).toBe('Main Street Garage');
    expect($('[data-k="service-s1-job-civic-engine_oil"]').checked).toBe(true);
    expect($('[data-k="service-s1-job-civic-registration"]').checked).toBe(false);
    type('service-s1-cost', '90');
    fake.push();
    await flush();
    expect($('[data-k="service-s1-cost"]').value).toBe('90');
    await click('[data-k="service-s1-save"]');
    const calls = fake.calls('update_service');
    expect(calls).toEqual([{ type: 'car_keeper/update_service', service_id: 's1', cost: 90 }]);
    expect($('[data-form="service-s1"]')).toBeNull();
  });

  it('closes with no call for no change, and on Cancel', async () => {
    const { $, fake, click, type } = await open();
    await click('[data-k="service-s1-save"]');
    expect($('[data-form="service-s1"]')).toBeNull();
    await click('[data-k="edit-service-s1"]');
    type('service-s1-shop', 'X');
    await click('[data-k="service-s1-cancel"]');
    await click('[data-k="edit-service-s1"]');
    expect($('[data-k="service-s1-shop"]').value).toBe('Main Street Garage');
    expect(fake.calls('update_service')).toEqual([]);
  });

  it('empties a filled reading when the date changes', async () => {
    const state = garage();
    state.services.s1.reading_filled = true;
    const { $, type } = await open({ state });
    type('service-s1-date', '2026-04-01');
    $('[data-k="service-s1-date"]').dispatchEvent(new Event('change', { bubbles: true }));
    expect($('[data-k="service-s1-reading"]').value).toBe('');
    expect($('[data-k="service-s1-date"]').value).toBe('2026-04-01');
  });

  it('refuses a record with no job', async () => {
    const { $, fake, click } = await open();
    await click('[data-k="service-s1-job-civic-engine_oil"]');
    await click('[data-k="service-s1-save"]');
    expect($('[data-form="service-s1"] [role="alert"]').textContent).toBe('Select 1 job or more.');
    expect(fake.calls('update_service')).toEqual([]);
  });

  it('keeps the typed text after an error', async () => {
    const { $, click, type } = await open({
      replies: { update_service: () => Promise.reject({ message: 'No.' }) },
    });
    type('service-s1-notes', 'New');
    await click('[data-k="service-s1-save"]');
    expect($('[data-form="service-s1"] [role="alert"]').textContent).toBe('No.');
    expect($('[data-k="service-s1-notes"]').value).toBe('New');
  });
});

describe('the parts of a job', () => {
  const assets = [
    {
      id: 'hk1',
      name: 'Civic',
      parts: [
        { id: 'p1', name: 'Filter <b>', type: 'consumable', stock: 6, stock_unit: '' },
        { id: 'p2', name: 'Oil', type: 'consumable', stock: 10, stock_unit: 'l', consume_quantity: 4 },
      ],
    },
  ];
  const open = async (call_service, parts = []) => {
    document.body.replaceChildren();
    const state = garage();
    state.cars.civic.hk_asset_id = 'hk1';
    state.items['civic-engine_oil'].parts = parts;
    const page = mount({ state, replies: { call_service } }, '/car/civic');
    await flush();
    await page.click('[data-k="edit-civic-engine_oil"]');
    return page;
  };
  const LIST = '[data-section="parts"]';
  const FORM = 'item-civic-engine_oil';

  it('selects a part with its amount', async () => {
    const { $, $$, fake, click, type } = await open({ response: { assets } });
    expect(fake.send.mock.calls.map((c) => c[0]).filter((m) => m.type === 'call_service')).toEqual([
      { type: 'call_service', domain: 'home_keeper', service: 'list_assets', return_response: true },
    ]);
    expect($$(`${LIST} [data-part]`).map((row) => row.textContent.replace(/\s+/g, ' ').trim())).toEqual([
      'Filter <b> 6 in stock',
      'Oil 10 l in stock',
    ]);
    expect($$(`${LIST} [type="number"]`)).toHaveLength(0);
    await click(`[data-k="${FORM}-part-hk1/p2"]`);
    expect($(`[data-k="${FORM}-amount-hk1/p2"]`).value).toBe('4');
    type(`${FORM}-amount-hk1/p2`, '0');
    await click(`[data-k="${FORM}-save"]`);
    expect($(`[data-form="${FORM}"] [role="alert"]`).textContent).toBe('Type an amount above 0.');
    type(`${FORM}-amount-hk1/p2`, '4.5');
    await click(`[data-k="${FORM}-save"]`);
    expect(fake.calls('update_item')).toEqual([
      {
        type: 'car_keeper/update_item',
        item_id: 'civic-engine_oil',
        parts: [{ asset_id: 'hk1', part_id: 'p2', quantity: 4.5 }],
      },
    ]);
  });

  it('shows a deleted part, and sends no parts for another change', async () => {
    const gone = { asset_id: 'hk1', part_id: 'gone', quantity: 1 };
    const { $, fake, click, type } = await open({ response: { assets } }, [gone]);
    expect($(`${LIST} [data-part="hk1/gone"]`).textContent).toContain('Deleted part');
    expect($(`[data-k="${FORM}-part-hk1/gone"]`).checked).toBe(true);
    type(`${FORM}-name`, 'Oil');
    await click(`[data-k="${FORM}-save"]`);
    expect(fake.calls('update_item')).toEqual([
      { type: 'car_keeper/update_item', item_id: 'civic-engine_oil', name: 'Oil' },
    ]);
  });

  it('shows no list when Home Keeper is away', async () => {
    const { $ } = await open(() => Promise.reject(new Error('gone')), [{ asset_id: 'a', part_id: 'b', quantity: 1 }]);
    expect($(LIST)).toBeNull();
    expect($(`[data-form="${FORM}"]`)).not.toBeNull();
  });

  it('sends the parts of a new job', async () => {
    const { fake, click, type } = await open({ response: { assets } });
    await click('[data-k="add-item"]');
    type('item-new-name', 'Oil');
    await click('[data-k="item-new-part-hk1/p1"]');
    await click('[data-k="item-new-save"]');
    expect(fake.calls('add_item')[0]).toMatchObject({
      name: 'Oil',
      parts: [{ asset_id: 'hk1', part_id: 'p1', quantity: 1 }],
    });
  });
});
