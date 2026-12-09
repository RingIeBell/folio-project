(function(root){
  'use strict';
  const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  function render(markdown,text,citationCount,renderCitation){
    const parser=new markdown.Marked({gfm:true,breaks:true});
    parser.use({
      renderer:{
        html(token){return escape(token.text);},
        image(token){return escape(token.text||'이미지');},
        link(token){
          const body=this.parser.parseInline(token.tokens);
          let url;
          try{url=new URL(token.href);}catch{return body;}
          if(!['http:','https:'].includes(url.protocol))return body;
          return '<a href="'+escape(url.href)+'" target="_blank" rel="noopener noreferrer">'+body+'</a>';
        }
      },
      extensions:[{
        name:'folioKoreanCodeStrong',level:'inline',
        tokenizer(source){
          // CommonMark treats a closing backtick as punctuation, which prevents
          // a bold span from closing immediately before a Hangul particle.
          const match=/^\*\*((?:[^*\x60\n]|(\x60+)(?!\x60)[^\n]+?\2(?!\x60))+?)\*\*(?=[가-힣])/.exec(source);
          if(!match||!match[2]||/^\s|\s$/.test(match[1]))return;
          return {type:'strong',raw:match[0],text:match[1],tokens:this.lexer.inlineTokens(match[1])};
        }
      },{
        name:'folioCitation',level:'inline',start(source){return source.indexOf('[');},
        tokenizer(source){
          const match=/^\[([1-9][0-9]*)\](?!\()/.exec(source);
          if(!match||this.lexer.state.inLink)return;
          const links=this.lexer.tokens.links;
          const reference=/^\[([^\[\]\n]*)\]/.exec(source.slice(match[0].length));
          const label=(reference?.[1]||match[1]).replace(/\s+/g,' ').toLowerCase();
          if(Object.hasOwn(links,label))return;
          const number=Number(match[1]);
          if(!Number.isSafeInteger(number)||number>citationCount)return;
          return {type:'folioCitation',raw:match[0],index:number-1};
        },
        renderer(token){return renderCitation(token.index);}
      }]
    });
    return parser.parse(String(text||''));
  }
  if(typeof module!=='undefined')module.exports={render};else root.FolioMarkdown={render};
})(globalThis);
