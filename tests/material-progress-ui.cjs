const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright-core');

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.FOLIO_TEST_BROWSER,headless:true});
 try{
  const page=await browser.newPage();
  const html=fs.readFileSync(path.join(__dirname,'../design/Folio 인터랙티브 디자인.html'),'utf8').replace('data-folio="design"','data-folio="personal"');
  const doc={id:'a',name:'자료.pdf',version:'v1',rev:0,status:'partial',reason:'일부 문자 확인 필요',summary_state:'analyzing',summary_completed:2,summary_total:10,tags:[]};
  await page.route('**/*',route=>{
   const url=new URL(route.request().url()).pathname;
   if(url==='/')return route.fulfill({contentType:'text/html',body:html});
   if(url==='/api/documents')return route.fulfill({json:[doc]});
   if(url==='/api/account')return route.fulfill({json:{linked:true,included_only:true,state:'ready'}});
   if(['/api/report-requests','/api/reports'].includes(url))return route.fulfill({json:[]});
   return route.abort();
  });
  await page.goto('http://127.0.0.1:18768/');
  await page.locator('.topnav [data-id=library]').click();
  let card=page.locator('#cards .card').filter({hasText:'자료.pdf'});
  await card.getByText('일부 판독',{exact:true}).waitFor();
  await card.getByText('AI 요약 중',{exact:true}).waitFor({timeout:5000});
  assert.equal(await card.locator('progress').getAttribute('value'),'19');
  doc.summary_completed=5;
  await page.waitForFunction(()=>document.querySelector('#cards progress')?.value===48);
  doc.summary_state='done';
  await card.getByText('AI 요약 중',{exact:true}).waitFor({state:'detached',timeout:10000});
  assert.equal(await card.getByText('일부 판독',{exact:true}).count(),1);
  assert.equal(await card.locator('progress').getAttribute('value'),'100');
  assert.match(await card.locator('.material-progress').innerText(),/요약 완료/);
  doc.summary_state='stopped';
  await card.getByText('요약 정지됨',{exact:true}).first().waitFor({timeout:12000});
  await page.locator('[data-action=view][data-id=list]').click();
  card=page.locator('#cards .list-row').filter({hasText:'자료.pdf'});
  assert.ok(await card.getByText('요약 정지됨',{exact:true}).count()>=1);
  console.log('PASS: extraction and AI progress remain distinct and update automatically');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
