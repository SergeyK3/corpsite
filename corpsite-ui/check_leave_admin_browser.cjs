const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');

const backend = '/opt/projects/corpsite-hire-prep/releases/20261201-leave-visa-backend-v2';
const token = execFileSync(`${backend}/.venv/bin/python`, ['/tmp/issue_leave_test_token.py', '7'],
  { cwd: backend, env: process.env, encoding: 'utf8' }).trim();

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const responses = [];
    page.on('response', response => {
      if (response.url().includes('/admin/application-templates')) {
        responses.push({ path: new URL(response.url()).pathname, status: response.status() });
      }
    });
    await page.addInitScript(value => {
      localStorage.setItem('access_token', value);
      localStorage.setItem('login', 'hire_test_admin');
    }, token);
    await page.goto('https://test.mmc.004.kz/admin/templates?section=applications',
      { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.getByRole('button', { name: 'Шаблоны заявлений' }).waitFor({ timeout: 20000 });
    await page.locator('[data-testid="application-templates-catalog"]').waitFor();
    const picker = page.locator('[data-testid="application-template-type-picker"] button');
    await picker.nth(1).waitFor({ timeout: 15000 });
    assert.equal(await picker.count(), 2);
    for (const [index, code] of [[0, 'LEAVE.ANNUAL.GRANT'], [1, 'LEAVE.UNPAID.REQUEST']]) {
      await picker.nth(index).click();
      const editor = page.locator('[data-testid="application-template-editor"]');
      await editor.waitFor({ state: 'visible' });
      await page.locator('[data-testid="application-template-status"]').getByText('Опубликовано', { exact: true }).waitFor({ timeout: 15000 });
      assert((await editor.innerText()).includes(code));
      assert(await editor.getByRole('button', { name: 'Сохранить' }).count());
      assert(await editor.getByRole('button', { name: 'Опубликовать' }).count());
      if (index === 0) assert(await editor.getByRole('button', { name: 'Копировать в другой тип' }).isEnabled());
      console.log(JSON.stringify({ type: code, status: 'Опубликовано', editor: true }));
    }
    assert(responses.some(item => item.status === 200));
    console.log(JSON.stringify({ tab: 'Шаблоны заявлений', catalog_types: await picker.count(), requests: responses }));
    await page.close();
  } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
