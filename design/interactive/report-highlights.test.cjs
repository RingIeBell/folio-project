const test=require('node:test'),assert=require('node:assert/strict');
const {resolve}=require('./report-highlights.js');
test('highlights follow uniquely moved text and never guess repeated or missing text',()=>{
 const rows=[{id:'a',start:0,end:2,quote:'가나'},{id:'b',start:6,end:8,quote:'다라'}];
 assert.deepEqual(resolve('추가 가나 다라',rows).map(x=>[x.id,x.start,x.end]),[['a',3,5],['b',6,8]]);
 assert.deepEqual(resolve('가나 가나', [{id:'x',start:10,end:12,quote:'가나'}]),[]);
 assert.deepEqual(resolve('다른 내용',rows),[]);
});
test('changed surrounding text cannot silently match a repeated phrase',()=>{
 const row={id:'x',start:0,end:2,quote:'반복',prefix:'',suffix:' 원래'};
 assert.deepEqual(resolve('반복 다른 반복 원래',[row]),[]);
});
