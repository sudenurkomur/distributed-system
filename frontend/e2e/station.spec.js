import { expect, test } from '@playwright/test';

test('renders the Blender station and updates visit counts without login', async ({ page }) => {
  const assetResponse = page.waitForResponse(response => /\/station-[^/]+\.glb$/.test(new URL(response.url()).pathname));
  await page.goto('http://127.0.0.1:8080/?view=simulation');
  await expect(page.getByRole('heading', { name: 'Canlı istasyon simülasyonu' })).toBeVisible();
  await expect(page.locator('.station-scene canvas')).toBeVisible();
  expect((await assetResponse).ok()).toBe(true);

  await page.getByLabel('Hız', { exact: true }).selectOption('4');
  const values = page.locator('.simulation-stats dd');
  await expect(values.nth(0)).toHaveText('3', { timeout: 7000 });
  await expect(values.nth(1)).toHaveText('1', { timeout: 12000 });
  await page.getByRole('button', { name: 'Duraklat' }).click();
  await page.getByRole('button', { name: 'Sıfırla' }).click();
  await expect(values.nth(0)).toHaveText('0');
  await expect(values.nth(1)).toHaveText('0');
});
