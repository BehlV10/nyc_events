"""The guides that used to be plain lists (/this-weekend/, /brooklyn/, /jazz/, /trivia/...), on the shared
layout of /comedy/ and /music/ (comedy_hub.py): featured row, search, dates, borough, type, free, Near me, map
and "load more". Each entry here is a PROFILES entry for comedy_hub, built from a short spec.

Also the site-wide list of guides by topic (GUIDE_GROUPS, the More menu) and which guides link to which
(RELATED, the "Keep exploring" cards).
"""
import re
from html import escape

import genre_hubs
import line_icons

# (key, label, icon) by home-page category; the last is the catch-all
_KIND_BY_BUCKET = {
    "Music & nightlife": "music", "Stage": "stage", "Arts & culture": "arts", "Games & trivia": "games",
    "Outdoors & active": "outdoors", "Food & drink": "food", "Markets & Festivals": "markets",
    "Tech & Startups": "tech", "Kids & Family": "kids",
}
_KINDS = (("music", "Music & nightlife", "music"), ("stage", "Theater & comedy", "ticket"), ("arts", "Arts, books & film", "palette"),
          ("games", "Games & trivia", "dice"), ("outdoors", "Outdoors & active", "tree"), ("food", "Food & drink", "glass"),
          ("markets", "Markets & festivals", "bag"), ("tech", "Tech & startups", "laptop"), ("kids", "Kids & family", "balloon"),
          ("community", "Community", "spark"))


def _kind_of(e):
    from scrapers import category_bucket
    return _KIND_BY_BUCKET.get(category_bucket(e.get("category") or "other"), "community")


def _by_title(*rules, venue=False):
    """style_of from (key, regex) pairs: the first that matches the title, else the last style."""
    compiled = [(k, re.compile(rx, re.I)) for k, rx in rules]

    def style(e):
        text = f"{e.get('name') or ''} {e.get('category') or ''}" + (f" {e.get('venue') or ''}" if venue else "")
        return next((k for k, rx in compiled if rx.search(text)), "other")
    return style


def _lgbtq_style(e):
    title, cat = (e.get("name") or ""), (e.get("category") or "")
    if re.search(r"(?i)\bdrag\b|burlesque|\bqueens?\b(?!\s*(?:borough|public|library|college))", title):
        return "drag"
    if cat in ("clubbing", "party", "music", "dance"):
        return "party"
    if cat in ("comedy", "theater", "stage", "film"):
        return "stage"
    return "other"


# slug -> h1 is the hub's own title. accent: button colour (white text on it passes 4.5:1); glow: hero tint.
_TIME = dict(styles=_KINDS, style_of=_kind_of, style_title="Category", accent="#2563eb", glow="59,130,246",
             search="Shows, venues, neighborhoods…")
