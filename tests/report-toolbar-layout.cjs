const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.FOLIO_TEST_BROWSER, headless: true });
  try {
    const html = fs.readFileSync(path.join(__dirname, '../design/Folio 인터랙티브 디자인.html'), 'utf8')
      .replace('data-folio="design"', 'data-folio="personal"');
    const widths = process.env.FOLIO_QA_URL ? [390] : [320, 390, 768, 1280];
    const defects = [];
    for (const width of widths) {
      const live = Boolean(process.env.FOLIO_QA_URL);
      const page = await browser.newPage({ baseURL: process.env.FOLIO_QA_URL || 'http://folio.test', viewport: { width, height: 844 } });
      const report = { id: 'r', title: '검수 문서', text: '본문', ids: [], citations: [], revision: 0, candidate: {} };
      const failure = '다른 화면에서 저장한 변경이 있어 문서를 다시 열어 주세요. conflict'.repeat(4);
      let finishSave;
      const saveGate = new Promise(resolve => { finishSave = resolve; });
      if (!live) {
        await page.route('**/*', async route => {
          const pathname = new URL(route.request().url()).pathname;
          if (pathname === '/') return route.fulfill({ contentType: 'text/html', body: html });
          if (pathname === '/api/reports') return route.fulfill({ json: [report] });
          if (pathname === '/api/reports/r' && route.request().method() === 'PATCH') {
            await saveGate;
            return route.fulfill({ status: 409, json: { detail: failure } });
          }
          if (pathname === '/api/documents' || pathname === '/api/report-requests') return route.fulfill({ json: [] });
          if (pathname === '/api/account') return route.fulfill({ json: { linked: false } });
          return route.abort();
        });
      }
      await page.goto('/');
      await page.locator('.topnav [data-id=library]').click();
      await page.locator('#cards [data-action=openreport]').first().click({ timeout: 8000 });
      const status = page.locator('#savestatus');
      const check = async (label, oneLine) => {
        const layout = await status.evaluate(el => {
          const range = document.createRange();
          range.selectNodeContents(el.firstChild);
          const bar = el.closest('.editorbar');
          const bounds = bar.getBoundingClientRect();
          const controls = [...bar.querySelectorAll('button')];
          return {
            lines: range.getClientRects().length,
            fits: controls.every(button => {
              const rect = button.getBoundingClientRect();
              return rect.left >= bounds.left - 1 && rect.right <= bounds.right + 1;
            }) && bar.scrollWidth <= bar.clientWidth + 1
          };
        });
        if (oneLine && layout.lines !== 1) defects.push(width + 'px ' + label + ': ' + layout.lines + ' lines');
        if (!layout.fits) defects.push(width + 'px ' + label + ': toolbar overflow');
      };
      await check('저장됨', true);
      if (!live) {
        await page.locator('.report-edit summary').click();
        await page.locator('#editorarea').fill('변경된 본문');
        await status.getByText('저장 중…').waitFor();
        await check('저장 중', true);
        finishSave();
        await status.getByText('내 변경을 버리고 다시 열기').waitFor();
        assert.match(await status.innerText(), /저장 실패/);
        assert.equal(await page.locator('#editorarea').inputValue(), '변경된 본문');
        await check('저장 실패', false);
      }
      await page.close();
    }
    assert.deepEqual(defects, []);
    console.log('PASS: report save status and toolbar at ' + widths.join(', ') + 'px');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
