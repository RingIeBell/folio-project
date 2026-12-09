const test=require('node:test'),assert=require('node:assert/strict');
const {render}=require('./report-figures');
test('diagrams escape model text and originals use only local report URLs',()=>{
 const diagram=render({kind:'diagram',title:'<script>x</script>',nodes:['<img onerror=x>','B'],edges:[{from:0,to:1,label:'<b>'}]},0,'x');
 assert.ok(!diagram.includes('<script>'));assert.ok(!diagram.includes('<img onerror'));assert.match(diagram,/&lt;script&gt;/);
 const source=render({kind:'source'},1,'a/b');assert.match(source,/\/api\/reports\/a%2Fb\/figures\/1/);
});
