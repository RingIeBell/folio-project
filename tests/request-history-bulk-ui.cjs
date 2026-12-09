const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage();
    const html = fs.readFileSync(path.join(__dirname, '../design/Folio 인터랙티브 디자인.html'), 'utf8')
      .replace('data-folio="design"', 'data-folio="personal"');
    const requests = [
      {request_id: 'done', status: 'completed', title: '완료 기록'},
      {request_id: 'failed', status: 'failed', title: '실패 기록'},
      {request_id: 'active', status: 'dispatched', title: '진행 기록'}
    ].map(record => ({...record, sources: ['a', 'b'], instructions: []}));
    const reports = [{id: 'done', title: '보존될 정리 문서', ids: ['a', 'b']}];
    const calls = [];
    let fail = true;
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/') return route.fulfill({contentType: 'text/html', body: html});
      if (url.pathname === '/api/documents') return route.fulfill({json: []});
      if (url.pathname === '/api/reports') return route.fulfill({json: reports});
      if (url.pathname === '/api/account') return route.fulfill({json: {linked: false}});
      if (url.pathname === '/api/report-requests') return route.fulfill({json: requests});
      const match = url.pathname.match(/^\/api\/report-requests\/([^/]+)\/history$/);
      if (!match || route.request().method() !== 'DELETE') return route.abort();
      const id = match[1];
      calls.push(id);
      if (id === 'failed' && fail) return route.fulfill({status: 409, json: {detail: '다시 시도해 주세요.'}});
      const index = requests.findIndex(record => record.request_id === id);
      assert.notEqual(index, -1);
      requests.splice(index, 1);
      return route.fulfill({json: {removed: true}});
    });
    await page.goto('http://127.0.0.1:18768/');
    await page.locator('.topnav [data-id=library]').click();
    const panel = page.locator('#request-panel');
    await panel.getByText('진행 기록', {exact: true}).waitFor();
    const all = panel.getByRole('button', {name: '전체 선택', exact: true});
    const remove = panel.getByRole('button', {name: '선택 삭제', exact: true});
    const boxes = panel.getByRole('checkbox');
    assert.equal(await boxes.count(), 2, 'only removable requests have checkboxes');
    assert.equal(await remove.isDisabled(), true);
    await panel.getByRole('checkbox', {name: '완료 기록 선택'}).click();
    assert.equal(await remove.isEnabled(), true);
    await all.click();
    assert.equal(await all.getAttribute('aria-pressed'), 'true');
    assert.equal(await panel.locator('input:checked').count(), 2);
    await all.click();
    assert.equal(await panel.locator('input:checked').count(), 0);
    await all.click();
    await remove.click();
    await page.locator('#modal').getByRole('button', {name: '취소', exact: true}).click();
    assert.deepEqual(calls, []);
    await remove.click();
    await page.locator('#modal').getByRole('button', {name: '선택 기록 삭제', exact: true}).click();
    await page.locator('#modal').getByText(/다시 시도해 주세요/).waitFor();
    assert.deepEqual([...calls].sort(), ['done', 'failed']);
    assert.equal(await panel.getByText('완료 기록', {exact: true}).count(), 0);
    assert.equal(await panel.getByRole('checkbox', {name: '실패 기록 선택'}).isChecked(), true);
    await page.locator('#modal').getByRole('button', {name: '확인', exact: true}).click();
    fail = false;
    await remove.click();
    await page.locator('#modal').getByRole('button', {name: '선택 기록 삭제', exact: true}).click();
    await panel.getByText('실패 기록', {exact: true}).waitFor({state: 'detached'});
    assert.equal(calls.filter(id => id === 'failed').length, 2);
    assert.equal(await panel.getByText('진행 기록', {exact: true}).count(), 1);
    await page.getByText('보존될 정리 문서', {exact: true}).first().waitFor();
    console.log('PASS: select, toggle all, cancel, partial failure and retry, preserve report');
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
