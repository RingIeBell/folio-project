const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage({baseURL: 'http://127.0.0.1:18768'});
    const title = '줄바꿈 검증 '+randomUUID()+'.txt';
    const response = await page.request.post('/api/documents', {headers: {'X-Folio':'1'}, multipart: {
      file: {name: title, mimeType: 'text/plain', buffer: Buffer.from('첫째 줄\r\n\r\n\t셋째 줄\r\n')}
    }});
    assert.equal(response.status(), 202);
    const {id} = await response.json();
    await page.goto('/');
    await page.locator('.topnav [data-id=library]').click();
    const card = page.locator('#cards .card').filter({has: page.locator('[data-action=source][data-id="'+id+'"]')});
    await card.getByText('검색 준비', {exact: true}).waitFor({timeout: 20000});
    await card.locator('.card-title').click();
    const paragraphs = page.locator('#live-body p');
    await paragraphs.nth(1).waitFor();
    assert.deepEqual(await paragraphs.allInnerTexts(), ['첫째 줄', '\n\t셋째 줄']);
    assert.equal(await page.locator('#source-summary').inputValue(), '첫째 줄\n\n\t셋째 줄');
    console.log('PASS: upload, background extraction, stored summary and body retain blank lines and indentation');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
