const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage({baseURL: 'http://127.0.0.1:18768', viewport: {width: 390, height: 844}});
    const firstLine = '수정하지 않는 첫 구간 ' + randomUUID();
    const original = '최초 판독 문장 <em>원문</em>';
    const corrected = '교정 검증 문장 한글입니다.';
    const recorrected = '다시 교정한 문장입니다.';
    const response = await page.request.post('/api/documents', {
      headers: {'X-Folio': '1'},
      multipart: {file: {name: 'qa4-' + randomUUID() + '.txt', mimeType: 'text/plain',
        buffer: Buffer.from(firstLine + '\n' + original)}}
    });
    assert.equal(response.status(), 202);
    const {id} = await response.json();
    await page.goto('/');
    await page.locator('.topnav [data-id=library]').click();
    const card = page.locator('#cards .card').filter({has: page.locator('[data-action=source][data-id="'+id+'"]')});
    await card.getByText('검색 준비', {exact: true}).waitFor({state: 'attached', timeout: 15000});
    await card.locator('.card-title').click();
    const modal = page.locator('#modal .modal');
    const editor = modal.locator('[data-correction-seq="1"]');
    const history = modal.getByText('처음 판독한 내용', {exact: true});
    const originalText = modal.getByText(original, {exact: true});
    async function openEditor() {
      await page.locator('[data-action=edit-all-body]').click();
      await editor.waitFor({timeout: 5000});
    }
    async function save(text) {
      await editor.fill(text);
      await modal.getByRole('button', {name: '전체 저장'}).click();
      await modal.waitFor({state: 'detached'});
      await page.locator('#live-body').getByText(text, {exact: true}).waitFor();
    }

    await openEditor();
    assert.equal(await history.count(), 0);
    await save(corrected);
    await openEditor();
    assert.equal(await editor.inputValue(), corrected);
    assert.equal(await history.count(), 1, '교정한 구간에서 최초 판독 내용을 펼칠 수 있어야 함');
    assert.equal(await originalText.isVisible(), false);
    await history.focus();
    await history.press('Enter');
    assert.equal(await originalText.isVisible(), true);
    assert.equal(await modal.locator('em').count(), 0);
    assert.equal(await editor.inputValue(), corrected);
    await save(recorrected);
    await openEditor();
    assert.equal(await editor.inputValue(), recorrected);
    await history.click();
    assert.equal(await originalText.isVisible(), true);
    assert.equal(await modal.locator('[data-correction-seq="0"]').inputValue(), firstLine);
    console.log('PASS: original extraction is collapsed by default, safely revealed, and preserved after re-correction');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
