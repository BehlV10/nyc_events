# Split list and map (prototype)

Not for merging. `split_map.py` holds the feature; `template.py` and `ux_home.py` have small hooks into it.
This folder only makes the pictures and the demo:

- `sample-dec26-evening.json.gz`: every listing from 5 PM on Saturday, Dec 26, 2026, from the Dec 22 scrape
- `build_page.py`: renders the homepage from that sample with the clock at 5:30 PM
- `build_demo.py`: one self-contained page with a drawn map
- `shots.mjs`, `serve.py`: drive the page in headless Chrome, check each step, take the pictures (`shots/`)
