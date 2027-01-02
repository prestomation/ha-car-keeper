import type { Locator } from '@playwright/test';
import { carKeeper } from '../ha-ws';
import { adminState, carsTab, civicParts, expect, odometer, openTab, test, trackErrors, userState } from './helpers';

test.describe('Cars tab', () => {
  test('shows the garage with each car and its status @responsive', async ({ page }) => {
    const errors = trackErrors(page);
    const tab = await openTab(page);
    await expect(tab.locator('.ck-car')).toHaveCount(2);
    await expect(tab.locator('[data-car="civic"] .ck-car-name')).toHaveText('Civic');
    await expect(tab.locator('[data-car="model3"] .ck-chip')).toHaveAttribute('data-status', 'overdue');
    expect(errors).toEqual([]);
  });

  test('an unknown path opens the garage', async ({ page }) => {
    const tab = await openTab(page, '/nope');
    await expect(tab.locator('[data-view="garage"]')).toBeVisible();
  });

  test('opens a car, and Back goes to the garage', async ({ page }) => {
    const tab = await openTab(page);
    await tab.locator('[data-car="civic"]').click();
    await expect(page).toHaveURL(/\/home-keeper\/cars\/car\/civic$/);
    await expect(tab.locator('h1')).toHaveText('Civic');
    await expect(tab.locator('[data-section="history"]')).toContainText('Main Street Garage');
    await tab.locator('[data-k="back"]').first().click();
    await expect(tab.locator('[data-view="garage"]')).toBeVisible();
  });

  test('saves a typed reading, and refuses a lower one @responsive', async ({ page }) => {
    const before = await odometer('civic');
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="odometer"]').fill(String(before - 100));
    await tab.locator('[data-k="save-odometer"]').click();
    await expect(tab.locator('.ck-error')).toBeVisible();
    await tab.locator('[data-k="odometer"]').fill(String(before + 25));
    await tab.locator('[data-k="save-odometer"]').click();
    await expect(tab.locator('[data-section="odometer"] .ck-big')).toContainText(
      (before + 25).toLocaleString('en-US'),
    );
    expect(await odometer('civic')).toBe(before + 25);
  });

  test('corrects the odometer to a lower reading @responsive', async ({ page }) => {
    const before = await odometer('civic');
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="correct-odometer"]').click();
    await tab.locator('[data-k="correct-value"]').fill(String(before - 50));
    await tab.locator('[data-k="correct-save"]').click();
    await expect(tab.locator('[data-k="correct-value"]')).toHaveCount(0);
    expect(await odometer('civic')).toBe(before - 50);
    await carKeeper('correct_odometer', { car_id: 'civic', value: before });
  });

  test('corrects a past service, and keeps its other fields @responsive', async ({ page }) => {
    const { service } = await carKeeper<{ service: Record<string, any> }>('log_service', {
      car_id: 'civic',
      items: ['civic-engine_oil'],
      date: '2026-05-01',
      shop: 'Shop before',
      cost: 418,
    });
    const tab = await openTab(page, '/car/civic');
    await tab.locator(`[data-k="edit-service-${service.id}"]`).click();
    const form = tab.locator(`[data-form="service-${service.id}"]`);
    await expect(form.locator(`[data-k="service-${service.id}-shop"]`)).toHaveValue('Shop before');
    await form.locator(`[data-k="service-${service.id}-cost"]`).fill('41.80');
    await form.locator('[data-act="service-save"]').click();
    const row = tab.locator(`[data-service="${service.id}"]`);
    await expect(row).toContainText('Shop before · 41.80');
    await expect(form).toHaveCount(0);
    const after = (await adminState()).services[service.id];
    expect(after).toMatchObject({ cost: 41.8, date: '2026-05-01', shop: 'Shop before', items: ['civic-engine_oil'] });
    await carKeeper('delete_service', { service_id: service.id });
  });

  test('selects a part of Home Keeper for a job @responsive', async ({ page }) => {
    await civicParts();
    await carKeeper('update_item', { item_id: 'civic-engine_oil', parts: [] });
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="edit-civic-engine_oil"]').click();
    const parts = tab.locator('[data-section="parts"]');
    await expect(parts).toContainText('10 l in stock');
    await parts.getByLabel('Engine oil 0W-20').check();
    await expect(parts.getByLabel('Amount (l)')).toHaveValue('4');
    await parts.getByLabel('Amount (l)').fill('4.5');
    await tab.locator('[data-k="item-civic-engine_oil-save"]').click();
    await expect(parts).toHaveCount(0);
    const [link] = (await adminState()).items['civic-engine_oil'].parts;
    expect(link.quantity).toBe(4.5);
    await carKeeper('update_item', { item_id: 'civic-engine_oil', parts: [] });
  });

  test('an open form keeps its text when a reading arrives @responsive', async ({ page }) => {
    const before = await odometer('civic');
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="edit-car"]').click();
    await tab.locator('[data-k="car-name"]').fill('Typed name');
    await carKeeper('set_odometer', { car_id: 'civic', value: before + 7 });
    await expect(tab.locator('[data-section="odometer"] .ck-big')).toContainText(
      (before + 7).toLocaleString('en-US'),
    );
    await expect(tab.locator('[data-k="car-name"]')).toHaveValue('Typed name');
    await tab.locator('[data-k="car-cancel"]').click();
    await tab.locator('[data-k="edit-car"]').click();
    await expect(tab.locator('[data-k="car-name"]')).toHaveValue('Civic');
  });

  test('a refresh does not disturb a date that a user types key by key', async ({ page }) => {
    const before = await odometer('civic');
    const tab = await openTab(page, '/car/civic');
    const big = tab.locator('[data-section="odometer"] .ck-big');
    await tab.locator('[data-k="edit-car"]').click();
    const date = tab.locator('[data-k="car-registered"]');
    await date.fill('');
    await date.focus();
    let value = before;
    for (const key of '03142021') {
      await page.keyboard.press(key);
      value += 1;
      await carKeeper('set_odometer', { car_id: 'civic', value });
      await expect(big).toContainText(value.toLocaleString('en-US'));
    }
    await expect(date).toHaveValue('2021-03-14');
    await expect(date).toBeFocused();
    await tab.locator('[data-k="car-cancel"]').click();
  });

  test('a half-edited date never clears the stored date', async ({ page }) => {
    const stored = async () => (await carKeeper('get_state')).cars.civic.first_registered;
    const before = await stored();
    await carKeeper('update_car', { car_id: 'civic', first_registered: '2021-03-14' });
    try {
      const tab = await openTab(page, '/car/civic');
      await tab.locator('[data-k="edit-car"]').click();
      const date = tab.locator('[data-k="car-registered"]');
      const save = tab.locator('[data-k="car-save"]');
      await expect(date).toHaveValue('2021-03-14');
      await date.focus();
      await page.keyboard.press('Backspace');
      await carKeeper('set_odometer', { car_id: 'civic', value: (await odometer('civic')) + 1 });
      await save.click();
      await expect(date).toBeFocused();
      await expect(save).toBeVisible();
      expect(await stored()).toBe('2021-03-14');
      for (const key of '04') await page.keyboard.press(key);
      await expect(date).toHaveValue('2021-04-14');
      await save.click();
      await expect(save).toBeHidden();
      expect(await stored()).toBe('2021-04-14');
    } finally {
      await carKeeper('update_car', { car_id: 'civic', first_registered: before });
    }
  });

  test('a date that the user deletes part by part is empty at the save', async ({ page }) => {
    const wipe = async (date: Locator) => {
      await date.focus();
      for (const key of ['Backspace', 'Tab', 'Backspace', 'Tab', 'Backspace']) await page.keyboard.press(key);
      await expect(date).toHaveValue('');
    };
    const state = async () => carKeeper('get_state');
    const before = await state();
    await carKeeper('update_car', { car_id: 'civic', first_registered: '2021-03-14' });
    try {
      const tab = await openTab(page, '/car/civic');
      await tab.locator('[data-k="edit-car"]').click();
      await wipe(tab.locator('[data-k="car-registered"]'));
      await tab.locator('[data-k="car-save"]').click();
      await expect(tab.locator('[data-k="car-save"]')).toBeHidden();
      expect.soft((await state()).cars.civic.first_registered).toBeNull();

      await tab.locator('[data-k="done-civic-engine_oil"]').click();
      await wipe(tab.locator('[data-k="log-date"]'));
      await tab.locator('[data-k="log-save"]').click();
      await expect.soft(tab.locator('[data-log] [role="alert"]')).toBeVisible();
      expect.soft(Object.keys((await state()).services)).toEqual(Object.keys(before.services));
      await page.keyboard.press('Escape');

      await openTab(page, '/add');
      await tab.locator('[data-k="add-name"]').fill('Wiped');
      await tab.locator('[data-k="add-next"]').click();
      await tab.locator('[data-k="add-next"]').click();
      const due = tab.locator('[data-k^="add-date-"]').first();
      await due.fill('2030-05-05');
      await wipe(due);
      await tab.locator('[data-k="add-next"]').click();
      await expect(tab.locator('[data-k="edit-car"]')).toBeVisible();
      const after = await state();
      const car = Object.values<any>(after.cars).find((c) => c.name === 'Wiped');
      const jobs = Object.values<any>(after.items).filter((i) => i.car_id === car.id);
      expect.soft(jobs.filter((i) => i.kind === 'date')).toEqual([]);
    } finally {
      const first_registered = before.cars.civic.first_registered;
      await carKeeper('update_car', { car_id: 'civic', first_registered });
      const { cars, services } = await state();
      for (const id of Object.keys(services)) {
        if (!(id in before.services)) await carKeeper('delete_service', { service_id: id });
      }
      for (const [id, car] of Object.entries<any>(cars)) {
        if (car.name === 'Wiped') await carKeeper('delete_car', { car_id: id });
      }
    }
  });

  for (const how of ['mouse', 'keyboard']) {
    test(`a refresh during a press does not take the click away: ${how}`, async ({ page }) => {
      const before = await odometer('civic');
      const tab = await openTab(page, '/car/civic');
      const button = tab.locator('[data-k="edit-car"]');
      if (how === 'mouse') {
        await button.hover();
        await page.mouse.down();
      } else {
        await button.focus();
        await page.keyboard.down(' ');
      }
      await carKeeper('set_odometer', { car_id: 'civic', value: before + 3 });
      await page.waitForTimeout(1500);
      if (how === 'mouse') await page.mouse.up();
      else await page.keyboard.up(' ');
      await expect(tab.locator('[data-k="car-name"]')).toBeVisible();
      await expect(tab.locator('[data-section="odometer"] .ck-big')).toContainText(
        (before + 3).toLocaleString('en-US'),
      );
    });
  }

  test('shows a reading that came while the connection was away', async ({ page }) => {
    const before = await odometer('civic');
    const tab = await openTab(page, '/car/civic');
    const big = tab.locator('[data-section="odometer"] .ck-big');
    await expect(big).toContainText(before.toLocaleString('en-US'));
    // Close the websocket of Home Assistant, and hold the reconnect until the change is in.
    await page.evaluate(() => {
      const ha = document.querySelector('home-assistant') as any;
      const connection = ha.hass.connection;
      connection.suspendReconnectUntil(
        new Promise<void>((resume) => {
          (window as any).ckResume = resume;
        }),
      );
      connection.suspend();
    });
    await carKeeper('set_odometer', { car_id: 'civic', value: before + 3 });
    await page.evaluate(() => (window as any).ckResume());
    await expect(big).toContainText((before + 3).toLocaleString('en-US'));
  });

  test('sets the warning window and the due date of a date job @responsive', async ({ page }) => {
    const id = 'civic-registration';
    const old = (await adminState()).items[id];
    const tab = await openTab(page, '/car/civic');
    await tab.locator(`[data-k="edit-${id}"]`).click();
    const form = tab.locator(`[data-form="item-${id}"]`);
    await expect(form.locator('[data-k$="-lead-days"]')).toHaveCount(0);
    await form.locator('[data-act="advanced"]').click();
    await form.locator('[data-k$="-lead-days"]').fill('45');
    await form.locator('[data-k$="-due"]').fill('2031-02-03');
    await form.locator('[data-act="item-save"]').click();
    await expect(form.locator('[data-act="item-save"]')).toHaveCount(0);
    const item = (await adminState()).items[id];
    expect([item.due_date, item.lead_days]).toEqual(['2031-02-03', 45]);
    await carKeeper('update_item', { item_id: id, due_date: old.due_date, lead_days: old.lead_days });
  });

  test('the Log service dialog keeps the focus, and Escape closes it @responsive', async ({ page }) => {
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="done-civic-tire_rotation"]').click();
    const dialog = tab.locator('[data-log]');
    await expect(dialog.locator(':focus')).toHaveCount(1);
    await dialog.locator('[data-k="log-save"]').focus();
    await page.keyboard.press('Tab');
    await expect(dialog.locator(':focus')).toHaveCount(1);
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(page).toHaveURL(/\/car\/civic$/);
  });

  test('logs a service with 2 jobs, and the delete asks first', async ({ page }) => {
    const tab = await openTab(page, '/car/civic');
    await tab.locator('[data-k="done-civic-tire_rotation"]').click();
    await expect(page).toHaveURL(/\/car\/civic\/log$/);
    await tab.locator('[data-k="log-item-civic-engine_oil"]').check();
    await tab.locator('[data-k="log-cost"]').fill('61');
    await tab.locator('[data-k="log-shop"]').fill('E2E Shop');
    await tab.locator('[data-k="log-save"]').click();
    await expect(tab.locator('[data-log]')).toHaveCount(0);
    await expect(tab.locator('[data-section="history"]')).toContainText('E2E Shop');
    const state = await adminState();
    const logged = Object.values<Record<string, any>>(state.services).find((s) => s.shop === 'E2E Shop')!;
    expect(logged.items.sort()).toEqual(['civic-engine_oil', 'civic-tire_rotation']);
    await tab.locator(`[data-k="delete-service-${logged.id}"]`).click();
    await expect(tab.locator('[data-confirm]')).toBeVisible();
    await tab.locator('[data-confirm-act="ok"]').click();
    await expect(tab.locator('[data-section="history"]')).not.toContainText('E2E Shop');
  });

  test('adds a car in 3 steps and deletes it after a question', async ({ page }) => {
    const tab = await openTab(page, '/add');
    await tab.locator('[data-k="add-name"]').fill('E2E Fit');
    await tab.locator('[data-k="add-next"]').click();
    await tab.locator('[data-k="add-odometer"]').fill('1000');
    await tab.locator('[data-k="add-next"]').click();
    await expect(tab.locator('[data-k="add-job-engine_oil"]')).toBeChecked();
    // Only the registration gets a date, so the insurance and the inspection are left out.
    const due = `${new Date().getFullYear() + 1}-06-01`;
    await tab.locator('[data-k="add-date-registration"]').fill(due);
    await tab.locator('[data-k="add-next"]').click();
    await expect(tab.locator('h1')).toHaveText('E2E Fit');
    const added = await adminState();
    const fit = Object.values<Record<string, any>>(added.cars).find((c) => c.name === 'E2E Fit')!;
    const dates = Object.values<Record<string, any>>(added.items).filter(
      (i) => i.car_id === fit.id && i.kind === 'date',
    );
    expect(dates.map((i) => [i.template_id, i.due_date])).toEqual([['registration', due]]);
    expect(fit.summary.status).toBe('ok');
    await expect(tab.locator('[data-item]')).not.toHaveCount(0);
    const jobs = await tab.locator('[data-item]').count();
    await tab.locator('[data-k="delete-car"]').click();
    // The question names the action, counts the records that go with the car, and
    // gives the keyboard to Cancel.
    await expect(tab.locator('[data-confirm-act="ok"]')).toHaveText('Delete car');
    await expect(tab.locator('#ck-confirm-detail')).toHaveText(
      `This also deletes ${jobs} jobs and 0 service records.`,
    );
    await expect(tab.locator('[data-confirm-act="cancel"]')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(tab.locator('[data-confirm-act="ok"]')).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(tab.locator('[data-confirm-act="cancel"]')).toBeFocused();
    await tab.locator('[data-confirm-act="ok"]').click();
    await expect(tab.locator('[data-view="garage"]')).toBeVisible();
    await expect(tab.locator('.ck-car')).toHaveCount(2);
  });

  test('shows the settings with the starter jobs @responsive', async ({ page }) => {
    const tab = await openTab(page, '/settings');
    await expect(tab.locator('[data-job="timing_belt"]')).toBeVisible();
    // No column and no value is cut, also on a phone.
    const cut = await tab.locator('.ck-table-wrap').evaluate((wrap) =>
      [wrap, ...wrap.querySelectorAll('input')].filter((el) => el.scrollWidth > el.clientWidth + 2).length,
    );
    expect(cut).toBe(0);
  });

  test('lists the car presets and their status in Home Keeper', async ({ page }) => {
    const tab = await openTab(page, '/settings');
    const section = tab.locator('[data-section="presets"]');
    await expect(section.locator('[data-preset="volvo"]')).toContainText('Volvo Cars');
    const status = section.locator('[data-k="presets-status"]');
    // The lanes with the Home Keeper presets pin (CK_EXPECT_PRESETS=1) must register.
    const word = process.env.CK_EXPECT_PRESETS === '1' ? 'registered' : /registered|no_service/;
    await expect(status).toHaveAttribute('data-status', word);
    const state = await userState();
    if (state.presets.status === 'registered') {
      await expect(status).toHaveText(`${state.presets.preset_ids.length} presets are in Home Keeper.`);
      const picker = await import('../ha-ws').then(({ withWs }) =>
        withWs('admin', (ws) =>
          ws.call<{ presets: { id: string }[] }>({ type: 'home_keeper/list_declarative_presets' }),
        ),
      );
      const ours = picker.presets.filter((p) => p.id.startsWith('car_keeper/'));
      expect(ours.map((p) => p.id)).toEqual(state.presets.preset_ids);
    }
  });

  test('a user who is not an admin reads the same state', async () => {
    const state = await userState();
    const admin = await adminState();
    expect(state.tab).toBe(true);
    expect(state.settings).toEqual({ unit: 'km', templates: {} });
    expect(state.cars.civic.vin).toBe(admin.cars.civic.vin);
    expect(Object.keys(state.cars.civic).sort()).toEqual(Object.keys(admin.cars.civic).sort());
  });

  test('a user who is not an admin cannot delete a car', async () => {
    await expect(
      import('../ha-ws').then(({ withWs }) =>
        withWs('user', (ws) => ws.call({ type: 'car_keeper/delete_car', car_id: 'civic' })),
      ),
    ).rejects.toThrow();
    expect(Object.keys((await carKeeper<Record<string, any>>('get_state')).cars)).toContain('civic');
  });

  test('the tab element is the only Car Keeper element in the panel', async ({ page }) => {
    await openTab(page);
    await expect(carsTab(page)).toHaveCount(1);
  });
});
