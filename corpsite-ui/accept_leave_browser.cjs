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
  await page.locator('[data-testid="my-applications-list"] table').waitFor({ timeout: 15000 }).catch(() => {});
  return page;
}
async function readOwn(page) {
  return page.evaluate(async () => {
    const response = await fetch('/api/api/ppr/me/applications', {
      headers: { Authorization: `Bearer ${localStorage.getItem('access_token')}` },
    });
    if (!response.ok) throw new Error(`own list ${response.status}`);
    return response.json();
  });
}
async function createAndSubmit(employee, type, start, end) {
  const before = await readOwn(employee);
  console.log(JSON.stringify({ step: 'before_create', url: employee.url(), create_count: await employee.locator('[data-testid="create-my-application"]').count(), body: (await employee.locator('body').innerText()).slice(0, 220) }));
  await employee.locator('[data-testid="create-my-application"]').click();
  const dialog = employee.locator('[data-testid="my-application-dialog"]');
  await dialog.waitFor({ state: 'visible' });
  await dialog.locator('[data-testid="my-application-type"]').selectOption(type);
  await dialog.locator('input[type="date"]').nth(0).fill(start);
  await dialog.locator('input[type="date"]').nth(1).fill(end);
  assert.equal(await dialog.getByRole('button', { name: 'Сохранить черновик' }).isEnabled(), true);
  await dialog.getByRole('button', { name: 'Сохранить черновик' }).click();
  await dialog.waitFor({ state: 'hidden', timeout: 15000 });
  const afterSave = await readOwn(employee);
  const added = afterSave.filter(item => !before.some(previous => previous.application_id === item.application_id));
  assert.equal(added.length, 1, `created ${type}`);
  const id = added[0].application_id;
  assert.equal(added[0].status, 'DRAFT');
  await employee.locator(`[data-testid="my-application-${id}"]`).getByRole('button', { name: 'Открыть' }).click();
  await dialog.waitFor({ state: 'visible' });
  await dialog.locator('[data-testid="my-application-route"]').waitFor({ timeout: 15000 });
  const route = await dialog.locator('[data-testid="my-application-route"]').innerText();
  assert.match(route, /Визирующий:/);
  assert.equal(await dialog.getByRole('button', { name: 'Отправить на визирование' }).isEnabled(), true);
  await dialog.getByRole('button', { name: 'Отправить на визирование' }).click();
  await dialog.waitFor({ state: 'hidden', timeout: 15000 });
  const sent = (await readOwn(employee)).find(item => item.application_id === id);
  assert.equal(sent.status, 'ON_VISA');
  console.log(JSON.stringify({ step: 'employee_submitted', id, type, version: sent.version_number, route }));
  return id;
}
async function inboxRows(page) {
  await page.locator('[data-testid="visa-inbox"] p[role="status"]').waitFor({ state: 'hidden', timeout: 15000 }).catch(() => {});
  const alert = await page.locator('[data-testid="visa-inbox"] [role="alert"]').allTextContents();
  assert.deepEqual(alert, []);
  return page.locator('[data-testid="visa-inbox"] tbody tr');
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const employee = await open(browser, 1072, 'oo.accept.employee.20261128');
    assert.equal((await readOwn(employee)).length, 0, 'acceptance employee baseline');
    const ids = [
      await createAndSubmit(employee, 'LEAVE.ANNUAL.GRANT', '2027-07-01', '2027-07-05'),
      await createAndSubmit(employee, 'LEAVE.UNPAID.REQUEST', '2027-08-01', '2027-08-03'),
    ];
    await employee.close();
    const hr = await open(browser, 5, 'hire_test_hr');
    assert.equal(await (await inboxRows(hr)).count(), 0, 'HR before visa');
    console.log(JSON.stringify({ step: 'hr_before_visa', visible: 0 }));
    await hr.close();
    const manager = await open(browser, 1071, 'oo.accept.head.20261128');
    assert.equal(await (await inboxRows(manager)).count(), 2, 'manager sees submissions');
    for (const id of ids) {
      const row = (await inboxRows(manager)).filter({ hasText: id === ids[0] ? '2027-07-01' : '2027-08-01' });
      assert.equal(await row.count(), 1);
      await row.getByRole('button', { name: 'Открыть' }).click();
      const dialog = manager.getByRole('dialog', { name: 'Заявление на визировании' });
      await dialog.waitFor({ state: 'visible' });
      assert.equal(await dialog.getByRole('button', { name: 'Поставить визу' }).isEnabled(), true);
      await dialog.getByRole('button', { name: 'Поставить визу' }).click();
      await dialog.getByText(/Виза поставлена/).waitFor({ timeout: 15000 });
      await dialog.getByRole('button', { name: 'Закрыть' }).click();
      console.log(JSON.stringify({ step: 'manager_approved', id }));
    }
    await manager.close();
    const hrAfter = await open(browser, 5, 'hire_test_hr');
    assert.equal(await (await inboxRows(hrAfter)).count(), 2, 'HR after visa');
    for (const start of ['2027-07-01', '2027-08-01']) {
      const row = (await inboxRows(hrAfter)).filter({ hasText: start });
      assert.equal(await row.count(), 1);
      assert.match(await row.innerText(), /Передано в отдел кадров/);
      await row.getByRole('button', { name: 'Открыть' }).click();
      const dialog = hrAfter.getByRole('dialog', { name: 'Заявление на визировании' });
      await dialog.waitFor({ state: 'visible' });
      await dialog.getByText(/Виза поставлена/).waitFor();
      assert.equal(await dialog.getByRole('button', { name: 'Поставить визу' }).count(), 0);
      await dialog.getByRole('button', { name: 'Закрыть' }).click();
    }
    console.log(JSON.stringify({ step: 'hr_opened', ids, visible: 2 }));
    await hrAfter.close();
  } finally { await browser.close(); }
})().catch(error => { console.error(error.stack || error.message); process.exitCode = 1; });