SPECS = {
    "today": {**_TIME, "eyebrow": "Worth going out for today"},
    "brooklyn-events-tonight": {**_TIME, "eyebrow": "Worth going out for tonight", "accent": "#be185d", "glow": "236,72,153"},
    "this-weekend": {**_TIME, "eyebrow": "The weekend's big ones"},
    "free-this-weekend": {**_TIME, "eyebrow": "Free this weekend", "accent": "#047857", "glow": "16,185,129"},
    "free": {**_TIME, "eyebrow": "Free and coming up", "accent": "#047857", "glow": "16,185,129"},
    "manhattan": {**_TIME, "eyebrow": "Big this week in Manhattan"},
    "brooklyn": {**_TIME, "eyebrow": "Big this week in Brooklyn", "accent": "#be185d", "glow": "236,72,153"},
    "queens": {**_TIME, "eyebrow": "Big this week in Queens", "accent": "#b45309", "glow": "245,158,11"},
    "bronx": {**_TIME, "eyebrow": "Big this week in the Bronx", "accent": "#047857", "glow": "16,185,129"},
    "staten-island": {**_TIME, "eyebrow": "Coming up on Staten Island", "accent": "#6d28d9", "glow": "139,92,246"},
    "run-clubs": dict(
        styles=(("race", "Races", "ball"), ("track", "Track & workouts", "ball"), ("other", "Group runs", "ball")),
        style_of=_by_title(("race", r"\b(5k|10k|half[- ]marathon|marathon|race|mile[rs]?)\b"), ("track", r"\b(track|speed|interval|workout|hill)\b")),
        style_title="Type", accent="#c2410c", glow="249,115,22", search="Clubs, parks, distances…", eyebrow="Coming up", noun="runs", unit="runs"),
    "outdoors": dict(
        styles=(("birds", "Birding", "tree"), ("hike", "Hikes & walks", "tree"), ("water", "On the water", "wave"),
                ("volunteer", "Gardening & volunteering", "tree"), ("skate", "Skating & sports", "ball"), ("other", "Other outdoor events", "tree")),
        style_of=_by_title(("birds", r"\bbird"), ("water", r"\b(kayak|canoe|row(ing)?|sail|paddle)"), ("hike", r"\b(hik|walk|trail|stroll|ramble|tour)"),
                           ("volunteer", r"\b(garden|volunteer|plant|compost|clean[- ]?up|steward|tree)"),
                           ("skate", r"\b(skat|ski|cycl|bike|ride|run|yoga|fitness|soccer|tennis|basketball|workout)")),
        style_title="Type", accent="#15803d", glow="34,197,94", search="Parks, hikes, birding…", eyebrow="Get outside", noun="outdoor events"),
    "board-games": dict(
        styles=(("trivia", "Trivia & bingo", "dice"), ("board", "Board & card games", "dice"), ("chess", "Chess", "dice"),
                ("rpg", "D&D & tabletop", "dice"), ("other", "Other game nights", "dice")),
        style_of=_by_title(("trivia", r"\b(trivia|quiz|bingo|jeopardy)"), ("chess", r"\bchess"), ("rpg", r"(\bd ?& ?d\b|dungeons|warhammer|rpg|role[- ]?play|tabletop)"),
                           ("board", r"\b(board|card|game night|mahjong|mah jongg|magic|pok[eé]mon|catan|scrabble|bridge|poker|dominoes|gaming)")),
        style_title="Game", accent="#6d28d9", glow="139,92,246", search="Trivia, chess, game cafés…", eyebrow="Game nights coming up", noun="game nights", unit="nights"),
    "trivia": dict(
        styles=(("bingo", "Bingo & music trivia", "music"), ("theme", "Themed trivia", "film"), ("other", "Pub trivia", "dice")),
        style_of=_by_title(("bingo", r"\b(bingo|name that tune|music trivia)"),
                           ("theme", r"(\btrivia\s*:|: ?[\w' ]+trivia|\b(harry potter|taylor|swift|office|friends|disney|star wars|holiday|christmas|movie|film|tv|90s|80s|seinfeld|simpsons|marvel|sports)\b)")),
        style_title="Type", accent="#6d28d9", glow="139,92,246", search="Bars, hosts, themes…", eyebrow="Themed nights coming up", noun="trivia nights", unit="nights", place="bar"),
    "goth": dict(
        styles=(("goth", "Goth & darkwave", "music"), ("industrial", "Industrial & EBM", "music"), ("postpunk", "Post-punk & new wave", "music"), ("other", "Other dark nights", "moon")),
        style_of=_by_title(("industrial", r"\b(industrial|ebm|defcon|stimulate)"), ("postpunk", r"\b(post[- ]?punk|new wave|minimal synth)"),
                           ("goth", r"\b(goth|darkwave|coldwave|deathrock|batcave|synthicide|vampire)")),
        style_title="Sound", accent="#7e22ce", glow="126,34,206", search="Bands, DJs, clubs…", eyebrow="Dark nights ahead", noun="nights", unit="nights"),
    "metal": dict(
        styles=(("metal", "Metal", "music"), ("punk", "Punk", "music"), ("hardcore", "Hardcore & emo", "music"), ("shoegaze", "Shoegaze & noise", "music"), ("other", "Other heavy shows", "music")),
        style_of=_by_title(("shoegaze", r"\b(shoegaze|noise rock)"), ("hardcore", r"\b(hardcore|emo|screamo)"), ("punk", r"\bpunk"),
                           ("metal", r"\b(metal|doom|thrash|sludge|grindcore|deathcore|stoner)")),
        style_title="Sound", accent="#b91c1c", glow="185,28,28", search="Bands, venues…", eyebrow="Loud and coming up", noun="shows"),
    "rock": dict(
        styles=genre_hubs.styles("rock"), style_of=genre_hubs.style_of("rock"),
        style_title="Sound", accent="#c2410c", glow="249,115,22", search="Bands, venues…", eyebrow="Big shows & picks", noun="shows", unit="shows",
        rooms=("madison square", "barclays", "radio city", "beacon theat", "brooklyn paramount", "terminal 5", "irving plaza", "webster hall", "brooklyn steel", "music hall of williamsburg",
               "bowery ballroom", "forest hills", "prudential", "ubs arena", "sony hall", "gramercy", "kings theatre", "warsaw", "racket", "knockdown")),
    "folk": dict(
        styles=genre_hubs.styles("folk"), style_of=genre_hubs.style_of("folk"),
        style_title="Style", accent="#4d7c0f", glow="132,204,22", search="Artists, sessions, bars…", eyebrow="Concerts coming up", noun="shows & sessions", unit="shows",
        rooms=("jalopy", "skinny dennis", "sony hall", "city winery", "irish arts center", "town hall", "beacon theat", "carnegie", "brooklyn bowl", "bowery ballroom")),
    "jazz": dict(
        styles=(("blues", "Blues", "music"), ("latin", "Latin jazz", "music"), ("big", "Big band & swing", "music"), ("vocal", "Vocalists", "mic"), ("brunch", "Jazz brunch", "glass"), ("other", "Jazz", "music")),
        style_of=_by_title(("brunch", r"\bbrunch"), ("blues", r"\bblues"), ("latin", r"\b(latin|afro[- ]?cuban|bossa|brazil|salsa)"), ("big", r"\b(big band|orchestra|swing)"), ("vocal", r"\b(sings|vocal|singer)")),
        style_title="Style", accent="#1d4ed8", glow="37,99,235", search="Musicians, clubs…", eyebrow="On the stand", noun="sets", unit="sets", place="club",
        rooms=("village vanguard", "blue note", "birdland", "smoke jazz", "dizzy", "jazz at lincoln center", "sony hall", "town hall", "carnegie hall", "iridium")),
    "classical": dict(
        styles=(("opera", "Opera & choral", "ticket"), ("orch", "Orchestra", "music"), ("chamber", "Chamber & recitals", "music"), ("other", "Other classical", "music")),
        style_of=_by_title(("opera", r"\b(opera|choral|choir|chorus|messiah|carol|singers|vocal|cantata|oratorio)"), ("orch", r"\b(symphon|orchestra|philharmonic|concerto)"),
                           ("chamber", r"\b(chamber|quartet|trio|quintet|recital|sonata|piano|violin|cello|organ)")),
        style_title="Type", accent="#92400e", glow="217,119,6", search="Composers, halls, ensembles…", eyebrow="In the big halls", noun="concerts", unit="concerts", place="hall",
        rooms=("carnegie hall", "lincoln center", "david geffen", "alice tully", "metropolitan opera", "juilliard", "92ny", "92nd street y", "merkin", "st. john the divine", "trinity", "bam ")),
    "latin": dict(
        styles=(("reggaeton", "Reggaeton & perreo", "music"), ("salsa", "Salsa & bachata", "people"), ("jazz", "Latin jazz", "music"), ("cumbia", "Cumbia & merengue", "music"), ("other", "Other Latin nights", "music")),
        style_of=_by_title(("reggaeton", r"\b(reggaeton|perreo|dembow|bad bunny)"), ("jazz", r"\blatin jazz"), ("salsa", r"\b(salsa|bachata)"), ("cumbia", r"\b(cumbia|merengue)")),
        style_title="Style", accent="#be123c", glow="225,29,72", search="DJs, clubs, styles…", eyebrow="Nights coming up", noun="nights", unit="nights", place="club"),
    "dance": dict(
        styles=(("salsa", "Salsa & bachata", "people"), ("swing", "Swing & lindy hop", "people"), ("tango", "Tango", "people"), ("zouk", "Kizomba & zouk", "spark"),
                ("folk", "Contra, square & folk", "music"), ("ballroom", "Ballroom & line", "people"), ("other", "Other dance nights", "music")),
        style_of=_by_title(("salsa", r"\b(salsa|bachata|mambo|cumbia)"), ("swing", r"\b(swing|lindy|westie|balboa|shag)"), ("tango", r"\b(tango|milonga)"), ("zouk", r"\b(kizomba|zouk)"),
                           ("folk", r"\b(contra|square|folk|ceili|ceilidh|scottish|irish|english country|israeli)"), ("ballroom", r"\b(ballroom|waltz|line danc|two[- ]?step|hustle)")),
        style_title="Dance", accent="#be185d", glow="236,72,153", search="Styles, studios, socials…", eyebrow="Socials coming up", noun="dances", unit="dances"),
    "karaoke": dict(
        styles=(("karaoke", "Karaoke", "mic"), ("poetry", "Poetry & spoken word", "book"), ("sing", "Sing-alongs", "music"), ("other", "Open mics", "mic")),
        style_of=_by_title(("karaoke", r"\bkaraoke"), ("poetry", r"\b(poet|spoken word|slam)"), ("sing", r"\bsing[- ]?along")),
        style_title="Type", accent="#a21caf", glow="192,38,211", search="Bars, hosts…", eyebrow="Get on stage", noun="nights", unit="nights", place="bar"),
    "books": dict(
        styles=(("poetry", "Poetry", "palette"), ("club", "Book clubs", "people"), ("story", "Storytelling", "mic"), ("other", "Author talks & readings", "book")),
        style_of=_by_title(("poetry", r"\b(poet|spoken word)"), ("club", r"\b(book club|book group|reading group|book discussion|silent book)"), ("story", r"\b(storytell|story slam|the moth)")),
        style_title="Type", accent="#0f766e", glow="20,184,166", search="Authors, bookstores…", eyebrow="Author nights coming up", noun="book events", place="bookstore"),
    "talks": dict(
        styles=(("panel", "Panels & debates", "people"), ("museum", "Gallery & museum talks", "palette"), ("science", "Science & history", "spark"), ("other", "Lectures & talks", "mic")),
        style_of=_by_title(("museum", r"\b(gallery talk|artist talk|curator|museum|exhibition)"), ("panel", r"\b(panel|debate|forum|symposium|in conversation|conversation with)"),
                           ("science", r"\b(science|scien|astronom|physics|history|archaeolog|climate|brain|nature|nerd nite)")),
        style_title="Type", accent="#0f766e", glow="20,184,166", search="Topics, speakers, places…", eyebrow="Talks coming up", noun="talks", unit="talks"),
    "art": dict(
        styles=(("opening", "Openings & parties", "glass"), ("tour", "Tours & talks", "mic"), ("draw", "Drawing & open studios", "palette"), ("other", "Exhibitions & events", "palette")),
        style_of=_by_title(("opening", r"\b(opening|reception|vernissage|party|first (friday|saturday))"), ("draw", r"\b(draw|sketch|open studio)"), ("tour", r"\b(tour|talk|lecture|curator|walk)")),
        style_title="Type", accent="#be123c", glow="244,63,94", search="Artists, museums, galleries…", eyebrow="Openings and big shows", noun="art events", place="museum or gallery",
        rooms=("moma", "museum of modern art", "metropolitan museum", "whitney", "guggenheim", "brooklyn museum", "new museum", "frick", "morgan library", "noguchi", "the shed", "park avenue armory")),
    "crafts": dict(
        styles=(("clay", "Pottery & clay", "palette"), ("fiber", "Knitting, sewing & fiber", "palette"), ("paint", "Painting & drawing", "palette"), ("print", "Print, paper & books", "palette"),
                ("flower", "Flowers, wreaths & candles", "spark"), ("other", "Other workshops", "palette")),
        style_of=_by_title(("clay", r"\b(potter|ceramic|clay|wheel)"), ("fiber", r"\b(knit|crochet|sew|embroid|weav|quilt|macram|textile|yarn|felt)"), ("paint", r"\b(paint|watercolor|draw)"),
                           ("print", r"\b(print|linocut|bookbind|calligraph|origami|collage|paper|zine|card)"), ("flower", r"\b(flower|floral|wreath|candle|terrarium|soap)")),
        style_title="Craft", accent="#b45309", glow="245,158,11", search="Pottery, knitting, studios…", eyebrow="Make something", noun="workshops", unit="workshops", place="studio"),
    "fitness": dict(
        styles=(("yoga", "Yoga & pilates", "ball"), ("run", "Running", "ball"), ("hike", "Hikes & walks", "tree"), ("bike", "Cycling", "ball"), ("water", "On the water", "wave"), ("other", "Workouts & sports", "spark")),
        style_of=_by_title(("yoga", r"\b(yoga|pilates|tai chi|meditat|stretch)"), ("run", r"\b(run|5k|10k|marathon)"), ("bike", r"\b(bike|cycl|ride)"), ("water", r"\b(kayak|row|paddle|swim)"),
                           ("hike", r"\b(hik|walk|trail|bird)")),
        style_title="Type", accent="#15803d", glow="34,197,94", search="Yoga, runs, parks…", eyebrow="Get moving", noun="activities", unit="activities"),
    "food-drink": dict(
        styles=(("wine", "Wine", "glass"), ("beer", "Beer & cider", "glass"), ("spirits", "Cocktails & spirits", "glass"), ("cook", "Cooking classes", "people"), ("tour", "Tours & festivals", "spark"), ("dinner", "Dinners & brunch", "glass"), ("other", "Other tastings", "spark")),
        style_of=_by_title(("cook", r"\b(cooking|baking|class|workshop|making|lesson)"), ("tour", r"\b(tour|crawl|festival|fest)\b"), ("wine", r"\b(wine|sommelier|champagne)"), ("beer", r"\b(beer|brew|cider|tap)"),
                           ("spirits", r"\b(cocktail|whisk|bourbon|tequila|mezcal|sake|spirits|mixolog|distill|gin|rum)"), ("dinner", r"\b(dinner|brunch|supper|chef|tea|table)")),
        style_title="Type", accent="#9f1239", glow="190,24,93", search="Tastings, chefs, classes…", eyebrow="Tables and tastings", noun="food events"),
    "tech": dict(
        styles=(("ai", "AI", "laptop"), ("hack", "Hackathons & demos", "music"), ("founders", "Startups & investors", "laptop"), ("dev", "Dev & engineering", "laptop"),
                ("web3", "Web3 & crypto", "laptop"), ("other", "Networking & socials", "people")),
        style_of=_by_title(("hack", r"\b(hackathon|hack night|build night|demo night|demo day|buildathon|shipathon|(code|coding) jam|vibe ?cod)"),
                           ("ai", r"\b(ai|artificial intelligence|llms?|gpt|agents?|agentic|machine learning|deep learning|genai|claude|openai|anthropic|rag|mcp)\b"),
                           ("web3", r"\b(web3|crypto|blockchain|ethereum|solana|bitcoin|defi|nft|onchain)"),
                           ("dev", r"\b(developers?|engineers?|engineering|python|javascript|typescript|rust|golang|react|kubernetes|cloud|devops|data|security|cybersecurity|open source|software)\b"),
                           ("founders", r"\b(startups?|founders?|entrepreneurs?|pitch|accelerator|y combinator|gtm|saas|fintech|venture|vc|investors?|angel|fundraising)\b")),
        style_title="Topic", accent="#c2410c", glow="255,90,0", search="AI, startups, hackathons…", eyebrow="Meetups and demos coming up", noun="tech events"),
    "lgbtq": dict(
        styles=(("drag", "Drag & burlesque", "ticket"), ("party", "Parties & music", "music"), ("stage", "Comedy, theater & film", "ticket"), ("other", "Community & more", "people")),
        style_of=_lgbtq_style, style_title="Type", accent="#a21caf", glow="217,70,239", search="Drag, parties, venues…", eyebrow="Out this week", noun="events"),
}


