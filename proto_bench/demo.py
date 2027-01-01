"""The demo page from the lean build, with two weeks of listings: demo.py <lean dir> <proto dir> <out>"""
import json,os,re,shutil,html,sys
src,repo,out=sys.argv[1:4]
shutil.rmtree(out,ignore_errors=True); os.makedirs(out)
p=open(src+'/index.html').read()
m=re.search(r"data-chunks='([^']*)'",p); ch=json.loads(html.unescape(m.group(1)))[:8]
dates={d for c in ch for d in c['dates']}
for c in ch: shutil.copy(f"{src}/{c['src'].split('?')[0]}",out)
p=p.replace(m.group(0),"data-chunks='"+html.escape(json.dumps(ch),quote=True)+"'")
p=re.sub(r"data-index='[^']*' ","",p)   # search stays inside the days in the demo
p=re.sub(r"const ALL_EVENT_DATES = (\[.*?\]);",lambda x:"const ALL_EVENT_DATES = "+json.dumps(sorted(dates))+";",p)
v=re.search(r"venues\.\w+\.json",p).group(0); shutil.copy(f"{src}/{v}",out); shutil.copy(repo+'/banner.webp',out)
site='https://nycfunevents.com/'
p=re.sub(r'(<a [^>]*href=")(?!https?:|#|mailto:|/|data:)([^"]+)"',lambda x:x.group(1)+site+x.group(2)+'"',p)
p=re.sub(r'(<a [^>]*href=")/([^"]*)"',lambda x:x.group(1)+site+x.group(2)+'"',p)
p=p.replace("href=\"venues/' +","href=\""+site+"venues/' +")
p=re.sub(r'<title>.*?</title>','<title>Lighter homepage</title>\n<meta name="claude:search" content="A working prototype of the nycfunevents.com homepage that sends about half the page code and draws event cards from compact data when they are shown. Browse dates, boroughs and categories, and use the venue search box in the filters. Looks like the current site.">\n<meta name="robots" content="noindex">',p,count=1)
p=re.sub(r'<link rel="(?:canonical|alternate|manifest|icon|apple-touch-icon)"[^>]*>\n?','',p)
p=re.sub(r'<script type="application/ld\+json">.*?</script>\n?','',p,flags=re.S)
note='''<div class="demo-note"><b>Prototype.</b> It should look the same as the site. What's new is under the hood, plus one box: <button type="button" id="demo-venue">try Find a venue</button>. <span id="demo-stat"></span></div>'''
p=p.replace('<a class="skip-link"',note+'\n  <a class="skip-link"',1)
p=p.replace("</style>\n</head>","  .demo-note { padding:9px 16px; font-size:13.5px; line-height:1.45; background:#10131c; color:#fff; } .demo-note button { font:inherit; font-weight:600; color:#8fc1ff; background:none; border:0; padding:0; text-decoration:underline; cursor:pointer; } @media (max-width:860px) { .demo-note { padding-right:160px; min-height:76px; } }\n</style>\n</head>",1)
p=p.replace("</body>","""<script>
document.getElementById('demo-venue').addEventListener('click', function () {
  if (matchMedia('(max-width: 860px)').matches) document.getElementById('mobile-filter-toggle').click();
  setTimeout(function () { var i = document.getElementById('vs-input'); if (!matchMedia('(max-width: 860px)').matches) i.scrollIntoView({ block: 'center' }); i.focus({ preventScroll: true }); }, 350);
});
setInterval(function () {
  var all = document.querySelectorAll('main li.event').length, drawn = all - document.querySelectorAll('main li[data-l]').length;
  document.getElementById('demo-stat').textContent = drawn.toLocaleString() + ' of ' + all.toLocaleString() + ' loaded cards drawn so far.';
}, 1000);
</script>
</body>""",1)
open(out+'/index.html','w').write(p)
print({f:os.path.getsize(out+'/'+f)//1000 for f in os.listdir(out)}, sorted(dates))
