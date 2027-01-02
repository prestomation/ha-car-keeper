/**
 * The screenshots of the Cars tab and the cards, for docs/images/ and the PR.
 *
 *   KEEP_UP=1 NO_TESTS=1 bash ci/e2e-up.sh
 *   cd tests/e2e && SHOT_DIR=../../docs/images npx playwright test --config=screenshots.config.ts
 *
 * Desktop shots are 1280 px wide and phone shots 390 px wide (`viewports.ts`). The
 * phone shots come last, in 1 `setViewportSize(PHONE)` block, and have `-mobile` in
 * the name. A spec under tests/ asserts on each surface here.
 */
import { test, type Page } from '@playwright/test';
import { resolve } from 'node:path';
import { carsTab, civicParts, noServiceWorker, openCarCard, openTab } from './tests/helpers';
import { PHONE } from './viewports';

const SHOT_DIR = resolve(__dirname, process.env.SHOT_DIR || '../../docs/images');
const DESKTOP_SHOT = { width: 1280, height: 900 };

async function shot(page: Page, name: string): Promise<void> {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(600);
  await page.screenshot({ path: resolve(SHOT_DIR, `${name}.png`) });
}

/** Open the advanced fields of a form, and put the form in the middle or at the end of the page. */
async function openAdvanced(page: Page, form: string, block: 'center' | 'end' = 'center'): Promise<void> {
  const box = carsTab(page).locator(`[data-form="${form}"]`);
  await box.locator('[data-act="advanced"]').click();
  await box.evaluate((el, where) => el.scrollIntoView({ block: where }), block);
  // The bottom bar of a phone covers the last rows of the page.
  if (block === 'end') await page.mouse.wheel(0, 120);
}

/** Each surface, in the same order for the desktop and the phone. */
async function surfaces(page: Page, suffix: string): Promise<void> {
  await openTab(page);
  await shot(page, `garage-${suffix}`);
  await openTab(page, '/car/civic');
  await shot(page, `car-detail-${suffix}`);
  await carsTab(page).locator('[data-k="correct-odometer"]').click();
  await shot(page, `correct-odometer-${suffix}`);
  await carsTab(page).locator('[data-k="correct-cancel"]').click();
  await carsTab(page).locator('[data-k="edit-car"]').click();
  await openAdvanced(page, 'car', 'end');
  await shot(page, `edit-car-${suffix}`);
  await carsTab(page).locator('[data-k="car-cancel"]').click();
  await carsTab(page).locator('[data-k="edit-civic-registration"]').click();
  await openAdvanced(page, 'item-civic-registration');
  await shot(page, `edit-job-${suffix}`);
  // The parts of a job.
  await openTab(page, '/car/civic');
  await carsTab(page).locator('[data-k="edit-civic-engine_oil"]').click();
  const parts = carsTab(page).locator('[data-section="parts"]');
  await parts.getByLabel('Engine oil 0W-20').check();
  await parts.evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await shot(page, `job-parts-${suffix}`);
  // The form of a past service.
  await openTab(page, '/car/civic');
  await carsTab(page).locator('[data-act="open"][data-id^="service-"]').first().click();
  await carsTab(page).locator('[data-section="history"]').evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await shot(page, `edit-service-${suffix}`);
  await openTab(page, '/car/civic');
  await carsTab(page).locator('[data-k="delete-car"]').click();
  await shot(page, `confirm-delete-${suffix}`);
  await page.keyboard.press('Escape');
  await openTab(page, '/car/civic/log');
  const tab = carsTab(page);
  await tab.locator('[data-k="log-item-civic-engine_oil"]').check();
  await shot(page, `log-service-${suffix}`);
  await openTab(page, '/add');
  await tab.locator('[data-k="add-name"]').fill('Fit');
  await tab.locator('[data-k="add-next"]').click();
  await tab.locator('[data-k="add-next"]').click();
  await shot(page, `add-car-${suffix}`);
  await carsTab(page).locator('[data-section="due-dates"]').evaluate((el) => el.scrollIntoView({ block: 'center' }));
  await shot(page, `add-car-dates-${suffix}`);
  await openTab(page, '/settings');
  await shot(page, `settings-${suffix}`);
  // The Home Keeper presets section, at the top of the view.
  await carsTab(page).locator('[data-section="presets"]').evaluate((el) => el.scrollIntoView({ block: 'start' }));
  await shot(page, `presets-${suffix}`);
  await openCarCard(page);
  await shot(page, `cards-${suffix}`);
}

test('capture the screenshots', async ({ browser }) => {
  const context = await browser.newContext({ storageState: './.auth/state.json', deviceScaleFactor: 1 });
  await noServiceWorker(context);
  const page = await context.newPage();
  await page.setViewportSize(DESKTOP_SHOT);
  await civicParts();
  // A fresh Home Assistant shows "Home Assistant is starting" over the page.
  await page.goto('/');
  await page.waitForFunction(
    () => (document.querySelector('home-assistant') as any)?.hass?.config?.state === 'RUNNING',
    null,
    { timeout: 180_000 },
  );
  await surfaces(page, 'desktop');

  await page.setViewportSize(PHONE);
  await surfaces(page, 'mobile');
  await context.close();
});