def profiles_for(hubs):
    """{slug: PROFILES entry} in the shape comedy_hub's own entries have, for seo.HUBS."""
    out = {}
    for slug, s in SPECS.items():
        hub = hubs[slug]
        noun, unit, place = s.get("noun", "events"), s.get("unit", "events"), s.get("place", "venue")
        out[slug] = {
            "h1": escape(hub["title"]), "sub": hub["subtitle"], "noun": noun, "unit": unit, "place": place,
            "styles": s["styles"], "style_of": s["style_of"], "style_title": s["style_title"],
            "eyebrow": escape(s["eyebrow"]), "feat_label": "featured", "big_rooms": s.get("rooms"), "big_tag": "",
            "feat_price": None, "feat_skip_style": None, "feat_prefer_image": True, "feat_fill": 12, "feat_min": 3,
            "feat_window": 1 if hub.get("time") == "today" else 21,
            "search_ph": s["search"], "venue_title": "Venue", "map_title": "Map",
            "mob": f"Filter {noun}", "fallback_venue": "New York City", "more": "More events",
            "disclaimer": "Times and prices can change. Check with the venue before you go.",
            "free_lbl": f"Free {noun} only", "soldout_lbl": "Hide sold-out",
            "guide": True, "time": hub.get("time"), "one_area": bool(hub.get("city")), "one_price": bool(hub.get("free")),
        }
    return out


