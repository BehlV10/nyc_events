"""Builds the homepage from the latest crawl, then the versions to compare: build.py <events.json> <out>"""
import hashlib, json, os, re, shutil, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
events, out = map(os.path.abspath, sys.argv[1:3])
os.chdir(ROOT)
new = os.path.join(out, "banner")
if not os.path.exists(os.path.join(new, "index.html")):
    import template
    with open(events) as f:
        data = json.load(f)
    page, files = template.render_page(data, split_deferred=True)
    os.makedirs(new, exist_ok=True)
    for name, body in [("index.html", page)] + files:
        with open(os.path.join(new, name), "w") as f:
            f.write(body)
import lean_pages

def art(d):
    for n in ("banner.jpg", "banner.webp"):
        shutil.copy(os.path.join(ROOT, n), d)

def copy(name):
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    shutil.copytree(new, d)
    art(d)
    return d, open(os.path.join(d, "index.html")).read()

def save(d, page):
    with open(os.path.join(d, "index.html"), "w") as f:
        f.write(page)

def asset(d, body, ext):
    name = f"assets/app.{hashlib.sha1(body.encode()).hexdigest()[:10]}.{ext}"
    os.makedirs(os.path.join(d, "assets"), exist_ok=True)
    with open(os.path.join(d, name), "w") as f:
        f.write(body)
    return name

def split(d, page, css):
    a = page.rindex("  <script>\n"); b = page.index("</script>", a)
    js = asset(d, page[a:b].replace("  <script>\n", "", 1), "js")
    page = page[:a] + page[b + 9:]
    tags = f'<script defer src="{js}"></script>\n'
    if css:
        a, b = page.index("<style>"), page.index("</style>\n</head>")
        body = re.sub(r"url\('(?!https?:|data:|/)", "url('../", page[a + 7:b])
        tags = f'<link rel="stylesheet" href="{asset(d, body, "css")}">\n' + tags
        page = page[:a] + page[b + 9:]
    return page.replace("</head>", tags + "</head>", 1)

art(new)
d, page = copy("before")
save(d, re.sub(r"banner\.webp\?v=\w+", "banner.jpg?v=1", page))
d, page = copy("filejs")
save(d, split(d, page, False))
d, page = copy("filecssjs")
save(d, split(d, page, True))
shutil.rmtree(os.path.join(out, "lean"), ignore_errors=True)
cards, later = lean_pages.lean(new, os.path.join(out, "lean"))
art(os.path.join(out, "lean"))
print(len(cards), "cards;", len(later), "of today's as data")
