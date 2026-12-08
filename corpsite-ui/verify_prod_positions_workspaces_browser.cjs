const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { chromium } = require('playwright');

let token;
try { token = execFileSync('/opt/projects/corpsite/releases/positions-workspaces-1774d781-20261206/.venv/bin/python', ['/tmp/prod_browser_identity.py'], { encoding: 'utf8' }).trim(); }
catch { throw new Error('PROD authorization helper failed'); }

function isWorkspaceResponse(response, positionId) {
  const url = new URL(response.url());
  return url.pathname === '/api/api/operational-orders/draft-workspaces' &&
    url.searchParams.get('org_group_id') === '2' &&
    url.searchParams.get('submitting_org_unit_id') === '70' &&
    url.searchParams.get('position_id') === String(positionId);
}

(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ignoreHTTPSErrors: true });
    await context.addInitScript(value => localStorage.setItem('access_token', value), token);
    const page = await context.newPage();
    page.setDefaultTimeout(25000);
    const writes = [];
    page.on('request', request => {
      if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method()) && request.url().includes('/api/')) writes.push({ method: request.method(), path: new URL(request.url()).pathname });
    });

    await page.goto('https://mmc.004.kz/directory/positions?org_unit_id=70&org_unit_name=%D0%A6%D0%A1%D0%9E&position_scope=allowed', { waitUntil: 'domcontentloaded' });
    const menu = page.getByTestId('position-add-menu');
    await menu.waitFor();
    assert.match(await menu.locator('summary').innerText(), /Добавить должность/);
    assert.equal(await page.getByTestId('allow-existing-position-button').count(), 0);
    await menu.locator('summary').click();
    await menu.getByTestId('choose-existing-position').waitFor();
    await menu.getByTestId('create-new-position').waitFor();
    await menu.locator('summary').click();
    const details = page.locator('details[data-testid^="position-delete-details-"]').first();
    await details.waitFor();
    await details.locator('summary').click();
    await details.getByRole('button', { name: 'Исключить из списка должностей отделения' }).waitFor();

    const listResponse = page.waitForResponse(response => isWorkspaceResponse(response, 5));
    await page.goto('https://mmc.004.kz/directory/operational-orders?tab=workspaces&org_group_id=2&org_unit_id=70&position_id=5', { waitUntil: 'domcontentloaded' });
    const initial = await (await listResponse).json();
    assert.equal(initial.total, 0);
    const bar = page.getByTestId('task-org-filters');
    const group = bar.getByTestId('org-scope-filter-select');
    const unit = bar.getByTestId('task-org-filter-unit');
    const position = bar.getByTestId('task-org-filter-position');
    await page.waitForFunction(() => {
      const bar = document.querySelector('[data-testid="task-org-filters"]');
      return bar?.querySelector('[data-testid="org-scope-filter-select"]')?.value === '2' &&
        bar?.querySelector('[data-testid="task-org-filter-unit"]')?.value === '70' &&
        bar?.querySelector('[data-testid="task-org-filter-position"]')?.value === '5';
    });
    const boxes = await Promise.all([group.boundingBox(), unit.boundingBox(), position.boundingBox()]);
    assert.ok(boxes.every(Boolean));
    assert.ok(boxes[0].x < boxes[1].x && boxes[1].x < boxes[2].x);
    assert.ok(Math.max(...boxes.map(box => box.y)) - Math.min(...boxes.map(box => box.y)) < 6);
    assert.ok(boxes[2].width >= 225 && boxes[2].width <= 255);
    await position.locator('option[value="6"]').waitFor({ state: 'attached' });
    const changedResponse = page.waitForResponse(response => isWorkspaceResponse(response, 6));
    await position.selectOption('6');
    const changed = await (await changedResponse).json();
    assert.equal(changed.total, 0);
    assert.equal(new URL(page.url()).searchParams.get('position_id'), '6');
    assert.deepEqual(writes, []);
    console.log(JSON.stringify({ status: 'PASS', menu_choices: 2, exclusion_in_details: true, group_id: 2, unit_id: 70, position_request_changed: '5→6', wide_row: true, workspace_total: 0, writes: 0 }));
  } finally { await browser.close(); }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
