const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 1280, height: 900}});
    const html = fs.readFileSync(path.join(__dirname, '../design/Folio 인터랙티브 디자인.html'), 'utf8')
      .replace('data-folio="design"', 'data-folio="personal"');
    const body = '첫째 줄\n둘째 줄\n\n셋째 줄';
    const doc = {id: 'a', name: '줄바꿈.txt', version: 'v1', rev: 0, status: 'ready', tags: []};
    await page.route('**/*', route => {
      const {pathname} = new URL(route.request().url());
      if (pathname === '/') return route.fulfill({contentType: 'text/html', body: html});
      if (pathname === '/api/documents') return route.fulfill({json: [doc]});
      if (pathname === '/api/documents/a/passages') return route.fulfill({json: [{seq: 0, locator: '1행', text: body}]});
      if (pathname === '/api/account') return route.fulfill({json: {linked: false}});
      if (['/api/report-requests', '/api/reports'].includes(pathname)) return route.fulfill({json: []});
      return route.abort();
    });
    await page.goto('http://127.0.0.1:18768/');
    await page.locator('.topnav [data-id=library]').click();
    await page.locator('#cards .card-title').click();
    const passage = page.locator('#live-body p');
    await passage.waitFor({timeout: 5000});
    assert.equal(await passage.innerText(), body);
    console.log('PASS: extracted text displays its line and paragraph breaks');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
