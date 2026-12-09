const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage({viewport:{width:1280,height:900}});
    const html = fs.readFileSync(path.join(__dirname,'../design/Folio 인터랙티브 디자인.html'),'utf8')
      .replace('data-folio="design"','data-folio="personal"');
    const doc={id:'a',name:'원본.txt',version:'v1',rev:0,status:'ready',tags:[],summary:'',summary_state:'pending',note:'내 메모'};
    const writes=[];
    await page.route('**/*',route=>{
      const {pathname}=new URL(route.request().url());
      if(pathname==='/')return route.fulfill({contentType:'text/html',body:html});
      if(pathname==='/api/documents')return route.fulfill({json:[doc]});
      if(pathname==='/api/documents/a/passages')return route.fulfill({json:[]});
      if(pathname==='/api/documents/a'&&route.request().method()==='PATCH'){
        const payload=route.request().postDataJSON();
        writes.push(payload);
        Object.assign(doc,payload,{rev:doc.rev+1});
        return route.fulfill({json:doc});
      }
      if(pathname==='/api/account')return route.fulfill({json:{linked:true,included_only:true,state:'ready'}});
      if(['/api/report-requests','/api/reports'].includes(pathname))return route.fulfill({json:[]});
      return route.abort();
    });
    await page.goto('http://127.0.0.1:18768/');
    await page.locator('.topnav [data-id=library]').click();
    await page.locator('#cards .card-title').click();
    assert.equal(await page.getByRole('button',{name:'원본과 비교해 요약',exact:true}).count(),0);
    const status=page.locator('#source-summary-status');
    await status.getByText('자동 요약 대기 중').waitFor();
    assert.equal(await page.locator('#source-summary').inputValue(),'');
    Object.assign(doc,{summary_state:'analyzing'});
    await status.getByText('원본과 판독 본문을 검토하고 있어요.').waitFor();
    Object.assign(doc,{summary_state:'done',rev:1,summary:'원본을 대조한 핵심\n두 번째 항목'});
    await page.waitForFunction(expected=>document.querySelector('#source-summary')?.value===expected,doc.summary);
    assert.deepEqual(writes,[]);
    assert.equal(await page.locator('#source-note').inputValue(),'내 메모');
    await page.locator('#source-summary').fill('내가 고친 요약');
    await page.waitForFunction(()=>document.querySelector('#source-save-status')?.textContent==='저장됨');
    assert.deepEqual(writes,[{rev:1,summary:'내가 고친 요약'}]);
    console.log('PASS: no button, live automatic summary, manual edits use new revision');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
