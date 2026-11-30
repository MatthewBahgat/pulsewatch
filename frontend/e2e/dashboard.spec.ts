import { expect, test } from '@playwright/test'

test('open without sign-in and use the dashboard at 100% zoom', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Good morning' })).toBeVisible()
  await expect(page.getByText('No sign-in required')).toBeVisible()
  expect((await page.context().cookies()).some((cookie) => cookie.name === 'pulsewatch_refresh')).toBe(true)

  await page.getByRole('button', { name: 'Add website' }).first().click()
  const websiteDialog = page.getByRole('dialog', { name: 'Add a website' })
  const dialogBounds = await websiteDialog.boundingBox()
  expect(dialogBounds).not.toBeNull()
  expect(dialogBounds!.y).toBeGreaterThanOrEqual(0)
  expect(dialogBounds!.y + dialogBounds!.height).toBeLessThanOrEqual(720)
  await page.getByLabel('Website URL').fill('https://example.com')
  await page.getByLabel('Display name').fill('Example E2E Monitor')
  await page.getByLabel('Check interval').selectOption('600')
  await page.getByRole('button', { name: 'Add website', exact: true }).last().click()
  await expect(page.getByText('Example E2E Monitor', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Websites' }).click()
  await page.getByRole('button', { name: 'Example E2E Monitor history' }).click()
  await expect(page.getByRole('heading', { name: 'Example E2E Monitor' })).toBeVisible()
  await expect(page.getByText('No uptime history yet')).toBeVisible()
  await page.getByRole('button', { name: 'Close website history' }).click()

  await page.getByRole('button', { name: 'Pause Example E2E Monitor' }).click()
  await expect(page.getByText('Example E2E Monitor monitoring paused.')).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Good morning' })).toBeVisible()
  await page.getByRole('button', { name: 'Websites' }).click()
  await expect(page.getByRole('button', { name: 'Resume Example E2E Monitor' })).toBeVisible()

  await page.getByRole('button', { name: 'Resume Example E2E Monitor' }).click()
  await expect(page.getByText('Example E2E Monitor monitoring resumed.')).toBeVisible()

  let submitted = false
  const testId = '78ca3564-a811-44f8-a370-5ed4df24be9e'
  await page.route('**/api/v1/tests', async (route) => {
    if (route.request().method() === 'POST') {
      submitted = true
      await route.fulfill({ status: 202, json: { id: testId, status: 'pending' } })
      return
    }
    await route.fulfill({ json: submitted ? [{
      id: testId,
      url: 'https://example.com',
      device_profile: 'mobile',
      categories: ['performance'],
      status: 'completed',
      created_at: new Date().toISOString(),
      completed_at: new Date().toISOString(),
      error_message: null,
      metrics: { performance_score: 97 },
    }] : [] })
  })
  await page.route(`**/api/v1/tests/${testId}/report`, (route) => route.fulfill({ json: { lighthouseVersion: 'e2e', audits: {} } }))
  await page.getByRole('button', { name: 'Quick tests' }).click()
  await page.getByLabel('Page URL').fill('https://example.com')
  await page.getByRole('button', { name: 'Start test' }).click()
  const completedTest = page.locator('.performance-test-item').filter({ hasText: 'https://example.com' })
  await expect(completedTest.getByText('completed', { exact: true })).toBeVisible({ timeout: 10_000 })
  await completedTest.getByRole('button', { name: 'View full Lighthouse report' }).click()
  await expect(page.getByRole('heading', { name: 'Lighthouse report' })).toBeVisible()
  await expect(page.getByText('Full report artifact (lab data)')).toBeVisible()
})
