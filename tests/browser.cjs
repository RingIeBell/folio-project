const assert=require('node:assert/strict');
const {chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
 const page=await browser.newPage({baseURL:'http://127.0.0.1:18765',viewport:{width:1360,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://127.0.0.1:18765');
 await page.getByRole('heading',{name:'내 자료실'}).waitFor();
 const file='브랜드 검수.txt',body='패키지 리필 샘플\n이달 서울 항공권 예매 기록';
 await page.locator('#filein').setInputFiles({name:file,mimeType:'text/plain',buffer:Buffer.from(body)});
 await page.locator('#toast').filter({hasText:'보관 요청'}).waitFor();
 await page.locator('.docCard').filter({hasText:file}).filter({hasText:'정리 완료'}).first().waitFor({timeout:60000});
 await page.locator('#search').fill('항공권 예매');
 await page.locator('#search').press('Enter');
 await page.getByRole('heading',{name:'검색 결과',exact:true}).first().waitFor();
 await page.locator('.docCard [data-doc]').first().click();
 await page.locator('#detail .sourcepart.hit').waitFor();
 assert.match(await page.locator('.sourcepart.hit').innerText(),/2행/);
 const bytes=await (await page.request.get(await page.getByText('원본 다운로드').getAttribute('href'))).body();
 assert.equal(bytes.toString(),body);
 await page.locator('#note').fill('검수 메모');
 await page.getByRole('button',{name:'편집 저장'}).click();
 await page.getByText('반영했습니다.').waitFor();
 await page.locator('[data-action="closedetail"]').click();
 await page.locator('[data-nav="map"]').click();
 await page.locator('#mapcanvas').waitFor();
 await page.locator('[data-action="spin"]').click();
 await page.locator('[data-action="mode2"]').click();
 await page.locator('.mapAside [data-doc]').filter({hasText:file}).first().click();
 assert.equal(await page.locator('#note').inputValue(),'검수 메모');
 assert.deepEqual(errors,[]);
 console.log('Browser PASS: upload, real worker, search, cited line, original bytes, edit, 3D/2D and shared viewer');
 } finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

