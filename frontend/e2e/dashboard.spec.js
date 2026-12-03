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
  await page.getByRole('button', { name: 'EV-01' }).click();
  await expect(page.getByRole('heading', { name: 'EV-01 geçmişi' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Grafana' })).toHaveAttribute('href', '/grafana');
  await expect(page.getByRole('button', { name: 'Deneyler' })).toHaveCount(0);
});

test('rejects an invalid token', async ({ page }) => {
  await page.goto(url);
  await page.getByLabel('Panel erişim anahtarı').fill('incorrect');
  await page.getByRole('button', { name: 'Bağlan' }).click();
  await expect(page.getByRole('status')).toHaveText('Erişim anahtarı geçersiz');
});

test('an operator can sign in and record an experiment', async ({ page }) => {
  const password = process.env.DASHBOARD_OPERATOR_PASSWORD;
  test.skip(!password, 'Configure the operator account and DASHBOARD_OPERATOR_PASSWORD');
  await page.goto(url);
  await page.getByLabel('Kullanıcı adı').fill('operator');
  await page.getByLabel('Parola', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Giriş yap' }).click();
  await page.getByRole('button', { name: 'Deneyler' }).click();
  await page.getByRole('button', { name: 'Ölçümü başlat' }).click();
  await expect(page.getByText(/Veritabanı RTT:/)).toBeVisible({ timeout: 20000 });
});
