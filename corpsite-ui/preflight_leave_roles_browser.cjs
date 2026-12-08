const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');
const backend = '/opt/projects/corpsite-hire-prep/releases/20261201-leave-visa-backend-v2';

function token(id) {
  return execFileSync(`${backend}/.venv/bin/python`, ['/tmp/issue_leave_test_token.py', String(id)],
    { cwd: backend, env: process.env, encoding: 'utf8' }).trim();
}

async function open(browser, id, login) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(({ token, login }) => {
    localStorage.setItem('access_token', token);
    localStorage.setItem('login', login);
  }, { token: token(id), login });
  await page.goto('https://test.mmc.004.kz/profile/orders?lang=ru',
    { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.locator('[data-testid="visa-inbox"]').waitFor({ timeout: 15000 });
  return page;
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const employee = await open(browser, 1072, 'oo.accept.employee.20261128');
    await employee.getByRole('button', { name: 'Создать заявление' }).click();
    const dialog = employee.locator('[data-testid="my-application-dialog"]');
    await dialog.waitFor({ state: 'visible' });
    const select = dialog.locator('[data-testid="my-application-type"]');
    await select.locator('option').nth(1).waitFor({ state: 'attached', timeout: 15000 });
    const options = await select.locator('option').allTextContents();
    assert.equal(options.length, 2);
    await dialog.locator('input[type="date"]').nth(0).fill('2027-07-01');
    await dialog.locator('input[type="date"]').nth(1).fill('2027-07-05');
    await select.selectOption('LEAVE.ANNUAL.GRANT');
    await dialog.locator('[data-testid="my-application-preview"]').waitFor({ timeout: 15000 });
    const annual = (await dialog.locator('[data-testid="my-application-preview"]').innerText()).slice(0, 95);
    await select.selectOption('LEAVE.UNPAID.REQUEST');
    await dialog.locator('[data-testid="my-application-preview"]').waitFor({ timeout: 15000 });
    const unpaid = (await dialog.locator('[data-testid="my-application-preview"]').innerText()).slice(0, 95);
    console.log(JSON.stringify({ role: 'employee', options, annual_preview: annual, unpaid_preview: unpaid,
      save_disabled: await dialog.getByRole('button', { name: 'Сохранить черновик' }).isDisabled(),
      alerts: await dialog.getByRole('alert').allTextContents() }));
    await employee.close();
    for (const [id, login, role] of [[1071, 'oo.accept.head.20261128', 'manager'], [5, 'hire_test_hr', 'hr']]) {
      const page = await open(browser, id, login);
      await page.waitForTimeout(2000);
      console.log(JSON.stringify({ role, url: page.url(), inbox: (await page.locator('[data-testid="visa-inbox"]').innerText()).slice(0, 200) }));
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
