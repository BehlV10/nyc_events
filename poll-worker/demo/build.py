"""Builds the demo page: the real voting view and the real poll service, with pretend friends and no server.

    python3 poll-worker/demo/build.py out.html
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def module(name):
    return re.sub(r"^export (?=const|class|function|async)", "", re.sub(r"^import .*\n", "", read("poll-worker", name), flags=re.M), flags=re.M)


page = read("schedule", "index.html")
tools = page[page.index("  function safeUrl"):page.index("  function setTitle")]
tools = tools[:tools.index("  function icsText")] + tools[tools.index("  function isWeekend"):]   # no downloads in the demo
css = page[page.index("  .days {"):page.index("  .empty {")] + page[page.index("  .actions {"):page.index("  .btn:focus")]
parts = {
    "CSS": css + read("schedule", "poll.css"),
    "VOTING": read("schedule", "poll.js"),
    "TOOLS": "var TZ = 'America/New_York', HOURS = 2, KEEP_SECONDS = 86400;\n" + tools,
    "SERVICE": module("poll.js") + module("api.js") + module("fake.js"),
    "LIST": read("poll-worker", "demo", "list.json"),
}
html = read("poll-worker", "demo", "page.html")
for key, value in parts.items():
    html = html.replace("/*{" + key + "}*/", value.replace("</script", "<\\/script"))
with open(sys.argv[1], "w", encoding="utf-8") as f:
    f.write(html)
