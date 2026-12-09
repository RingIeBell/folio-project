const assert = require('node:assert/strict');
const {randomUUID} = require('node:crypto');
const {chromium} = require('playwright-core');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.FOLIO_TEST_BROWSER, headless: true});
  try {
    const page = await browser.newPage({baseURL: 'http://127.0.0.1:18768'});
    const headers = {'X-Folio': '1'};
    const nonce = randomUUID();
    async function upload(ext, text) {
      const response = await page.request.post('/api/documents', {headers, multipart: {
        file: {name: 'qa6-'+nonce+'.'+ext, mimeType:'application/octet-stream', buffer:Buffer.from(text)}
      }});
      assert.equal(response.status(), 202);
      return (await response.json()).id;
    }
    const txt = await upload('txt', '합성 본문 '+nonce);
    const hwp = await upload('hwp', 'truncated HWP '+nonce);
    await page.goto('/');
    await page.locator('.topnav [data-id=library]').click();
    async function open(id, state) {
      const card = page.locator('#cards .card').filter({has: page.locator('[data-action=source][data-id="'+id+'"]')});
      await card.getByText(state, {exact:true}).waitFor({timeout:20000});
      await card.locator('.card-title').click();
    }
    await open(hwp, '확인 필요');
    const readFailure = await page.locator('.workspace-original .error').innerText();
    assert.equal(await page.getByRole('link', {name:'원본 파일 내려받기'}).count(), 1);
    await page.locator('[data-action=closedrawer]').click();
    await open(txt, '검색 준비');
    let mode = 'offline';
    await page.route('**/api/documents/'+txt, route => {
      if (route.request().method()!=='PATCH') return route.continue();
      if (mode==='offline') return route.abort('failed');
      if (mode==='conflict') return route.fulfill({status:409, json:{detail:'다른 화면에서 먼저 저장했어요.'}});
      return route.continue();
    });
    const error = page.locator('#source-error');
    const note = page.locator('#source-note');
    await note.fill('연결 복구 후 저장할 메모');
    await error.getByRole('button',{name:'다시 저장',exact:true}).waitFor();
    const networkFailure = await error.innerText();
    assert.equal(await note.inputValue(), '연결 복구 후 저장할 메모');
    mode='conflict';
    await error.getByRole('button',{name:'다시 저장',exact:true}).click();
    await error.getByText(/다른 화면에서 먼저 저장했어요/).waitFor();
    assert.equal(await note.inputValue(), '연결 복구 후 저장할 메모');
    mode='online';
    await error.getByRole('button',{name:'다시 저장',exact:true}).click();
    await page.locator('#source-save-status').getByText('저장됨',{exact:true}).waitFor();
    await page.locator('[data-action=closedrawer]').click();
    await open(txt, '검색 준비');
    assert.equal(await note.inputValue(), '연결 복구 후 저장할 메모');
    await page.locator('[data-action=closedrawer]').click();
    assert.ok((await page.request.patch('/api/documents/'+txt,{headers,data:{rev:1,deleted:true}})).ok());
    await page.reload();
    await page.locator('.global-trash').click();
    await page.locator('[data-action=askpermanent][data-id="'+txt+'"]').click();
    const dialog = page.locator('#modal .modal');
    const deleteCopy=await dialog.innerText();
    await dialog.getByRole('button',{name:'취소'}).click();
    assert.equal(await page.locator('[data-action=askpermanent][data-id="'+txt+'"]').count(),1);
    assert.deepEqual({
      network:/연결을 확인한 뒤 다시 저장/.test(networkFailure),
      noTechnicalNetwork:!/Failed to fetch/.test(networkFailure),
      hwp:/HWP.*(손상|형식).*원본.*다시 올려/s.test(readFailure),
      noInternalError:!/[A-Za-z]+Error/.test(readFailure),
      deleteCopy:/복원할 수 없습니다/.test(deleteCopy)&&!/데모|브라우저 저장소/.test(deleteCopy)
    },{network:true,noTechnicalNetwork:true,hwp:true,noInternalError:true,deleteCopy:true});
    console.log('PASS: offline edit and retry, damaged HWP, permanent-delete copy and cancellation');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
