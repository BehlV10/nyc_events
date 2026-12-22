# Prototype: cleaner event list

Nothing here runs on the site. `CLEAN_LAYOUT=ledger` or `CLEAN_LAYOUT=hours` in the environment turns the layout on for a build; without it the page is unchanged.

    python proto/build.py sample events.json sample.json            # Dec 22-24 of a crawl
    CLEAN_LAYOUT=ledger python proto/build.py page sample.json out  # the page
    python proto/demo.py sample.json demo                           # the demo: today's page and both versions
    python proto/scenarios.py act; node proto/shots.mjs <chrome> <port> scenarios-act.json   # checks and pictures
