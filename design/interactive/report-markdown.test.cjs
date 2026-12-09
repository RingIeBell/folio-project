const test=require('node:test'),assert=require('node:assert/strict');
const marked=require('./vendor/marked.umd.cjs');
const {render}=require('./report-markdown.js');
const cite=n=>`<button data-ref="${n}">[${n+1}]</button>`;
test('headings, emphasis, tables, lists and citations render as markup',()=>{
 const text='## 제목\n\n**굵은 내용** [1]\n\n| 항목 | 설명 |\n| --- | --- |\n| 하나 | 자료 [2] |\n\n- 목록';
 const html=render(marked,text,2,cite);
 assert.match(html,/<h2>제목<\/h2>/);assert.match(html,/<strong>굵은 내용<\/strong>/);
 assert.match(html,/<table>/);assert.match(html,/<td>자료 <button data-ref="1">\[2\]<\/button><\/td>/);
 assert.match(html,/<li>목록<\/li>/);assert.match(html,/<button data-ref="0">\[1\]<\/button>/);
});
test('code, unknown references and raw HTML never execute or become citations',()=>{
 const html=render(marked,'`buf[1]` [99]\n\n```js\nx[1]\n```\n\n<img src=x onerror=alert(1)> [링크](javascript:alert(1))',1,cite);
 assert.match(html,/<code>buf\[1\]<\/code>/);assert.match(html,/<code class="language-js">x\[1\]/);
 assert.match(html,/\[99\]/);assert.doesNotMatch(html,/<button/);assert.doesNotMatch(html,/<img /);
 assert.doesNotMatch(html,/href="javascript:/i);assert.match(html,/&lt;img/);
});
test('ordinary links remain safe and citations do not consume link labels',()=>{
 const html=render(marked,'[1](https://example.com) [1]',1,cite);
 assert.match(html,/<a href="https:\/\/example\.com\//);assert.equal((html.match(/data-ref=/g)||[]).length,1);
});

test('adjacent citations each link while defined reference links keep their meaning',()=>{
 const html=render(marked,'[1][2] [1][name] [2][99]\n\n[name]: https://example.com',2,cite);
 assert.match(html,/<button data-ref="0">\[1\]<\/button><button data-ref="1">\[2\]<\/button>/);
 assert.match(html,/<a href="https:\/\/example.com\/"[^>]*>1<\/a>/);
 assert.match(html,/<button data-ref="1">\[2\]<\/button>\[99\]/);
});
test('bold inline code renders before a Korean particle without linking code',()=>{
 const html=render(marked,'**굵게**와 **코드 `VALUE[1]`**를 확인합니다. [1]',1,cite);
 assert.match(html,/<strong>굵게<\/strong>와 <strong>코드 <code>VALUE\[1\]<\/code><\/strong>를/);
 assert.equal((html.match(/data-ref=/g)||[]).length,1);
});
