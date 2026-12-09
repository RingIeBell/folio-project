const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    for (const width of [1280, 390]) {
      const page = await browser.newPage({viewport: {width, height: 850}});
      const html = fs.readFileSync(path.join(__dirname, '../design/Folio 인터랙티브 디자인.html'), 'utf8')
        .replace('data-folio="design"', 'data-folio="personal"');
      let report = {id:'r', title:'기말고사', purpose:'시험 준비', ids:[], instructionIds:[],
        citations:[], text:'정리 내용', revision:0,
        exam_questions:[{question:'저장된 문제?', answer:'저장된 정답', sources:[1]}]};
      await page.route('**/*', route => {
        const url = new URL(route.request().url()).pathname;
        if (url === '/') return route.fulfill({contentType:'text/html', body:html});
        if (url === '/api/documents') return route.fulfill({json:[]});
        if (url === '/api/reports') return route.fulfill({json:[report]});
        if (url === '/api/report-requests') return route.fulfill({json:[]});
        if (url === '/api/account') return route.fulfill({json:{linked:true, included_only:true, state:'ready'}});
        if (url === '/api/reports/r' && route.request().method() === 'PATCH') {
          const change=route.request().postDataJSON();
          report={...report, text:change.text, revision:report.revision+1};
          return route.fulfill({json:report});
        }
        return route.abort();
      });
      await page.goto('http://127.0.0.1:18768/');
      await page.locator('.topnav [data-id=library]').click();
      await page.locator('[data-action=openreport][data-id=r]').first().click();
      const documentTab=page.locator('.sourceside').getByRole('button',{name:'정리 문서',exact:true});
      const examTab=page.locator('.sourceside').getByRole('button',{name:'예상 문제',exact:true});
      await documentTab.waitFor({timeout:5000});
      assert.equal(await documentTab.getAttribute('aria-current'),'page');
      assert.ok((await documentTab.boundingBox()).y < (await examTab.boundingBox()).y);
      await page.locator('.document-header summary').click();
      await page.locator('#editorarea').fill('수정한 정리 내용');
      await examTab.click();
      await page.getByText('1. 저장된 문제?').waitFor();
      assert.equal(report.text,'수정한 정리 내용');
      assert.equal(await examTab.getAttribute('aria-current'),'page');
      await documentTab.click();
      assert.equal(await page.locator('#editorarea').inputValue(),'수정한 정리 내용');
      await examTab.click();
      await page.getByText('1. 저장된 문제?').waitFor();
      await page.close();
    }
    console.log('PASS: desktop/mobile tabs, pending edit saved, saved questions retained');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
