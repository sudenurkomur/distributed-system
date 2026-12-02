import { expect, test } from '@playwright/test';

const url = 'http://127.0.0.1:8080';

test('opens the dashboard and receives all EVs through WebSocket', async ({ page }) => {
  const token = process.env.DASHBOARD_TOKEN;
  expect(token, 'Set DASHBOARD_TOKEN to the token used by the active container').toBeTruthy();
  await page.goto(url);
  await page.getByLabel('Panel erişim anahtarı').fill(token);
  await page.getByRole('button', { name: 'Bağlan' }).click();
  await expect(page.getByRole('status')).toHaveText('Canlı', { timeout: 20000 });
  for (const id of ['EV-01', 'EV-02', 'EV-03']) {
    await expect(page.getByRole('rowheader', { name: id })).toBeVisible();
  }
});

test('rejects an invalid token', async ({ page }) => {
  await page.goto(url);
  await page.getByLabel('Panel erişim anahtarı').fill('incorrect');
  await page.getByRole('button', { name: 'Bağlan' }).click();
  await expect(page.getByRole('status')).toHaveText('Erişim anahtarı geçersiz');
});
