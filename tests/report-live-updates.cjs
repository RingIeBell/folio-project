const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright-core');
(async()=>{const browser=await chromium.launch({executablePath:process.env.FOLIO_TEST_BROWSER,headless:true});try{
 const page=await browser.newPage({baseURL:'http://127.0.0.1:18765',viewport:process.env.FOLIO_TEST_MOBILE?{width:390,height:844}:{width:1280,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const html=fs.readFileSync('project/design/Folio 인터랙티브 디자인.html','utf8').replace('data-folio="design"','data-folio="personal"');
 let docs=[{id:'a',name:'원본.txt',title:'원본',version:'a',rev:0,status:'ready',created:'2026-01-01',tags:[],deleted:false,note:''}];
 let requests=[{request_id:'old',title:'이전 요청',purpose:'공부',sources:['a','b'],instructions:[],status:'held',progress:{phase:'stopped',completed:1,total:2}}],reports=[];
 await page.route('**/*',async route=>{const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(p==='/')return route.fulfill({contentType:'text/html',body:html});if(p==='/api/documents')return route.fulfill({json:docs});
  if(p==='/api/report-requests')return route.fulfill({json:requests});if(p==='/api/reports')return route.fulfill({json:reports});if(p==='/api/account')return route.fulfill({json:{linked:true,included_only:true,state:'ready'}});
  if(p==='/api/search')return route.fulfill({json:[]});
  if(p==='/api/documents/a/passages')return route.fulfill({json:[{seq:0,locator:'1행',text:'원문'}]});
  if(p==='/api/documents/a'&&req.method()==='PATCH'){docs=docs.map(d=>({...d,...req.postDataJSON(),rev:d.rev+1}));return route.fulfill({json:docs[0]});}
  if(p.startsWith('/api/documents/a/'))return route.fulfill({status:200,body:''});return route.abort();});
 await page.goto('/');await page.locator('.topnav [data-id=library]').click();await page.locator('.request-item').filter({hasText:'이전 요청'}).waitFor();
 await page.locator('#search').fill('새 문서');await page.waitForTimeout(250);
 const report=id=>({id,title:id==='r'?'새 문서':'추가 문서',text:'정리 내용',ids:['a'],instructionIds:[],purpose:'공부',date:'2026-01-01',revision:0,citations:[]});
 requests=[{request_id:'r',title:'새 문서',purpose:'공부',sources:['a','b'],instructions:[],status:'queued',progress:{phase:'preparing'}},...requests];
 await page.locator('.request-item').filter({hasText:'새 문서'}).getByText('실행 대기열',{exact:false}).waitFor({timeout:9000});
 requests=requests.map(r=>r.request_id==='r'?{...r,status:'completed',progress:{phase:'completed'}}:r);reports=[report('r')];
 await page.locator('.request-item').filter({hasText:'새 문서'}).getByText('정리 완료',{exact:true}).waitFor({timeout:9000});
 assert.equal(await page.locator('#search').inputValue(),'새 문서');assert.equal(await page.locator('#search').evaluate(e=>document.activeElement===e),true);
 await page.locator('#cards').getByText('새 문서',{exact:false}).first().waitFor({timeout:5000});
 await page.locator('#search').fill('');await page.locator('#cards [data-action=source][data-id=a]').first().click();await page.locator('#source-note').fill('작성 중인 메모');
 requests=[{request_id:'r2',title:'추가 문서',purpose:'공부',sources:['a','b'],instructions:[],status:'completed',progress:{phase:'completed'}},...requests];reports=[report('r2'),...reports];
 await page.locator('.request-item').filter({hasText:'추가 문서'}).getByText('정리 완료',{exact:true}).waitFor({timeout:9000});
 assert.equal(await page.locator('#source-note').inputValue(),'작성 중인 메모');assert.equal(await page.locator('.source-workspace').isVisible(),true);
 assert.deepEqual(errors,[]);console.log('PASS: external completed requests and documents update while search and detail editing are preserved');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
