import { describe, expect, it } from 'vitest';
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
      interval_months: 12,
      add_task: true,
      enabled: true,
    });
    await click('[data-k="add-item"]');
    type('item-new-name', 'Wax');
    type('item-new-months', '6');
    await click('[data-k="item-new-save"]');
    expect(fake.calls('add_item')[0]).toMatchObject({
      car_id: 'civic',
      name: 'Wax',
      interval_distance: null,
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
      name: 'Civic',
      engine_code: 'K20C',
      first_registered: '2018-03-01',
      odometer_source: 'manual',
      year: 2018,
    });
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
    const { $, click, fake } = mount({ state: garage() }, '/settings');
    await flush();
    $('[data-k="tpl-wipers-on"]').click();
    $('[data-k="tpl-engine_oil-km"]').value = '12000';
    await click('[data-k="settings-save"]');
    const call = fake.calls('set_settings')[0];
    expect(call.unit).toBe('km');
    expect(call.templates.wipers).toMatchObject({ enabled: false });
    expect(call.templates.engine_oil).toMatchObject({ km: 12000, months: 12, enabled: true });
    expect(call.templates.registration).not.toHaveProperty('km');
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
});
