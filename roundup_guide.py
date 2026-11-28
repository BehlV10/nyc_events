"""/highlights/: the main calendar opened on all highlights (editor's picks and top listings).

The old /weekend/, /weekdays/, /weekend-guide/ and /weekday-guide/ pages were a date slice of the
same picks, so they were folded into it; seo.HUB_REDIRECTS sends their URLs here (the weekly email
and old Reddit posts link them). Kept in step with boston_events' roundup_guide.py.
"""
import os
import re
from html import escape

ROOT = os.path.dirname(os.path.abspath(__file__))


def roundup_guide_paths(reddit_dir=None, base_dir=None):
    """Site paths for the sitemap (redirects are left out)."""
    return ["highlights/"]


def write_highlights_redirect(base_dir, site_url=None):
    import seo
    site_url = (site_url or seo.get_site_url()).rstrip("/")
    idx_path = os.path.join(base_dir, "index.html")
    d = os.path.join(base_dir, "highlights")
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            html = f.read()
        inject = '<base href="../">\n<script>window.__DEFAULT_HIGHLIGHTS__=true;</script>\n'
        html = html.replace("<head>\n", f"<head>\n{inject}", 1)
        if '<base href="../">' not in html:
            html = html.replace("<head>", f"<head>\n{inject}", 1)
        html = re.sub(
            r'<link rel="canonical" href="[^"]*">',
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">',
            html,
            count=1,
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote highlights/index.html (in-place highlights calendar): {len(html):,} bytes")
        return out_path
    url = site_url + "/#picks=1&t=all"
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<title>NYC Event Highlights · NYC Fun Events</title>'
        f'<link rel="canonical" href="{escape(url)}">'
        '<meta http-equiv="refresh" content="0; url=../#picks=1&amp;t=all">'
        '<script>location.replace("../#picks=1&t=all")</script>'
        '</head><body><a href="../#picks=1&amp;t=all">View all NYC highlights →</a></body></html>\n'
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote highlights/index.html: {len(html):,} bytes")
    return out_path


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None):
    return [write_highlights_redirect(base_dir, site_url)]


if __name__ == "__main__":
    write_roundup_guides(ROOT)
