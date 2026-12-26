// The site's own copy is in near_words.py: a name typed with or without its spaces (tests/test_near_words.py keeps the two the same)
function flatWords(s){return (String(s||'').normalize('NFKD').toLowerCase().replace(/[\u0300-\u036f'\u2019\u2018`]/g,'').match(/[a-z0-9]+/g)||[]).join(' ');}
// Is q in t (both from flatWords), whatever either does with its spaces?
function sameWords(t,q){
  var s=q.replace(/ /g,''), m; if(s.length<5) return false;
  if(!sameWords.made||sameWords.n>99){sameWords.made={}; sameWords.n=0;}
  var re=sameWords.made[s]; if(!re){re=sameWords.made[s]=new RegExp(' '+s.split('').join(' ?'),'g'); sameWords.n++;}
  var stop=/^(?:a|an|and|at|for|in|of|on|the|to|with)$/; t=' '+t+' '; re.lastIndex=0;
  function gaps(x){var out={}, n=0; for(var i=0;i<x.length;i++) if(x.charAt(i)===' ') out[n]=1; else n++; return out;}
  while((m=re.exec(t))){
    var a=gaps(m[0].slice(1)), b=gaps(q), first=0, last=0;   // where one has a space and the other doesn't
    for(var i=1;i<s.length;i++) if(!a[i]!==!b[i]){first=first||i; last=i;}
    if(!first||(first>1&&(first<last||!stop.test(s.slice(0,first)))&&(s.length-last>3||(s.length-last>1&&/^s? /.test(t.slice(re.lastIndex)))))) return true;
    re.lastIndex=m.index+1;
  }
  return false;
}
// For a search that takes its words one by one: word i of all, alone or run together with the one beside it
function nearWord(t,w,i,all){return sameWords(t,flatWords(w))||(i+1<all.length&&sameWords(t,flatWords(w+' '+all[i+1])))||(i>0&&sameWords(t,flatWords(all[i-1]+' '+w)));}

export { flatWords, sameWords, nearWord };
