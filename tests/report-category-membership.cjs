const fs=require('node:fs'),assert=require('node:assert/strict');const {chromium}=require('playwright-core');
(async()=>{const browser=await chromium.launch({executablePath:process.env.FOLIO_TEST_BROWSER,headless:true});try{
 const page=await browser.newPage({baseURL:'http://127.0.0.1:18765',viewport:process.env.FOLIO_TEST_MOBILE?{width:390,height:844}:{width:1280,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const html=fs.readFileSync('project/design/Folio 인터랙티브 디자인.html','utf8').replace('data-folio="design"','data-folio="personal"');
 const docs=[{id:'a',name:'강의.pdf',title:'강의',version:'a',rev:0,status:'ready',created:'2026-01-01',tags:['AI'],deleted:false},{id:'b',name:'설계.pdf',title:'설계',version:'b',rev:0,status:'ready',created:'2026-01-01',tags:['제품'],deleted:false},{id:'c',name:'참고.pdf',title:'참고',version:'c',rev:0,status:'ready',created:'2026-01-01',tags:['AI'],deleted:false}];
 const reports=[{id:'r',title:'통합 정리',text:'특별한 핵심 내용',ids:['a','b','c'],purpose:'공부',date:'2026-01-01',revision:0,citations:[]}];
 await page.route('**/*',async route=>{const u=new URL(route.request().url()),p=u.pathname;if(p==='/')return route.fulfill({contentType:'text/html',body:html});if(p==='/api/documents')return route.fulfill({json:docs});if(p==='/api/reports')return route.fulfill({json:reports});if(p==='/api/report-requests')return route.fulfill({json:[]});if(p==='/api/account')return route.fulfill({json:{linked:false}});if(p==='/api/search')return route.fulfill({json:[]});return route.abort()});
 await page.goto('/');await page.locator('.topnav [data-id=library]').click();
 const ai=page.locator('.tabs [data-action=filtertopic][data-id=AI]');assert.match(await ai.innerText(),/3/);await ai.click();assert.equal(await page.locator('#cards [data-action=openreport][data-id=r]').count(),2);
 await page.locator('[data-action=selectvisible]').click();assert.equal(await page.locator('#cards input[data-select]:checked').count(),2);
 await page.locator('#typefilter').selectOption({label:'정리 문서'});assert.equal(await page.locator('#cards [data-action=openreport][data-id=r]').count(),2);assert.equal(await page.locator('#cards input[data-select]').count(),0);
 await page.locator('#search').fill('특별한');await page.waitForTimeout(500);assert.equal(await page.locator('#cards [data-action=openreport][data-id=r]').count(),2);
 await page.locator('#search').fill('');await page.locator('#typefilter').selectOption({label:'전체 형식'});await page.locator('.tabs [data-id=제품]').click();assert.equal(await page.locator('#cards [data-action=openreport][data-id=r]').count(),2);
 await page.locator('.topnav [data-id=map]').click();await page.locator('.mapaside [data-action=maptopic][data-id=AI]').click();assert.equal(await page.locator('.mapaside .maplistrow [data-action=openreport][data-id=r]').count(),1);
 assert.deepEqual(errors,[]);console.log('PASS: source category report membership, counts, filters, search, selections and map list');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
