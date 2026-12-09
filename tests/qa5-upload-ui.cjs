const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const { chromium } = require('playwright-core');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.FOLIO_TEST_BROWSER, headless: true });
  try {
    const page = await browser.newPage({ baseURL: 'http://127.0.0.1:18768' });
    const headers = { 'X-Folio': '1' };
    const nonce = randomUUID();
    async function upload(name, text) {
      const response = await page.request.post('/api/documents', { headers, multipart: {
        file: { name, mimeType: 'application/octet-stream', buffer: Buffer.from(text) }
      } });
      assert.equal(response.status(), 202);
      return (await response.json()).id;
    }
    const csv = await upload('qa5-' + nonce + '.csv', 'name,value\nQA Alpha ' + nonce + ',73\n');
    const pdf = await upload('qa5-' + nonce + '.pdf', '%PDF-1.7\ntruncated ' + nonce);
    await page.goto('/');
    await page.locator('.topnav [data-id=library]').click();
    async function open(id) {
      const card = page.locator('#cards .card').filter({ has: page.locator('[data-action=source][data-id="' + id + '"]') });
      await card.getByText(id === csv ? '검색 준비' : '확인 필요', { exact: true }).waitFor({ timeout: 20000 });
      await card.locator('.card-title').click();
    }
    await open(csv);
    await page.locator('#live-body p').first().waitFor();
    const tableRows = await page.locator('#live-body p').allTextContents();
    const summary = await page.locator('#source-summary').inputValue();
    await page.locator('[data-action=closedrawer]').click();
    await open(pdf);
    const reason = await page.locator('.workspace-original .error').innerText();
    const originalLink = page.getByRole('link', {name: '원본 파일 내려받기'});
    assert.equal(await originalLink.count(), 1);
    assert.deepEqual({tableRows, summary, guidance: /손상.*원본.*다시 올려/.test(reason), internalName: /Error/.test(reason)}, {
      tableRows: ['name · value', 'name QA Alpha ' + nonce + ' · value 73'],
      summary: 'name · value\nname QA Alpha ' + nonce + ' · value 73',
      guidance: true, internalName: false
    });
    console.log('PASS: isolated upload, tabular detail and summary, actionable PDF failure');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