def css(slug):
    s = SPECS[slug]
    r, g, b = (int(s["accent"][i:i + 2], 16) for i in (1, 3, 5))
    return (f"body.comedy-hub.ch-{slug} {{ --c-red:{s['accent']}; --c-red-hover:color-mix(in srgb, {s['accent']} 85%, #000); "
            f"--c-accent-rgb:{r},{g},{b}; }}\n"
            f".ch-{slug} .ch-hero {{ background:radial-gradient(ellipse 70% 90% at 50% 0%, rgba({s['glow']},0.32) 0%, "
            f"rgba({s['glow']},0.08) 50%, #0c0e14 100%); }}\n")


# Every guide by topic: the More menu on each subpage. (slug, label)
GUIDE_GROUPS = (
    ("When & where", (("today", "Today"), ("this-weekend", "This weekend"), ("free-this-weekend", "Free this weekend"), ("free", "Free events"),
                      ("neighborhoods", "Neighborhoods"), ("venues", "Venues"))),
    ("Boroughs", (("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("brooklyn-events-tonight", "Brooklyn tonight"), ("queens", "Queens"),
                  ("bronx", "The Bronx"), ("staten-island", "Staten Island"))),
    ("Music", (("music", "Live music"), ("rock", "Rock & indie"), ("folk", "Folk, country & Irish"), ("jazz", "Jazz & blues"), ("classical", "Classical & opera"), ("metal", "Metal & punk"), ("goth", "Goth & darkwave"),
               ("latin", "Latin nights"), ("dance-parties", "Dance parties"), ("edm", "EDM, house & techno"),
               ("bollywood", "Bollywood & desi"), ("afrobeats", "Afrobeats & amapiano"))),
    ("Going out", (("comedy", "Comedy"), ("theater", "Theater"), ("karaoke", "Karaoke & open mics"), ("trivia", "Trivia nights"), ("board-games", "Games"),
                   ("dance", "Social dance"), ("lgbtq", "LGBTQ+"), ("food-drink", "Food & drink"), ("michelin", "Michelin & iconic eats"))),
    ("Arts & ideas", (("exhibitions", "Exhibitions"), ("free-museum-days", "Free museum days"), ("art", "Art events"), ("film", "Film"), ("books", "Books & poetry"),
                      ("talks", "Talks & lectures"), ("tech", "Tech & startups"))),
    ("Active & hands-on", (("fitness", "Fitness"), ("classes", "Classes"), ("run-clubs", "Run clubs"), ("outdoors", "Outdoors"), ("crafts", "Crafts & workshops"),
                           ("markets-festivals", "Markets & festivals"), ("kids-family", "Kids & family"), ("summer-camps", "Summer camps"))),
)
LABELS = {slug: label for _g, items in GUIDE_GROUPS for slug, label in items}
LABELS.update({"highlights": "Highlights", "things-to-do": "Visitor's guide", "holiday": "Holiday events"})

# "Keep exploring" at the end of each guide: the closest guides first.
RELATED = {
    "venues": ("neighborhoods", "music", "comedy", "theater", "jazz", "exhibitions"),
    "neighborhoods": ("venues", "manhattan", "brooklyn", "queens", "bronx", "staten-island"),
    "today": ("this-weekend", "brooklyn-events-tonight", "highlights", "comedy", "music", "free"),
    "brooklyn-events-tonight": ("brooklyn", "today", "dance-parties", "comedy", "music", "this-weekend"),
    "this-weekend": ("free-this-weekend", "highlights", "music", "markets-festivals", "kids-family", "exhibitions"),
    "free-this-weekend": ("this-weekend", "free", "free-museum-days", "markets-festivals", "outdoors", "kids-family"),
    "free": ("free-this-weekend", "free-museum-days", "talks", "run-clubs", "trivia", "kids-family"),
    "music": ("rock", "jazz", "folk", "latin", "classical", "metal"),
    "rock": ("metal", "music", "folk", "goth", "brooklyn-events-tonight", "this-weekend"),
    "folk": ("music", "rock", "jazz", "dance", "karaoke", "this-weekend"),
    "jazz": ("music", "latin", "classical", "folk", "food-drink", "today"),
    "classical": ("music", "jazz", "theater", "free", "talks", "highlights"),
    "metal": ("goth", "rock", "dance-parties", "brooklyn-events-tonight", "comedy", "this-weekend"),
    "goth": ("metal", "dance-parties", "music", "lgbtq", "brooklyn-events-tonight", "this-weekend"),
    "latin": ("dance", "music", "dance-parties", "jazz", "lgbtq", "this-weekend"),
    "dance-parties": ("edm", "latin", "bollywood", "afrobeats", "dance", "lgbtq"),
    "edm": ("dance-parties", "latin", "afrobeats", "goth", "music", "this-weekend"),
    "bollywood": ("dance-parties", "afrobeats", "latin", "dance", "music", "this-weekend"),
    "afrobeats": ("dance-parties", "latin", "edm", "bollywood", "music", "this-weekend"),
    "comedy": ("karaoke", "theater", "trivia", "lgbtq", "today", "this-weekend"),
    "theater": ("comedy", "classical", "lgbtq", "film", "highlights", "this-weekend"),
    "film": ("theater", "talks", "exhibitions", "free", "books", "this-weekend"),
    "karaoke": ("comedy", "trivia", "books", "music", "board-games", "lgbtq"),
    "trivia": ("board-games", "karaoke", "comedy", "free", "food-drink", "today"),
    "board-games": ("trivia", "karaoke", "crafts", "comedy", "tech", "free"),
    "dance": ("dance-parties", "latin", "fitness", "music", "lgbtq", "this-weekend"),
    "lgbtq": ("dance-parties", "comedy", "theater", "karaoke", "dance", "this-weekend"),
    "food-drink": ("michelin", "markets-festivals", "crafts", "trivia", "jazz", "this-weekend"),
    "michelin": ("food-drink", "neighborhoods", "markets-festivals", "jazz", "this-weekend", "highlights"),
    "art": ("exhibitions", "free-museum-days", "talks", "crafts", "film", "free"),
    "books": ("talks", "karaoke", "art", "film", "free", "crafts"),
    "talks": ("books", "art", "tech", "exhibitions", "free", "classical"),
    "tech": ("talks", "board-games", "free", "books", "this-weekend", "today"),
    "crafts": ("art", "food-drink", "markets-festivals", "books", "board-games", "kids-family"),
    "fitness": ("classes", "run-clubs", "outdoors", "dance", "free", "this-weekend", "kids-family"),
    "classes": ("fitness", "run-clubs", "dance", "latin", "crafts", "this-weekend"),
    "run-clubs": ("fitness", "outdoors", "free", "this-weekend", "trivia", "dance"),
    "outdoors": ("run-clubs", "fitness", "free", "kids-family", "markets-festivals", "this-weekend"),
    "markets-festivals": ("food-drink", "crafts", "free", "kids-family", "this-weekend", "outdoors"),
    "kids-family": ("free-museum-days", "summer-camps", "markets-festivals", "outdoors", "free-this-weekend", "crafts"),
    "summer-camps": ("kids-family", "free-museum-days", "outdoors", "crafts", "free", "markets-festivals"),
    "holiday": ("markets-festivals", "theater", "classical", "kids-family", "highlights", "this-weekend"),
    "highlights": ("this-weekend", "music", "theater", "comedy", "exhibitions", "free"),
    "manhattan": ("this-weekend", "theater", "jazz", "comedy", "exhibitions", "free"),
    "brooklyn": ("brooklyn-events-tonight", "this-weekend", "music", "dance-parties", "comedy", "free"),
    "queens": ("this-weekend", "latin", "markets-festivals", "kids-family", "exhibitions", "free"),
    "bronx": ("this-weekend", "latin", "outdoors", "kids-family", "free", "free-museum-days"),
    "staten-island": ("this-weekend", "outdoors", "kids-family", "theater", "free", "markets-festivals"),
}
_BLURBS = {
    "today": "Everything on today and tonight", "this-weekend": "Friday to Sunday, all five boroughs", "free-this-weekend": "No ticket needed",
    "free": "Concerts, talks, parks and more", "manhattan": "From the Village to Harlem", "brooklyn": "The next seven days", "brooklyn-events-tonight": "Shows and parties tonight",
    "queens": "Astoria to the Rockaways", "bronx": "Parks, concerts and culture", "staten-island": "Snug Harbor and beyond",
    "music": "Concerts at rooms big and small", "rock": "Club gigs and arena tours", "folk": "Bluegrass, songwriters, sessions", "jazz": "Tonight's sets, club by club", "classical": "Orchestras, recitals and opera", "metal": "Metal, punk and hardcore",
    "goth": "Darkwave, industrial, post-punk", "latin": "Reggaeton, salsa, cumbia", "dance-parties": "Every club night, on a map", "edm": "Raves, club nights and DJ sets",
    "bollywood": "Desi parties and bhangra nights", "afrobeats": "Afrobeats, amapiano, day parties", "comedy": "Stand-up, improv and open mics",
    "theater": "Broadway, off-Broadway and deals", "karaoke": "Karaoke, open mics, poetry", "trivia": "Bar trivia every night", "board-games": "Board games, chess, tabletop",
    "dance": "Salsa, swing, tango socials", "lgbtq": "Drag, parties and community", "food-drink": "Tastings, classes and dinners", "michelin": "Bib Gourmands, starred spots & icons", "exhibitions": "Every show on view now",
    "free-museum-days": "Which museums are free, and when", "art": "Openings, tours and talks", "film": "Showtimes and special screenings", "books": "Readings and author talks",
    "talks": "Lectures, panels and debates", "tech": "Meetups, demos and hackathons", "fitness": "Yoga, runs and workouts", "classes": "Dance, yoga, cycling and more", "run-clubs": "Group runs and races",
    "outdoors": "Hikes, birding and kayaking", "crafts": "Pottery, knitting, printmaking", "markets-festivals": "Fleas, greenmarkets and fairs", "kids-family": "Storytimes, shows and museum days",
    "summer-camps": "Ages, prices and sign-up dates", "highlights": "Our picks for every day",
    "venues": "What's next at each place", "neighborhoods": "This week, area by area",
}
_ICONS = {"today": "moon", "this-weekend": "calendar", "free-this-weekend": "ticket", "free": "spark", "manhattan": "museum", "brooklyn": "wave", "brooklyn-events-tonight": "moon", "queens": "pin",
          "bronx": "museum", "staten-island": "wave", "music": "music", "rock": "music", "folk": "music", "jazz": "music", "classical": "music", "metal": "music", "goth": "music", "latin": "music", "dance-parties": "music", "edm": "music", "bollywood": "people", "afrobeats": "spark", "comedy": "mic", "theater": "ticket",
          "karaoke": "mic", "trivia": "dice", "board-games": "dice", "dance": "people", "lgbtq": "people", "food-drink": "glass", "michelin": "star", "exhibitions": "palette", "free-museum-days": "museum", "art": "palette", "film": "film",
          "books": "book", "talks": "people", "tech": "laptop", "fitness": "ball", "classes": "ball", "run-clubs": "ball", "outdoors": "tree", "crafts": "palette", "markets-festivals": "bag", "kids-family": "balloon",
          "summer-camps": "tree", "highlights": "star", "venues": "ticket", "neighborhoods": "pin"}


def related_html(slug, prefix="../", hoods=()):
    """The "Keep exploring" cards; a borough page also lists its neighbourhoods (hoods: [(slug, name, count)])."""
    picks = [s for s in RELATED.get(slug, RELATED["today"]) if s != slug]
    cards = "".join(
        f'<a href="{prefix}{s}/" class="hub-guide-card">{line_icons.tag(_ICONS.get(s, "pin"), "hub-guide-card-icon")}'
        f'<span class="hub-guide-card-info"><strong>{escape(LABELS.get(s, s))}</strong><span>{escape(_BLURBS.get(s, ""))}</span></span></a>'
        for s in picks)
    areas = ""
    if hoods:
        areas = ('<h2>Neighborhoods</h2><p class="hub-hoods">' + "".join(
            f'<a href="{prefix}neighborhoods/{s}/">{escape(name)} <span>{n:,}</span></a>' for s, name, n in hoods) + "</p>")
    return (f'<nav class="hub-more-guides" aria-label="Keep exploring">{areas}<h2>Keep exploring</h2>'
            f'<div class="hub-more-guides-grid">{cards}</div></nav>')


# The Neighborhoods menu in the top bar: the areas people look for, by borough. They're on every page, so the list is
# fixed (a page that changes is uploaded again); opening the menu adds the rest from neighborhoods/menu.json (follow_pages.py).
HOOD_MENU = (
    ("Manhattan", (("east-village", "East Village"), ("lower-east-side", "Lower East Side"), ("west-village", "West Village"), ("greenwich-village", "Greenwich Village"),
                   ("chelsea-hudson-yards", "Chelsea & Hudson Yards"), ("hells-kitchen", "Hell's Kitchen"), ("midtown-times-square", "Midtown & Times Square"),
                   ("midtown-south-flatiron-union-square", "Flatiron & Union Square"), ("gramercy", "Gramercy"), ("soho-little-italy-hudson-square", "SoHo & Little Italy"),
                   ("tribeca-civic-center", "Tribeca"), ("chinatown-two-bridges", "Chinatown"), ("financial-district-battery-park-city", "Financial District"),
                   ("upper-west-side", "Upper West Side"), ("upper-east-side-carnegie-hill", "Upper East Side"), ("harlem", "Harlem"), ("washington-heights", "Washington Heights"))),
    ("Brooklyn", (("williamsburg", "Williamsburg"), ("east-williamsburg", "East Williamsburg"), ("bushwick", "Bushwick"), ("greenpoint", "Greenpoint"),
                  ("bedford-stuyvesant", "Bed-Stuy"), ("crown-heights", "Crown Heights"), ("prospect-heights", "Prospect Heights"), ("park-slope", "Park Slope"),
                  ("carroll-gardens-cobble-hill-gowanus-red-hook", "Gowanus, Cobble Hill & Red Hook"), ("downtown-brooklyn-dumbo-boerum-hill", "Downtown Brooklyn & Dumbo"),
                  ("fort-greene", "Fort Greene"), ("brooklyn-heights", "Brooklyn Heights"), ("sunset-park", "Sunset Park"))),
    ("Queens", (("astoria", "Astoria"), ("long-island-city-hunters-point", "Long Island City"), ("ridgewood", "Ridgewood"), ("jackson-heights", "Jackson Heights"),
                ("sunnyside", "Sunnyside"), ("elmhurst", "Elmhurst"), ("flushing-willets-point", "Flushing"), ("forest-hills", "Forest Hills"))),
    ("The Bronx", (("mott-haven-port-morris", "Mott Haven"), ("belmont", "Belmont & Arthur Ave"), ("riverdale-spuyten-duyvil", "Riverdale"), ("kingsbridge-marble-hill", "Kingsbridge"))),
    ("Staten Island", (("st-george-new-brighton", "St. George"), ("snug-harbor", "Snug Harbor"))),
)


def neighborhoods_link_html(prefix="../", active=False, where="bar"):
    """Neighborhoods, which opens its menu (MENU_JS). It's a link like the ones around it, so it always looks like them, and without
    script it goes to the neighborhoods page. where: "bar", or "strip" for the end of the links that scroll sideways on a phone."""
    cls = "hood-menu-btn" + (" in-strip" if where == "strip" else "") + (" active" if active else "")
    here = ' aria-current="page"' if active else ""
    return f'<a href="{prefix}neighborhoods/" class="{cls}" data-hood-menu aria-haspopup="true"{here}>Neighborhoods<span aria-hidden="true">&nbsp;▾</span></a>'


def my_feed_link_html(prefix="../", active=False):
    """My Feed (follow_pages.py), second in the bar."""
    from follow_pages import NAME, SLUG
    here = ' class="nav-hi active" aria-current="page"' if active else ' class="nav-hi"'
    return f'<a href="{prefix}{SLUG}/"{here}>{NAME}</a>'


def new_years_link_html(prefix="../", active=False, today=None):
    """New Year's Eve (new_years.py), after My Feed while it's in season."""
    if not _new_years_on(today):
        return ""
    here = ' class="nav-hi nav-nye active" aria-current="page"' if active else ' class="nav-hi nav-nye"'
    return f'<a href="{prefix}new-years-eve/"{here}>New Year\'s Eve</a>'


def _new_years_on(today=None):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import new_years
    return new_years.in_season(today or datetime.now(ZoneInfo("America/New_York")).date())


# Opens the Neighborhoods menu from its links. A press outside an open menu closes it before the click arrives, so a click on
# the link while it's open leaves it closed.
MENU_JS = """<script>
(function () {
  var was = false;
  function link(e) { return e.target.closest && e.target.closest('[data-hood-menu]'); }
  document.addEventListener('pointerdown', function (e) { was = !!link(e) && document.getElementById('hood-menu').matches(':popover-open'); }, true);
  document.addEventListener('click', function (e) {
    var menu = document.getElementById('hood-menu');
    if (!link(e) || !menu.showPopover || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault(); if (!was) menu.showPopover(); was = false;
  });
})();
</script>"""


def neighborhoods_menu_html(prefix="../"):
    groups = "".join(
        f'<section data-boro="{escape(title)}"><h3>{escape(title)}</h3><ul>' + "".join(
            f'<li><a href="{prefix}neighborhoods/{s}/">{escape(label)}</a></li>' for s, label in items) + "</ul></section>"
        for title, items in HOOD_MENU)
    return ('<div class="hub-more-panel hood-menu" id="hood-menu" popover><p class="hub-more-head"><strong>Neighborhoods</strong>'
            '<button type="button" popovertarget="hood-menu" popovertargetaction="hide" aria-label="Close">✕</button></p>'
            f'<p class="hood-menu-top"><a href="{prefix}neighborhoods/">See them on a map</a><a href="{prefix}neighborhoods/mix/">Combine a few</a></p>'
            f'<div class="hood-menu-list">{groups}</div></div>')


def more_menu_html(prefix="../", active=None):
    """The More button, its panel and the Neighborhoods menu (native popovers, so they open above the scrolling bar without script)."""
    from follow_pages import NAME, SLUG

    def item(slug, label):
        opens = slug == "neighborhoods"   # its menu, like the link in the bar
        return (f'<li><a href="{prefix}{slug}/"{" data-hood-menu" if opens else ""}{" aria-current=page" if slug == active else ""}>{escape(label)}'
                f'{"&nbsp;▾" if opens else ""}</a></li>')

    groups = "".join(
        f'<section><h3>{escape(title)}</h3><ul>' + "".join(item(s, label) for s, label in items) + "</ul></section>"
        for title, items in ((t, (((SLUG, NAME),) + ((("new-years-eve", "New Year's Eve"),) if _new_years_on() else ()) if i == 0 else ()) + tuple(items)) for i, (t, items) in enumerate(GUIDE_GROUPS)))
    return ('<button type="button" class="hub-more-btn" popovertarget="hub-more" aria-haspopup="true">More<span aria-hidden="true"> ▾</span></button>'
            f'<div class="hub-more-panel" id="hub-more" popover><p class="hub-more-head"><strong>All guides</strong>'
            '<button type="button" popovertarget="hub-more" popovertargetaction="hide" aria-label="Close">✕</button></p>'
            f'<div class="hub-more-grid">{groups}</div></div>{neighborhoods_menu_html(prefix)}{MENU_JS}')
