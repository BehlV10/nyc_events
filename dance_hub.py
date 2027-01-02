"""/dance-parties/: every dance party on the calendar, any genre, on one page. It replaced /edm/, which only took
techno, house and DJ nights.

What a dancer needs that the shared guide layout (comedy_hub.py) doesn't show:
  - start and end times, grouped by the night a party belongs to (12:30 AM Saturday is Friday night)
  - parties still going at 6 AM say so in the list, and have a filter
  - Near me and Drop a pin: each night closest first
  - genre, age limit, price, promoter, and a venue's own rule about phones with a link to where it says so
  - the whole month at a glance, and a map of the nights the list is showing
Phones (900px and down) get the same page with less in the way: tonight first, NIGHT_CAP parties a night until asked for
the rest, the dates and a Filters button that stay at the top, and the filters themselves in a sheet. Near me and Drop a
pin change the order, not what is listed, so there they are the list's sort row, and buttons on the map.

is_dance_party(e) decides what is on the page; party(e) reads the details; render_body() draws it for
seo.render_hub_page. Everything shown comes from the listing itself or from PHONE_RULES, which are the venues' own
published rules (checked by hand, with the date).
"""
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from html import escape

import base_map
import comedy_hub
import edm_hub
import event_panel
import follow_pages
from scrapers import EASTERN
import near_words

SLUG = "dance-parties"
CARD_LIMIT = 4000          # the whole five-week calendar
FIRST_NIGHTS, FIRST_MAX = 2, 160   # what the HTML itself carries; the rest is DATA_FILE
NIGHT_CAP = 30             # phones: rows a night before "Show all" (the script has the same number)
DATA_FILE, PANEL_FILE, MAP_FILE = "parties.json", "panel.js", "map.js"
NIGHT_ENDS = 5             # a start before 5 AM belongs to the night before
MORNING = 6                # "still going in the morning": running at 6 AM

# --- What the venues themselves say about phones -------------------------------------------------------------
# (venue pattern, short label, the rule in our words, where the venue says it, date checked, age limit there or None)
# Only a venue's own page counts; a news story or a directory isn't enough.
PHONE_RULES = (
    (r"\bnowadays\b", "No phones on the floor", "No phones or photos on or around the dance floor; step away to use one.",
     "https://nowadays.nyc/safer-space/", "2026-12-22", None),
    (r"\bhouse of yes\b", "No phones on the floor", "Phones stay away while you're on the dance floor. Photos are fine on the patio and in the front room.",
     "https://www.houseofyes.org/nophones", "2026-12-22", None),
    (r"^signal\b(?! (?:hill|theat))", "No phones on the floor", "No phones on the dance floor.",
     "https://www.signalnyc.club/house-rules", "2026-12-22", None),
    (r"\bh0l0\b", "No photos or video", "No photos or video anywhere in the club.", "https://h0l0.nyc/code", "2026-12-22", 21),
    (r"^silo\b", "No phones on the floor", "No phones or photos on or around the dance floor; step to the bar to use one.",
     "https://www.silobrooklyn.com/policies", "2026-12-22", None),
    (r"^basement\b(?!.*\b(?:church|library|bookstore|comedy)\b)", "No photos or video",
     "No photos, video or smart glasses, and no phones on the dance floor. Your camera gets a sticker at the door.",
     "https://basementny.net/house-rules", "2026-12-22", 21),
    (r"^refuge\b", "No photos on the floor", "No photos or video on the dance floor.", "https://refuge.nyc/", "2026-12-22", 21),
)
_PHONE_RX = [re.compile(r[0], re.I) for r in PHONE_RULES]


def phone_rule(venue):
    """Index into PHONE_RULES for a venue name, or None."""
    v = (venue or "").strip()
    return next((i for i, rx in enumerate(_PHONE_RX) if rx.search(v)), None)


# --- Genres --------------------------------------------------------------------------------------------------
# (key, label, pattern). A party can have several. Read from the genres the source gives (RA), then the title and text.
GENRES = (
    ("house", "House", r"\b(?:(?:deep|tech|afro|acid|soulful|organic|progressive|prog|disco|chicago|latin|funky|jackin'?|melodic|minimal|micro|piano|classic|bass|g)[- ]?house|house (?:music|set|dj|classics|party series|(?:&|and|,|/) (?:techno|disco|garage|tech))|(?:techno|disco|garage)(?:,? (?:&|and) |, |/)house|minimal / deep tech|deep tech|house)\b"),
    ("techno", "Techno", r"\b(?:techno|ebm|industrial|hardgroove|hard ?dance|hard techno|gabber|hardcore techno)\b"),
    ("disco", "Disco & funk", r"\b(?:disco|italo|boogie|funk|motown|soul (?:night|party|45s)|nu[- ]?disco|studio 54)\b"),
    ("bass", "Bass, D&B & garage", r"\b(?:drum ?(?:&|and|n|'n'?) ?bass|dnb|d&b|d'n'b|dubstep|riddim|breakbeats?|breaks|jungle|bass music|uk garage|ukg|2-step|speed garage|footwork|juke|bassline|halftime|trap edm|hybrid trap)\b"),
    ("edm", "EDM & trance", r"\b(?:edm|trance|big room|hardstyle|electro house|future rave|psytrance|psy|eurodance|happy hardcore|festival (?:house|trap)|mainstage)\b"),
    ("electronic", "Electronic, other styles", r"\b(?:electronica|electro|ambient|idm|breakcore|balearic|minimal|acid)\b"),
    ("latin", "Reggaeton & Latin", r"\b(?:reggaet[oó]n\w*|perreo|dembow|neoperreo|latin\w*|cumbia\w*|guaracha|merengue|baile funk|funk carioca|brazilian|samba|colombian\w?|venezuela\w*|dominican\w*|bad bunny|rumbat[oó]n|vallenato|mexican\w?|corridos?)\b"),
    ("afro", "Afrobeats & amapiano", r"\b(?:afro ?(?:beats?|pop|fusion|swing|tech)|amapiano|gqom|kuduro|azonto|naija|3-step)\b"),
    ("caribbean", "Soca, dancehall & reggae", r"\b(?:soca|dancehall|reggae|kompa|konpa|zouk|bashment|caribbean|calypso|fete|jouvert|j'ouvert|dub)\b"),
    ("hiphop", "Hip-hop & R&B", r"\b(?:hip[- ]?hop|r ?(?:&|'?n'?) ?b|rnb|rap|trap|drill|new jack swing|jersey club|baltimore club|ghettotech)\b"),
    ("bollywood", "Bollywood & desi", r"\b(?:bollywood|tollywood|bhangra|desi|punjabi|tamil|telugu|garba|masala)\b"),
    ("kpop", "K-pop, J-pop & city pop", r"\b(?:k-?pop|j-?pop|city ?pop|c-?pop|mandopop|anime|shibuya)\b"),
    ("arabic", "Arabic & Middle Eastern", r"\b(?:arabic|arab|habibi|dabke|persian|levantine)\b"),
    ("pop", "Pop, 2000s & themes", r"\b(?:pop (?:night|party|hits|dance|punk party)|(?:19)?[789]0'?s|(?:20)?[01]0'?s|2010s|y2k|throwbacks?|top 40|millennial|taylor(?:'s| swift)?|gaga|beyonc[eé]|madonna|britney|charli|brat|one direction|1d|abba|glee|broadway rave|disney|decades?|club 90s|singalong rave)\b"),
    ("emo", "Emo, indie & rock", r"\b(?:emo|pop[- ]?punk|indie (?:sleaze|dance|night|disco)|new wave|post[- ]?punk|britpop|rock ?(?:&|n|and|'n') ?roll dance|shoegaze dj|metal night)\b"),
    ("goth", "Goth & darkwave", r"\b(?:goth\w*|dark ?wave|cold ?wave|synthicide|dark disco|minimal wave)\b"),
    ("social", "Salsa, swing & line dance", r"\b(?:salsa|bachata|kizomba|swing danc\w*|lindy|line danc\w*|two[- ]?step\w*|country (?:swing|dance|night)|honky[- ]?tonk|contra danc\w*|tango|milonga|ballroom|hustle)\b"),
)
_GENRES = [(k, lbl, re.compile(rx, re.I)) for k, lbl, rx in GENRES]
GENRE_KEYS = [k for k, _l, _r in GENRES]
OLD_GENRES = {"asian": ("bollywood", "kpop")}   # filters that were split: shared links keep working
ELECTRONIC = ("house", "techno", "bass", "edm", "electronic")

# Pages of one scene each, drawn by the same code: /edm/ and so on. /latin/ and /goth/ are guides of their own.
SCENES = {
    "edm": {"label": "EDM, house & techno", "genres": ELECTRONIC, "h1": "NYC EDM, House & Techno Parties",
            "sub": "Raves, club nights and DJ sets: house, techno, trance, drum & bass and the rest of electronic music, on one list and one map."},
    "bollywood": {"label": "Bollywood & desi", "genres": ("bollywood",), "h1": "NYC Bollywood & Desi Parties",
                  "sub": "Bollywood nights, bhangra and desi parties in the five boroughs, on one list and one map."},
    "afrobeats": {"label": "Afrobeats & amapiano", "genres": ("afro",), "h1": "NYC Afrobeats & Amapiano Parties",
                  "sub": "Afrobeats, amapiano and afro-fusion nights and day parties in the five boroughs, on one list and one map."},
}


def _load_djs():
    """[(pattern, genre keys)] from dj_genres.json: DJs and weekly nights whose music we know, for listings that name only them."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dj_genres.json")
    try:
        with open(path, encoding="utf-8") as f:
            groups = json.load(f)["genres"]
    except (OSError, ValueError, KeyError):
        return []
    return [(re.compile(r"(?i)(?<!\w)(?:" + "|".join(re.escape(comedy_hub._fold(n)) for n in names) + r")(?!\w)"), key)
            for key, names in groups.items() if names]


_DJS = _load_djs()
_NOT_HOUSE = re.compile(r"(?i)\b(?:house of (?:yes|\w+)|(?:open|opera|play|mai|full|coffee|town|ware|court|brick|\w+'s) ?house|house (?:party|show|band|rules|lights)|haus)\b")
_NOT_GENRE = re.compile(r"(?i)\b(?:brooklyn (?:bass|industrial)|industrial (?:building|space|park)|soul summit|jungle (?:bird|room)|rap(?:id|ture)|la (?:latina)|dub(?:lin| step)|pop[- ]?ups?)\b")


def genres_of(e):
    """Genre keys, the source's own genres first. [] when nothing says."""
    own = e.get("genres") or []
    own = " / ".join(own) if isinstance(own, (list, tuple)) else str(own)
    title = e.get("name") or ""
    text = f"{title} . {(e.get('description') or e.get('about') or '')[:500]}"
    text = _NOT_GENRE.sub(" ", _NOT_HOUSE.sub(" ", text))
    out = [k for k, _l, rx in _GENRES if own and rx.search(own)]
    head = _NOT_GENRE.sub(" ", _NOT_HOUSE.sub(" ", title))
    for src in (head, text):
        out += [k for k, _l, rx in _GENRES if k not in out and rx.search(src)]
    if "disco" in out and "techno" not in out and "latin" in out and not re.search(r"(?i)disco|boogie", own + head):
        out.remove("disco")   # "baile funk"
    folded = comedy_hub._fold(title)
    out += [k for rx, k in _DJS if k not in out and rx.search(folded)]
    if "electronic" in out and any(k in out for k in ("house", "techno", "bass", "edm")):
        out.remove("electronic")   # the page names the style itself
    elif e.get("genre") == "electronic" and not out:
        out.append("electronic")
    return out[:4]


def in_scene(e, slug):
    """Whether a dance party belongs on one of the SCENES pages."""
    return any(g in SCENES[slug]["genres"] for g in genres_of(e))


# --- Which listings are dance parties ------------------------------------------------------------------------
_CATS = ("clubbing", "party", "cruises", "music", "dance", "community", "lgbtq", "other", "food", "comedy", "theater")
# Words that make a listing in those categories a dance party, whatever the feed filed it under
_PARTY_TITLE = re.compile(
    r"(?i)\b(?:dance ?part(?:y|ies)|danc(?:e|ing) (?:night|social|floor|marathon)|dancefloor|tea dance|day ?(?:party|disco|rave)|after ?(?:party|hours)|silent disco|"
    r"disco\b|rave\b|ravers?\b|club night|warehouse party|boat party|yacht party|rooftop party|latin party|block party dj|"
    r"emo night|k-?pop (?:x|club|night|party|dance|vs|rave)|kpop|j-?pop|bollywood|bhangra|desi (?:night|party)|reggaeton|perreo|dembow|soca|dancehall|"
    r"afro ?beats?|amapiano|kompa|reggae (?:night|sundays?|party|rewind)|techno|house music|deep house|tech house|afro house|drum (?:&|and|n) bass|dubstep|"
    r"dj (?:set|night|party|battle|sets)|djs\b|b2b|all night long|open to close|open decks|(?:19)?[789]0'?s (?:night|party|dance|vs)|y2k|2000'?s (?:night|party)|throwback (?:night|party)|"
    r"line danc\w+|salsa (?:social|party|night|sundays?|sunday|saturdays?|thursday|craze)|bachata (?:social|party|night|sundays?)|"
    r"swing danc\w+ (?:social|party|night)|social danc\w+|noche (?:latina|buena)|fiesta|holiday rave|worship night|gleeboot|apr[eè]s[- ]ski party|club shelter|shelter: a trip)\b")
_DJ_TITLE = re.compile(r"(?i)\b(?:dj|djs|b2b)\b")
# Rooms that only ever run dance nights: whatever is on there late is one
_PURE_CLUBS = re.compile(r"(?i)house of yes|\blisten\b|le bain|\bbasement\b(?!.*(?:church|theat))|\bsignal\b|nowadays|\brefuge\b|\bh0l0\b|\bsilo\b|marquee|\bpacha\b|\bnebula\b|"
                         r"spinnaverse|bossa nova civic|good room|green room nyc|99 scott|mood ring|jupiter disco|paragon|tba - ")
# Never a dance party, even in a nightlife category
_NOT_A_PARTY = re.compile(
    r"(?i)\b(?:open mic|comedy|stand-?up|podcast|karaoke|queeraoke|drink (?:&|and) draw|trivia|bingo|board games?|book club|story ?time|puppet|lego|class(?:es)?|lessons?|workshop|practica|practice|"
    r"bootcamp|course|level [1-9]|beginners? (?:salsa|bachata|class)|choreo\w*|audition|training|speed[- ]?dating|singles|"
    r"(?:bar|pub|club|santa|sweater|holiday) ?crawl|crawl|tasting|paint (?:&|and|n)? ?(?:sip|vibe)|sip (?:&|and) paint|pottery|volunteers?|clothing swap|"
    r"watch party|screening|film|movie|bake off|dinner cruise|lunch cruise|brunch cruise|sightseeing|walk(?:ing)? tour|tour of|networking|mixer|"
    r"laser spectacular|tribute|release party at b&n|midnight release|at the piano|piano bar|cabaret|burlesque|drag (?:brunch|bingo|race)|jazz (?:night|trio|quartet|jam|brunch)|blues jam|acoustic|"
    r"singer[- ]songwriter|poetry|yoga|pilates|zumba|fitness|masala bhangra|members welcome|peer mentor|parking|gift card|pass(?:es)? (?:only|sale)|kids|toddlers?|family|"
    r"children'?s|all[- ]ages family|noon year|roller ?skat\w+|skat(?:e|ing) (?:night|party|session)|ice skat\w+|pool league|game night|chess|mahjong)\b")
_KIDS_TEXT = re.compile(r"(?i)\b(?:kids?'? movies?|(?:your|the) little ones|bring (?:the|your) (?:kids|children)|face painting)\b")
_KID_VENUES = re.compile(r"(?i)\b(?:children'?s museum|library|school|elementary|p\.?s\.? ?\d+|ymca|neighborhood house|playground|recreation center|rec center|senior center)\b")
_BOAT_TOUR = re.compile(r"(?i)\b(?:cocoa|carols?|skyline|sightseeing|dinner|buffet|lunch|brunch cruise|statue|harbor lights|lights cruise|schooner|sail(?:ing)?|champagne cruise|jazz cruise|viewing party|(?:tv|movie|game|fight|ufc|super bowl) (?:viewing|watch))\b")
_SEATED_ROOMS = re.compile(r"(?i)\b(?:dizzy'?s|birdland|blue note|smoke jazz|village vanguard|smalls|mezzrow|54 below|joe'?s pub|city winery|cafe wha|carnegie|lincoln center|pizzeria)\b")
_CLUBS = re.compile(r"(?i)" + "|".join(re.escape(v) for v in sorted(set(edm_hub._EDM_VENUES) | {
    "refuge", "house of yes", "starr bar", "elsewhere", "onyx room", "nebula", "pacha", "99 scott", "listen brooklyn", "keybar", "green room", "outer heaven", "somewhere nowhere",
    "friends and lovers", "3 dollar bill", "the q", "webster hall", "terminal 5", "mansion", "artspace", "unveiled", "silo", "marquee", "tba", "xanadu",
    "purgatory", "sleepwalk", "moondog", "slate", "phd", "harbor nyc", "magic hour", "copacabana", "deluxx fluxx", "berlin", "hart bar", "baby's all right",
    "metropolitan", "the monster", "club cumming", "red eye", "talon", "9 bob", "crown hill", "ornate", "mai house", "s.o.b", "sob's", "le poisson rouge"}, key=len, reverse=True)))
_DANCE_TEXT = re.compile(r"(?i)\b(?:djs?|dance ?floor|danc(?:e|ing)|nightclub|club night|rave|reggaeton|perreo|afrobeats?|amapiano|dancehall|soca|hip[- ]?hop|house music|techno|disco|bottle service|top 40|turntables?|vinyl set)\b")


# New Year's Eve: a bar, rooftop or hotel party with a DJ or an open bar is a dance party even when its title is only "New Year's Eve at Bar Lola"
_NYE_TITLE = re.compile(r"(?i)\bnye\b|\bnye ?\d\d|n\.y\.e|new year[’']?s?\b")
_NYE_PARTY = re.compile(r"(?i)\b(?:party|parties|bash|gala|ball(?! drop)|celebration|soir[ée]e|masquerade|open bar|rooftop|lounge|takeover|countdown|function|djs?|dance)\b")
_NYE_PLAIN = re.compile(r"(?i)^\W*(?:the )?(?:nye|new year[’']?s?(?: eve)?)\W*(?:20\d\d|[’']?\d\d)?\W*(?:nyc)?\W*(?:$|(?:at|@)\s)")
_NYE_OTHER = re.compile(r"(?i)\b(?:dinner|prix fixe|tasting menu|seating|service|mass|vigil|run|race|5k|concert|philharmonic|orchestra|symphony|opera|recital|magic|improv|sketch|"
                        r"fireworks|viewing|cruise|yacht|sail\w*|meditation|sound bath|breathwork|ceremony|retreat|dance class|kids?|noon|early|matinee|sober|swim|plunge|bowling|games?|pianos|alcohol-free|tech|founders|astrology|speed|singles)\b")


# "Party" in the title of an early evening that is about something else
_SOCIAL_PARTY = re.compile(r"(?i)\brelease\b|storytell|founders|\btech\b|\bastrolog|divination|holiday party|chess|birthday|kick ?off|preview|listening|\brace\b|vegan|tantra|bondage|"
                           r"\bkl?i?nk|sweater|anniversary|\bpre[- ]party|loser'?s lounge|\bbook")
_NOT_BY_HOUR = re.compile(r"(?i)\b(?:run|bondage|rope|tantra|birthday|kink)\b")


def _new_years_party(e, title, cat, venue):
    t = e.get("_time")
    if not isinstance(t, datetime) or (t.month, t.day) != (12, 31) or not (t.hour >= 19 or e.get("_time_unknown") or e.get("time_unknown")):
        return False
    if cat in ("comedy", "theater") or _NYE_OTHER.search(title) or _BOAT_TOUR.search(title) or _SEATED_ROOMS.search(venue) or _CONCERT_HALLS.search(venue):
        return False
    text = (e.get("description") or e.get("about") or "")[:600]
    if _KIDS_TEXT.search(text):
        return False
    if not _NYE_TITLE.search(title):
        return cat in ("clubbing", "party")
    if cat == "music":   # a band's New Year's show is a concert
        return bool(not _LIVE_ACT.search(title) and (_NYE_PARTY.search(title) or _NYE_PLAIN.search(title) or _CLUBS.search(venue)) and not re.search(r"(?i)\bw/|\bft\b|feat", title)
                    or _DJ_TITLE.search(f"{title} {text}"))
    return bool(cat in ("clubbing", "party") or _NYE_PARTY.search(title) or _NYE_PLAIN.search(title) or _DANCE_TEXT.search(text))


def is_dance_party(e):
    title = (e.get("name") or "").strip()
    cat = (e.get("category") or "").lower()
    venue = e.get("venue") or e.get("_source_venue") or ""
    if not title or e.get("film_only"):
        return False
    if (cat in _CATS or cat in ("experiences", "art")) and not _NOT_A_PARTY.search(title) and not _KID_VENUES.search(venue) and _new_years_party(e, title, cat, venue):
        return True
    if cat not in _CATS or cat == "music" and e.get("genre") in ("jazz_blues", "folk_trad", "classical") and not _PARTY_TITLE.search(title):
        return False
    strong = bool(_PARTY_TITLE.search(title))
    if _NOT_A_PARTY.search(title) and not (strong and re.search(r"(?i)\b(?:dance ?party|rave|disco|dj)\b", title)
                                           and not re.search(r"(?i)\b(?:class(?:es)?|lessons?|workshop|kids|family|children|toddler|crawl|karaoke|bingo|trivia)\b", title)):
        return False
    if re.search(r"\b(?:v|vs)\.? ", title) and re.search(r"(?i)barclays|madison square|ubs arena|yankee stadium|citi field", venue):
        return False   # a game's theme night
    if _KID_VENUES.search(venue) or edm_hub._EDM_NOT_CLUB_VENUES.search(venue) and not strong:
        return False
    if strong:
        return not _BOAT_TOUR.search(title) and not (_SEATED_ROOMS.search(venue) and not re.search(r"(?i)\bdanc|\bdisco|\brave\b|\bparty\b", title))
    t = e.get("_time")
    late = isinstance(t, datetime) and (t.hour >= 21 or t.hour < NIGHT_ENDS)
    if _PURE_CLUBS.search(venue) and (late or cat == "clubbing" or isinstance(t, datetime) and t.hour >= 19 and cat in ("music", "party", "lgbtq", "community", "dance")):
        return not _BOAT_TOUR.search(title)
    if cat in ("comedy", "theater", "food", "other", "community", "dance", "lgbtq"):
        # these need the title to say so, or a late night whose own words name both a DJ and dancing
        about = (e.get("description") or e.get("about") or "")[:600]
        return bool(late and cat in ("community", "dance", "lgbtq", "other") and _DJ_TITLE.search(about) and re.search(r"(?i)\bdanc(?:e|ing)\b", about)
                    and not _SEATED_ROOMS.search(venue) and not _BOAT_TOUR.search(title) and not _KIDS_TEXT.search(about))
    if _BOAT_TOUR.search(title) or _SEATED_ROOMS.search(venue) or edm_hub._EDM_NOT_A_CLUB_NIGHT.search(title) and not (late and cat == "clubbing" and _CLUBS.search(venue)):
        return False
    if e.get("genre") == "electronic" or _DJ_TITLE.search(title):
        return True
    club = _CLUBS.search(venue) or "resident advisor" in str(e.get("_source_venue") or "").lower()
    if cat == "music":   # club rooms host seated and early shows too: those are concerts
        return bool(late and club)
    text = f"{title} {(e.get('description') or e.get('about') or '')[:600]}"
    if _KIDS_TEXT.search(text):
        return False
    return bool(club or _DANCE_TEXT.search(text) or (late or isinstance(t, datetime) and t.hour >= 20 and re.search(r"(?i)\bparty\b", title) and not _SOCIAL_PARTY.search(title)) and (cat == "clubbing" or re.search(r"(?i)\bparty\b|\bclub\b|\bnightlife\b", title))
                or cat == "party" and isinstance(t, datetime) and (t.hour >= 22 or t.hour < NIGHT_ENDS) and not _NOT_BY_HOUR.search(title))


# --- Dance party or concert ----------------------------------------------------------------------------------
_LIVE_ACT = re.compile(r"(?i)\b(?:band|orchestra|orquesta|trio|quartet|quintet|jazz|live music|(?:record|album|ep) release|recital)\b|\[live\]")
_CONCERT = re.compile(r"(?i)\b(?:concert|tour|live)\b")
_CONCERT_HALLS = re.compile(r"(?i)brooklyn steel|terminal 5|webster hall|brooklyn paramount|bowery ballroom|irving plaza|kings theatre|beacon theatre|radio city|hammerstein|"
                            r"apollo theater|sony hall|le poisson rouge|brooklyn bowl|music hall of williamsburg|warsaw|racket|pier 17|madison square|barclays|ubs arena|"
                            r"forest hills|knockdown center|brooklyn storehouse|avant gardner|brooklyn mirage|united palace|town hall|carnegie|summerstage|east end studios")
_YEARS_END = re.compile(r"(?i)\b(?:nye|n\.y\.e|new year'?s? ?eve)\b")
_DJ_ROOMS = re.compile(r"(?i)artspace|somewhere nowhere|\bunveiled\b|\bslate\b|public records|superior ingredients|the wood shop|\b99 scott\b")


def only_a_dj_party(e):
    """A dance party that isn't also a concert: it is on /dance-parties/ and stays off /music/. In doubt it stays on both."""
    if not is_dance_party(e):
        return False
    title, venue, t = e.get("name") or "", e.get("venue") or e.get("_source_venue") or "", e.get("_time")
    if _LIVE_ACT.search(title):
        return False
    if _PARTY_TITLE.search(title) or _DJ_TITLE.search(title):
        return True
    if _CONCERT.search(title) or _CONCERT_HALLS.search(venue):
        return False
    if (e.get("category") or "").lower() in ("clubbing", "party"):   # the source calls it a club night
        return True
    if _PURE_CLUBS.search(venue) and not re.search(r"(?i)\bfreda\b|private loft", venue):   # Freda's basement books bands
        return True
    late = isinstance(t, datetime) and (t.hour >= 21 or t.hour < NIGHT_ENDS)
    return late and bool(_DJ_ROOMS.search(venue) or e.get("genre") == "electronic" or _YEARS_END.search(title))


# A night sold on its theme or its date, with nobody named: people go for the party, not to see an act
_NO_NAME = re.compile(r"(?i)\bparty\b|\brave\b|y2k|reggaeton|perreo|k-?pop|\bdisco$|bar crawl|open decks|\btba\b|artist tbd|\bseries\b|\bnight$|"
                      r"^(?:new year'?s?(?: eve| day)?|nye)(?: 20\d\d| '?\d\d)?(?: at\b|$)|^\W*halloween\W*$")
HEADLINER_PRICE = 25


def headliner_test(events):
    """Returns f(e): a DJ night people buy a ticket for to see that DJ (Steve Aoki at Marquee), so it is on /music/ too.
    An editor's pick, or an electronic night with a name on it in a big room or at $25 and up; never a weekly night."""
    from template import _get_event_highlight, _load_highlights
    highlights = _load_highlights("highlights.json")
    key = lambda e: (comedy_hub._feat_key(e.get("name") or ""), (e.get("venue") or "").lower())  # noqa: E731
    nights = {}
    for e in events:
        nights[key(e)] = nights.get(key(e), 0) + 1

    def test(e):
        hl = _get_event_highlight(e, highlights)
        if hl and not hl.get("auto"):
            return True
        title = (e.get("name") or "").strip().replace("\u2019", "'")
        if nights.get(key(e), 0) >= 3 or _NO_NAME.search(title) or comedy_hub._EDM_FEAT_NOISE_RE.search(title):
            return False
        if e.get("genre") != "electronic" and not set(genres_of(e)) & set(ELECTRONIC):
            return False
        return any(r in (e.get("venue") or "").lower() for r in edm_hub.BIG_ROOMS) or (comedy_hub._price_num(e.get("price") or "") or 0) >= HEADLINER_PRICE
    return test


# --- Details -------------------------------------------------------------------------------------------------
_AGE = re.compile(r"(?i)(?<![\d$:.])\b(16|18|19|21)\s*(?:\+|(?:&|and|\band)\s*(?:over|up|older)|\s*or\s*(?:over|older)|\s*to\s*enter)|\bages?\s*(16|18|19|21)\s*(?:\+|(?:&|and)\s*(?:over|up))|\bmust be (?:at least )?(16|18|19|21)\b")
_ALL_AGES = re.compile(r"(?i)\ball[- ]ages\b")


def age_limit(e, rule=None):
    """21, 18, ... or 0 for "all ages", or None when the listing doesn't say. The listing beats the venue's usual rule."""
    own = e.get("min_age")
    if isinstance(own, int) and 0 < own < 30:
        return own
    text = " . ".join(str(e.get(k) or "") for k in ("name", "price", "description", "about"))
    m = _AGE.search(text)
    if m:
        return int(next(g for g in m.groups() if g))
    if _ALL_AGES.search(text):
        return 0
    return PHONE_RULES[rule][5] if rule is not None else None


def _iso(v):
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def end_of(e):
    """When it ends, local time, if the source says and it makes sense (up to 36 hours: a New Year's marathon)."""
    start = e.get("_time")
    best = None
    for k in ("ends_at", "end"):
        x = _iso(e.get(k)) if e.get(k) else None
        if x and timedelta(minutes=45) <= x - start <= timedelta(hours=36) and not (
                x - start > timedelta(hours=12) and (x.astimezone(EASTERN).hour, x.astimezone(EASTERN).minute // 5) == (23, 11)):   # 11:59 PM: "all day"
            if x - start > timedelta(hours=24) and not re.search(r"(?i)non-?stop|marathon|\b\d\d[- ]?h(?:ou)?rs?\b|new year|nye", e.get("name") or ""):
                continue   # "5 PM to 10 PM" typed a day late, unless it says it's a marathon
            best = max(best, x) if best else x
    best = best.astimezone(start.tzinfo or EASTERN) if best else None
    if best and start.hour >= 22 and (best.hour, best.minute) == (0, 0) and best - start <= timedelta(hours=2):
        return None   # 10 PM "to 12 AM": a listing site's day-only end, not when a club closes
    return best


def night_of(start):
    """The date of the night out: before 5 AM is still the evening before."""
    return start.date() - timedelta(days=1) if start.hour < NIGHT_ENDS else start.date()


def mornings(start, end):
    """The dates a party is still going at 6 AM."""
    if not end:
        return []
    out, d = [], start.date()
    while d <= end.date():
        six = datetime(d.year, d.month, d.day, MORNING, tzinfo=start.tzinfo)
        if start <= six < end:
            out.append(d)
        d += timedelta(days=1)
    return out


def clock(t):
    h = t.hour % 12 or 12
    return f"{h}{f':{t.minute:02d}' if t.minute else ''} {'AM' if t.hour < 12 else 'PM'}"


def _price(e, free):
    if free:
        return "Free"
    p = re.sub(r"\s+", " ", str(e.get("price") or "")).strip()
    p = re.sub(r"(\$\d+)\.00\b", r"\1", p)
    return p if len(p) <= 34 and re.search(r"\d|free|cover", p, re.I) else ""


def _place_name(v):
    """"Signal (New York)" and "Espresso 77, 35-57 77th St, Jackson Heights, NY 11372, USA" as the place alone."""
    v = re.sub(r"(?i)\s*\((?:new york|brooklyn|queens|manhattan|(?:the )?bronx|staten island|nyc|[a-z ]+(?=, ny))(?:,? ny)?\)$", "", v).strip()
    return re.sub(r"^([^,\d][^,]{2,}),\s*\d+\S*\s.*(?:\bNY\b|New York).*$", r"\1", v)


def _venue_key(v):
    v = re.sub(r"^(?!tba\b)(.{4,}?) - .*(?:lounge|nightclub|rooftop|restaurant).*$", r"\1", v or "", flags=re.I)
    v = re.sub(r"\s*\((?:new york|brooklyn|queens|manhattan|bronx|nyc|ny)[^)]*\)\s*$", "", (v or "").lower())
    v = re.sub(r"\b(?:the|nyc|new york|brooklyn|ny|bk|club|lounge|nightclub|rooftop|bar)\b|[^a-z0-9]+", " ", v)
    return " ".join(v.split()) or (v or "").strip()


def _title_words(t):
    return set(re.findall(r"[a-z0-9]{3,}", comedy_hub._fold(t))) - {"the", "and", "with", "party", "night", "presents", "nyc", "new", "york", "brooklyn", "dance"}


def _placeholder(e):
    """A house listing we keep by hand ("Techno & House Sessions"), linked to a front page: a stand-in for the real night."""
    return bool(re.fullmatch(r"https?://[^/]+/?(?:(?:index\.\w+|events?|calendar|shows?|tickets|upcoming|whats-on)/?)?|https?://(?:www\.)?(?:instagram|facebook)\.com/[^/]+/?", (e.get("url") or ""))) and not e.get("end")


def _host(e):
    m = re.match(r"https?://(?:www\.)?([^/]+)", e.get("url") or "")
    return m.group(1).lower() if m else ""


_ONE_A_NIGHT = {"bollywood", "kpop", "arabic", "goth", "emo"}


def _same_scene_twice(a, b):
    """One room doesn't hold two Bollywood nights at the same hour: two sellers named the same party differently."""
    return (_host(a) != _host(b) and abs(a["_time"] - b["_time"]) <= timedelta(minutes=30)
            and bool(_ONE_A_NIGHT & set(genres_of({"name": a.get("name")})) & set(genres_of({"name": b.get("name")}))))


def one_per_party(events):
    """Drop a second copy of one party (same night and room, matching titles), and our own stand-in listing for a room
    whose real night is on the page."""
    by = {}
    for e in events:
        by.setdefault((night_of(e["_time"]), _venue_key(e.get("venue"))), []).append(e)
    drop = set()
    for group in by.values():
        if len(group) < 2:
            continue
        real = [e for e in group if not _placeholder(e)]
        if real:
            drop.update(id(e) for e in group if _placeholder(e))
        for i, a in enumerate(real):
            for b in real[i + 1:]:
                if id(a) in drop or id(b) in drop or abs(a["_time"] - b["_time"]) > timedelta(hours=2.5):
                    continue
                wa, wb = _title_words(a.get("name") or ""), _title_words(b.get("name") or "")
                if (wa and wb and len(wa & wb) >= max(1, 0.75 * min(len(wa), len(wb))) and (len(wa & wb) > 1 or wa == wb)) or _same_scene_twice(a, b):
                    keep, other = (a, b) if len([k for k in a if a[k]]) >= len([k for k in b if b[k]]) else (b, a)
                    for k in ("end", "ends_at", "price", "promoters", "genres", "min_age", "image", "description"):
                        if not keep.get(k) and other.get(k) and (k not in ("end", "ends_at") or keep["_time"] == other["_time"]):
                            keep[k] = other[k]
                    drop.add(id(other))
    return [e for e in events if id(e) not in drop]


# --- The page ------------------------------------------------------------------------------------------------
def rows_of(events, city_of, is_free_fn, limit=CARD_LIMIT):
    import lgbtq
    from template import _get_event_highlight, _load_highlights, sold_out_state
    from venues_geo import resolve_event_geo
    highlights = _load_highlights("highlights.json")
    rows = []
    for e in events[:limit]:
        start = e.get("_time")
        if not isinstance(start, datetime):
            continue
        geo = resolve_event_geo(e) or {}
        venue = _place_name(comedy_hub._clean_venue(e, "Venue to be announced"))
        rule = phone_rule(venue)
        if rule is None and e.get("_source_venue"):
            rule = phone_rule(comedy_hub._clean_venue({"venue": e["_source_venue"]}, ""))
            if rule is not None and _venue_key(venue) not in _venue_key(e["_source_venue"]):
                rule = None
        unknown = bool(e.get("_time_unknown") or (start.hour == 0 and start.minute == 0 and e.get("time_unknown")))
        end = None if unknown else end_of(e)
        free = bool(is_free_fn(e))
        borough = city_of(e)
        lat, lng = geo.get("lat"), geo.get("lng")
        hood = (geo.get("neighborhood") or "").strip()
        promoters = e.get("promoters") or []
        hl = _get_event_highlight(e, highlights)
        desc = re.sub(r"\s+", " ", (e.get("description") or e.get("about") or "")).strip()
        rows.append({
            "title": (e.get("name") or "").strip(), "url": (e.get("url") or "").strip(), "venue": venue,
            "vpage": f"../venues/{e['_venue_slug']}/" if e.get("_venue_slug") else "",
            "area": "" if hood.lower().startswith("citywide") else hood,
            "borough": borough if borough in comedy_hub.BOROUGH_ORDER else "citywide",
            "night": night_of(start) if not unknown else start.date(), "start": start, "end": end, "unknown": unknown,
            "mornings": [] if unknown or (e.get("category") == "cruises" and 2 <= start.hour < 10) else mornings(start, end),
            "genres": genres_of(e), "price": _price(e, free), "free": free, "soldout": bool(sold_out_state(e)),
            "age": age_limit(e, rule), "rule": rule, "queer": lgbtq.is_lgbtq_event(e),
            "promoters": [p for p in promoters if isinstance(p, str) and p.strip() and p.strip().lower() not in venue.lower()][:3],
            "desc": comedy_hub._trim(desc, 200), "pick": bool(hl and not hl.get("auto")),
            "big": comedy_hub._is_major_theater(venue, edm_hub.BIG_ROOMS), "image": bool(e.get("image")),
            "page": e.get("_page_slug") or "", "share_page": bool(e.get("_share_page")), "after": e.get("_night") or 0,
            "lat": round(float(lat), 5) if isinstance(lat, (int, float)) else None,
            "lng": round(float(lng), 5) if isinstance(lng, (int, float)) else None,
        })
    rows.sort(key=lambda r: (r["night"], r["unknown"], r["start"], r["title"].lower()))
    return rows


def payload_of(rows, today):
    venues, vidx, pages, out = [], {}, {}, []
    for r in rows:
        key = r["venue"].lower()
        if key not in vidx:
            vidx[key] = len(venues)
            venues.append({"n": r["venue"], "a": r["area"], "b": comedy_hub.BOROUGH_ORDER.index(r["borough"])})
        v = venues[vidx[key]]
        if "la" not in v and r["lat"] is not None:
            v["la"], v["lo"] = r["lat"], r["lng"]
        if r["vpage"]:
            v["p"] = r["vpage"]
        if r["rule"] is not None:
            v["r"] = r["rule"]
        s = {"t": r["title"], "u": r["url"], "v": vidx[key], "n": r["night"].isoformat(),
             "g": [GENRE_KEYS.index(g) for g in r["genres"]]}
        if not r["unknown"]:
            s["e"], s["tm"] = int(r["start"].timestamp()), clock(r["start"])
        if r["end"]:
            s["x"], s["te"] = int(r["end"].timestamp()), clock(r["end"])
        if r["mornings"]:
            s["m"] = [d.isoformat() for d in r["mornings"]]
        for k, val in (("p", r["price"]), ("d", r["desc"]), ("pr", ", ".join(r["promoters"]))):
            if val:
                s[k] = val
        if r["age"] is not None:
            s["a"] = r["age"]
        if r["page"]:
            s["pg"] = pages.setdefault(r["page"], len(pages))
            if r["share_page"]:
                s["sp"] = 1
            if r["after"]:
                s["ni"] = r["after"]   # when the last thing to do after it starts (night_plan.py)
        w = 3 * r["pick"] + 2 * r["big"] + 2 * (r["rule"] is not None) + r["image"]
        if w:
            s["w"] = w
        for k, on in (("f", r["free"]), ("so", r["soldout"]), ("q", r["queer"]), ("k", r["pick"]), ("i", r["image"])):
            if on:
                s[k] = 1
        out.append(s)
    return {"today": today.isoformat(), "genres": [[k, lbl] for k, lbl, _r in GENRES], "old": OLD_GENRES,
            "boros": [re.sub(r"^\W+", "", comedy_hub.BOROUGH_DISPLAY[b]) for b in comedy_hub.BOROUGH_ORDER],
            "rules": [[r[1], r[2], r[3]] for r in PHONE_RULES], "venues": venues, "pages": list(pages), "parties": out}


def _h(s):
    return escape(str(s if s is not None else ""), quote=True)


def _calendar_day(s):
    """The day the main calendar files it under: its My Schedule star must be the same one there."""
    return datetime.fromtimestamp(s["e"], EASTERN).date().isoformat() if s.get("e") else s["n"]


def row_html(s, data, i, over=False):
    """One party. rowHtml() in JS draws the same thing: change both."""
    v = data["venues"][s["v"]]
    when = f'<b>{_h(s.get("tm") or "Time TBA")}</b>' + (f'<span>to {_h(s["te"])}</span>' if s.get("te") else "")
    title = f'<a href="{_h(s["u"])}" target="_blank" rel="noopener">{_h(s["t"])}</a>' if s["u"] else _h(s["t"])
    where = f'<button type="button" class="dp-venue" data-venue="{s["v"]}">{_h(v["n"])}</button>' + (f' · {_h(v["a"])}' if v["a"] else "")
    tags = "".join(f'<li>{_h(data["genres"][g][1])}</li>' for g in s["g"])
    if s.get("q"):
        tags += "<li>LGBTQ+</li>"
    if "a" in s:
        tags += f'<li>{"All ages" if s["a"] == 0 else str(s["a"]) + "+"}</li>'
    if s.get("m"):
        tags += f'<li class="dp-late">Open until {_h(s["te"])}</li>'
    if "r" in v:
        r = data["rules"][v["r"]]
        tags += f'<li class="dp-rule"><a href="{_h(r[2])}" target="_blank" rel="noopener" title="{_h(r[1])}">{_h(r[0])}</a></li>'
    price = '<span class="dp-price dp-out">Sold out</span>' if s.get("so") else (
        f'<span class="dp-price{" dp-free" if s.get("f") else ""}">{_h(s["p"])}</span>' if s.get("p") else "")
    by = f'<p class="dp-by">Presented by {_h(s["pr"])}</p>' if s.get("pr") else ""
    return (f'<article class="dp-row{" dp-over" if over else ""}" data-i="{i}"><p class="dp-time">{when}</p><div class="dp-main"><h4>{title}</h4>'
            f'<p class="dp-where">{where}</p>{by}{f"<ul class=dp-tags>{tags}</ul>" if tags else ""}</div>'
            f'<div class="dp-side">{price}{comedy_hub.star_html(s["t"], s.get("e"), v["n"], s["u"], _calendar_day(s))}</div></article>')


def _night_label(d):
    return f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"


def first_html(data):
    """The first nights, for readers and search engines without the script."""
    out, nights, n, tonight = [], [], 0, 0
    for i, s in enumerate(data["parties"]):
        if s["n"] < data["today"]:
            continue
        if s["n"] not in nights:
            if len(nights) == FIRST_NIGHTS or n >= FIRST_MAX:
                break
            nights.append(s["n"])
            tonight = 0
            out.append(f'<h3 class="dp-night">{_h(_night_label(date.fromisoformat(s["n"])))}</h3>')
        if n < FIRST_MAX:
            out.append(row_html(s, data, i, over=tonight >= NIGHT_CAP))
            n, tonight = n + 1, tonight + 1
    return "".join(out) or '<p class="dp-empty">No dance parties listed right now. Check back after the next update.</p>', n


def faq_html():
    rules = "".join(f'<li><a href="{_h(r[3])}" target="_blank" rel="noopener">{name}</a>: {_h(r[2])}</li>'
                    for name, r in zip(("Nowadays", "House of Yes", "Signal", "H0L0", "SILO", "BASEMENT", "Refuge"), PHONE_RULES))
    return ('<section class="dp-notes"><h2>Dance floors with a phone rule</h2>'
            f'<p>These rooms publish their own rule. The names link to it.</p><ul>{rules}</ul>'
            '<h2>How this list is made</h2><p>Listings come from the clubs\' own calendars, Resident Advisor, DICE, Posh, Eventbrite and '
            'other ticket sellers, and are read again twice a day. A party that starts after midnight is listed under the night before. '
            'No end time means the venue didn\'t give one. Missing a party? Use the Add Event button on <a href="../">the main calendar</a>.</p></section>')


def scene_links(scene=None, end=False):
    """The other pages of this kind, under the title; end: the copy phones show under the list instead."""
    here = [("dance-parties", "All dance parties")] if scene else []
    here += [(s, c["label"]) for s, c in SCENES.items() if s != scene] + [("latin", "Latin nights"), ("goth", "Goth & darkwave")]
    return f'<nav class="dp-scenes{" dp-scenes-end" if end else ""}" aria-label="Scenes">' + "".join(f'<a href="../{s}/">{_h(lbl)}</a>' for s, lbl in here) + "</nav>"


def picture_row(events, days=21):
    """The biggest shows of the next three weeks, with a picture each: /edm/ only, where people come for a name."""
    from template import _get_event_highlight, _load_highlights, sold_out_state
    prof = dict(comedy_hub._profile("edm"), feat_need_image=True, feat_max=12, feat_per_room=2, feat_fetch=comedy_hub.FETCH_FEATURED_IMAGES, img_by_title={})
    highlights = _load_highlights("highlights.json")
    last = (datetime.now(EASTERN).date() + timedelta(days=days)).isoformat()
    rows = [comedy_hub._feat_row(e, prof, lambda x: _get_event_highlight(x, highlights), [s[0] for s in prof["styles"]], sold_out_state) for e in events]
    cards, n = comedy_hub._build_featured_cards([r for r in rows if r and r["date"] <= last], prof)
    if n < 4:   # a few cards look like a mistake
        return ""
    import hub_theme
    return ('<div class="ch-feat-box" data-foldbox="featured"><div class="ch-carousel-head fold-head"><h2 class="ch-row-h">Big names · Next three weeks</h2><div class="ch-arrows">'
            '<button type="button" class="ch-arrow fold-extra" id="ch-prev" aria-label="Scroll left">‹</button>'
            '<button type="button" class="ch-arrow fold-extra" id="ch-next" aria-label="Scroll right">›</button>'
            f'{hub_theme.fold_button("featured events")}</div></div>'
            f'<div class="ch-carousel" id="ch-carousel">{cards}</div></div>')


def render_body(events, city_of, is_free_fn, files_out=None, limit=CARD_LIMIT, scene=None):
    """(hero, filters, body) for seo.render_hub_page. scene: a SCENES key for that page, None for all of them."""
    about = SCENES.get(scene) or {"h1": "NYC Dance Parties", "sub": "Every club night, rave, day party and dance social we can find in the five boroughs, on one list and one map."}
    first_when = "week" if scene in (None, "edm") else "all"   # a small scene shows every date at once
    today = night_of(datetime.now(EASTERN))   # as in the script: at 2 AM it's still last night
    rows = rows_of(one_per_party(events), city_of, is_free_fn, limit)
    data = payload_of(rows, today)
    parties = data["parties"]
    late = sum(1 for r in rows if r["mornings"])
    hero = ('<section class="ch-hero"><div class="ch-hero-inner"><div class="ch-hero-top"><h1>' + _h(about["h1"]) + '</h1>'
            f'<p class="ch-sub">{_h(about["sub"])}</p>'
            f'<div class="ch-stats"><span><strong>{len(parties):,}</strong> parties</span><span><strong>{len(data["venues"]):,}</strong> venues</span>'
            + (f'<span><strong>{late:,}</strong> open past 6 AM</span>' if late else "") + '</div>' + follow_pages.genre_button(scene or "") + scene_links(scene) + '</div>'
            + (picture_row(one_per_party(events)) if scene == "edm" else "") + '</div></section>')
    counts = {}
    for s in parties:
        for g in s["g"]:
            counts[g] = counts.get(g, 0) + 1
    item = lambda attr, key, lbl, n=None: (  # noqa: E731
        f'<button type="button" class="dp-opt" data-{attr}="{key}" aria-pressed="false"><span>{_h(lbl)}</span>{"" if n is None else f"<small>{n:,}</small>"}</button>')
    if scene == "edm":        # its own styles; a small scene lists what its parties also play
        listed = [i for i, k in enumerate(GENRE_KEYS) if k in ELECTRONIC and counts.get(i)]
    elif scene:
        listed = [i for i, k in enumerate(GENRE_KEYS) if k not in about["genres"] and counts.get(i, 0) >= 3]
    else:
        listed = [i for i in range(len(GENRES)) if counts.get(i)]
    genre_opts = "".join(item("genre", i, GENRES[i][1], counts[i]) for i in listed)
    unknown = sum(1 for s in parties if not s["g"])
    if unknown:
        genre_opts += item("genre", -1, "Genre not listed", unknown)
    has_boro = {r["borough"] for r in rows}
    boros = "".join(f'<option value="{i}">{_h(data["boros"][i])}</option>'
                    for i, b in enumerate(comedy_hub.BOROUGH_ORDER) if b in has_boro and b != "citywide")
    when = "".join(f'<button type="button" class="ch-qk" data-when="{k}" aria-pressed="{str(k == first_when).lower()}">{lbl}</button>' for k, lbl in sorted((
        ("today", "Tonight"), ("tomorrow", "Tomorrow"), ("weekend", "This weekend"), ("week", "Next 7 days"), ("all", "All dates")),
        key=lambda x: x[0] != first_when))   # the one in use first: phones only show three
    flags = "".join(item("flag", k, lbl) for k, lbl in (
        ("free", "Free"), ("late", "Open past 6 AM"), ("day", "Starts before 6 PM"), ("phones", "Phone rule on the floor"),
        ("young", "Under 21 OK"), ("queer", "LGBTQ+")))
    menu = lambda key, lbl, opts: (  # noqa: E731
        f'<details class="dp-menu" data-menu="{key}"><summary><span>{lbl}</span></summary>'
        f'<div class="dp-opts" role="group" aria-label="{lbl}">{opts}</div></details>') if opts else ""
    filters = (
        f'<div class="dp-bar" id="dp-bar" data-def="{first_when}"><div class="dp-views" role="group" aria-label="View">'
        '<button type="button" data-view="list" aria-pressed="true">List</button><button type="button" data-view="map" aria-pressed="false">Map</button>'
        '<button type="button" data-view="month" aria-pressed="false">Month</button></div>'
        '<input type="search" id="dp-q" class="ch-input" placeholder="Search" aria-label="Search DJs, parties and venues" autocomplete="off">'
        f'<div class="dp-filters">{menu("genre", "Genre", genre_opts)}'
        f'<select id="dp-boro" class="ch-select" aria-label="Borough"><option value="">Borough</option>{boros}</select>{menu("more", "More filters", flags)}</div>'
        f'<div class="dp-dates"><div class="ch-quick" role="group" aria-label="Dates">{when}</div>'
        '<button type="button" class="dp-open-sheet" id="dp-open-sheet" aria-haspopup="dialog">Filters</button><div class="dp-near-wrap" role="group" aria-label="Sort each night by">'
        '<button type="button" class="ch-near dp-by-time" id="dp-by-time" aria-pressed="true">Time</button>'
        '<button type="button" class="ch-near" id="dp-near" aria-pressed="false">Near me</button>'
        '<button type="button" class="ch-near" id="dp-drop" aria-pressed="false">Drop a pin</button></div></div>'
        '<p class="dp-near-note" id="dp-near-note" role="status"></p>'
        '<div class="dp-active" id="dp-active" role="group" aria-label="Filters in use" hidden></div></div>')
    # Phones: the script moves the menus in here
    sheet = ('<dialog class="dp-sheet" id="dp-sheet" aria-labelledby="dp-sheet-h"><div class="dp-sheet-in">'
             '<div class="dp-sheet-top"><h2 id="dp-sheet-h">Filters</h2><button type="button" class="dp-x" data-shut aria-label="Close">✕</button></div>'
             '<div class="dp-sheet-body" id="dp-sheet-body"></div>'
             '<div class="dp-sheet-foot"><button type="button" class="dp-clear" id="dp-clear">Clear</button>'
             '<button type="button" class="dp-show" id="dp-show" data-shut>Show parties</button></div></div></dialog>')
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    panel_js, map_js = event_panel.script(), base_map.script()
    sha = lambda t: hashlib.sha1(t.encode("utf-8")).hexdigest()[:10]  # noqa: E731
    if files_out is not None:
        files_out[DATA_FILE], files_out[PANEL_FILE], files_out[MAP_FILE] = data_json, panel_js, map_js
        src, tail = f' data-src="{DATA_FILE}?v={sha(data_json)}"', "".join(f'<script src="{f}?v={sha(js)}" defer></script>' for f, js in ((PANEL_FILE, panel_js), (MAP_FILE, map_js)))
    else:
        inline = data_json.replace("</", "<\\/")
        src, tail = "", f'<script id="dp-data" type="application/json">{inline}</script><script>{panel_js}</script><script>{map_js}</script>'
    first, shown = first_html(data)
    # The bar sits in dp-page with the list, so on phones it stays at the top for as long as the list lasts
    body = (f'<div class="dp-page">{filters}<div class="dp-layout" id="dp" data-view="list" data-def="{first_when}" data-today="{today.isoformat()}"{"" if scene else " data-quiet-map"}{src}>'
            '<div class="dp-list-col">'
            f'<div class="dp-head"><p id="dp-count" role="status">{len(parties):,} parties</p><p class="dp-head-acts">'
            '<button type="button" class="dp-link" id="dp-reset" hidden>Clear filters</button>'
            '<button type="button" class="dp-link" id="dp-copy">Copy this list</button></p></div>'
            f'<div id="dp-list">{first}</div>'
            f'<p class="dp-more"><button type="button" class="ch-more-btn" id="dp-more"{"" if shown < len(parties) else " hidden"}>More nights</button></p></div>'
            '<div class="dp-month-col"><div id="dp-month"></div></div>'
            '<aside class="dp-map-col"><div class="dp-map-wrap"><div id="dp-map" aria-label="Map of dance parties"></div>'
            '<div class="dp-card" id="dp-card" role="region" aria-label="Parties at this spot" hidden></div></div>'
            '<p class="dp-map-note" id="dp-map-note"></p></aside></div></div>'
            f'{scene_links(scene, end=True)}{faq_html()}{sheet}{tail}')
    return hero, "", body


def head(scene=None):
    """The quiet map (base_map.py) is on trial on the main page only: the scene pages keep the map they had."""
    return comedy_hub.COMEDY_HEAD if scene else base_map.HEAD


CSS = comedy_hub.COMEDY_CSS + base_map.CSS + """
body.ch-dance-parties { --dp-link:var(--c-accent); }
.dp-scenes { display:flex; flex-wrap:wrap; gap:4px 18px; margin-top:10px; }
.dp-scenes a { color:var(--dp-link); font-size:14px; font-weight:600; line-height:32px; text-decoration:underline; text-underline-offset:3px; }
.dp-bar, .dp-layout, .dp-notes { max-width:1320px; margin:0 auto; padding:0 20px; }
.dp-bar { padding-top:18px; display:grid; gap:10px; }
.dp-views { display:grid; grid-template-columns:repeat(3,1fr); border:1px solid var(--c-border); border-radius:10px; overflow:hidden; max-width:420px; }
.dp-views button { min-height:44px; border:0; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
.dp-views button + button { border-left:1px solid var(--c-border); }
.dp-views button[aria-pressed="true"] { background:var(--c-accent); color:var(--c-on); }
.dp-bar { position:relative; }
.dp-bar .ch-input, .dp-bar .ch-select, .dp-menu summary { min-height:44px; width:100%; margin:0; background-color:var(--c-surface); font-size:14px; font-weight:600; }
.dp-filters { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
.dp-menu summary { display:flex; align-items:center; justify-content:space-between; gap:8px; padding:0 12px; border:1px solid var(--c-border); border-radius:8px; color:var(--c-fg); cursor:pointer; list-style:none; white-space:nowrap; }
.dp-menu summary::-webkit-details-marker { display:none; }
.dp-menu summary::after { content:""; width:7px; height:7px; margin:-4px 2px 0 0; border:solid currentColor; border-width:0 1.5px 1.5px 0; transform:rotate(45deg); flex:none; }
.dp-menu[open] summary, .dp-menu.dp-on summary { border-color:var(--dp-link); }
.dp-opts { position:absolute; z-index:40; left:14px; right:14px; margin-top:6px; padding:6px; max-height:min(60vh,460px); overflow-y:auto; border:1px solid var(--c-border); border-radius:12px; background:var(--c-surface); box-shadow:0 14px 34px rgba(0,0,0,.38); }
.dp-opt { display:grid; grid-template-columns:20px minmax(0,1fr) auto; gap:10px; align-items:center; width:100%; min-height:44px; padding:0 10px; border:0; border-radius:8px; background:none; color:var(--c-fg); font:inherit; font-size:14.5px; font-weight:600; text-align:left; cursor:pointer; }
.dp-opt[hidden] { display:none; }
.dp-opt:hover { background:var(--c-surface-2); }
.dp-opt::before { content:""; width:18px; height:18px; box-sizing:border-box; border:2px solid var(--c-muted); border-radius:5px; }
.dp-opt[aria-pressed="true"]::before { content:"✓"; border-color:var(--c-accent); background:var(--c-accent); color:var(--c-on); font-size:13px; line-height:14px; text-align:center; }
.dp-opt small { font-size:12.5px; font-weight:500; color:var(--c-muted); }
.dp-dates { display:flex; align-items:center; justify-content:space-between; gap:10px 16px; min-width:0; }
.dp-dates .ch-quick { margin:0; padding:0; min-width:0; }
.dp-bar[data-view="month"] .dp-dates { display:none; }
.dp-near-wrap { display:flex; gap:6px; flex:none; }
.ch-dance-parties .ch-near { min-height:36px; font-size:13px; }
.ch-dance-parties .ch-near.on { border-color:var(--dp-link); color:var(--dp-link); }
.dp-near-note { margin:0; font-size:13.5px; font-weight:600; color:var(--c-fg); }
.dp-near-note:empty { display:none; }
.dp-dist { font-weight:700; color:var(--c-fg); white-space:nowrap; }
.dp-picking #dp-map, .dp-picking #dp-map .leaflet-interactive, .dp-picking #dp-map .maplibregl-canvas-container { cursor:crosshair; }
.dp-picking #dp-map { outline:3px solid var(--dp-link); outline-offset:2px; }
.dp-picking #dp-map .bm-pin { pointer-events:none !important; opacity:.55 !important; }
.dp-here { border-radius:50%; box-sizing:border-box; background:#2563eb; border:3px solid #fff; box-shadow:0 0 0 3px rgba(37,99,235,.45), 0 2px 8px rgba(0,0,0,.5); }
.dp-active { display:flex; flex-wrap:wrap; gap:6px; }
.dp-active[hidden] { display:none; }
.dp-active button { min-height:34px; padding:0 12px; border:1px solid var(--dp-link); border-radius:8px; background:none; color:var(--c-fg); font:inherit; font-size:13.5px; font-weight:600; cursor:pointer; }
.dp-active button::after { content:"×"; margin-left:8px; font-size:16px; color:var(--dp-link); }
.ch-dance-parties .ch-carousel-head { margin-top:18px; }
.dp-layout { display:grid; grid-template-columns:minmax(0,1fr) minmax(320px,40%); gap:24px; margin-top:16px; align-items:start; }
.dp-map-col { position:sticky; top:12px; }
#dp-map { height:calc(100vh - 70px); min-height:380px; border-radius:12px; border:1px solid var(--c-border); isolation:isolate; }
.dp-map-note .dp-link { padding:8px 6px; font-size:12.5px; }
.dp-map-wrap { position:relative; }
.dp-no-map { margin:0; padding:24px 20px; color:var(--c-muted); font-size:14px; }
.dp-card, .dp-by-time, .dp-open-sheet, .dp-scenes-end, .dp-all { display:none; }
.dp-sheet { color:var(--c-fg); }
.dp-map-note { margin:6px 0 0; font-size:12.5px; color:var(--c-muted); }
.dp-month-col { display:none; }
.dp-layout[data-view="month"] .dp-month-col { display:block; }
.dp-layout[data-view="month"] .dp-list-col { display:none; }
.dp-head { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; }
.dp-head p { margin:0; font-size:14px; font-weight:600; color:var(--c-muted); }
.dp-link { border:0; background:none; padding:8px 0 8px 14px; font:inherit; font-size:13.5px; font-weight:600; color:var(--dp-link); cursor:pointer; text-decoration:underline; text-underline-offset:3px; }
.dp-night { font-family:var(--head); font-size:32px; line-height:1.05; margin:32px 0 0; padding-bottom:8px; border-bottom:2px solid var(--c-fg); color:var(--c-fg); }
.dp-night small { white-space:nowrap; font:500 13.5px/1 system-ui,sans-serif; color:var(--c-muted); }
#dp-list > .dp-night:first-child { margin-top:14px; }
.dp-time b, .dp-time span { white-space:nowrap; }
.dp-row { display:grid; grid-template-columns:78px minmax(0,1fr) auto; gap:4px 14px; padding:13px 0; border-bottom:1px solid var(--c-border); cursor:pointer; }
.dp-row:hover h4 a { color:var(--dp-link); }
.dp-time { margin:1px 0 0; font-size:14px; line-height:1.35; font-variant-numeric:tabular-nums; }
.dp-time b { display:block; color:var(--c-fg); }
.dp-time span { color:var(--c-muted); font-size:13px; }
.dp-row h4 { margin:0; font-size:16px; font-weight:700; line-height:1.3; overflow-wrap:anywhere; }
.dp-row h4 a { color:var(--c-fg); text-decoration:none; }
.dp-where, .dp-by { margin:2px 0 0; font-size:13.5px; line-height:1.45; color:var(--c-muted); }
.dp-venue { border:0; background:none; padding:0; font:inherit; font-weight:600; color:var(--c-fg); cursor:pointer; text-align:left; }
.dp-venue:hover { color:var(--dp-link); text-decoration:underline; }
.dp-tags { list-style:none; display:flex; flex-wrap:wrap; gap:3px 10px; margin:5px 0 0; padding:0; font-size:12.5px; color:var(--c-muted); }
.dp-tags li:not(:last-child)::after { content:"·"; margin-left:10px; }
.dp-tags .dp-late { color:var(--c-fg); font-weight:600; }
.dp-tags a { color:var(--dp-link); font-weight:600; text-underline-offset:2px; }
.dp-side { display:flex; flex-direction:column; align-items:flex-end; gap:4px; max-width:130px; text-align:right; }
.dp-price { font-size:13.5px; font-weight:700; color:var(--c-fg); }
.dp-price.dp-free { color:var(--c-green); }
.dp-price.dp-out { color:var(--c-muted); }
.dp-side .ev-star { width:36px; height:36px; font-size:18px; border:0; background:none; }
.dp-more { text-align:center; margin:20px 0 0; }
.dp-empty { padding:26px 0; color:var(--c-muted); }
.dp-cal-h { margin:0 0 10px; font-family:var(--head); font-size:26px; line-height:1.1; }
.dp-cal { display:grid; grid-template-columns:repeat(7,minmax(0,1fr)); gap:6px; }
.dp-cal > span { font-size:12px; font-weight:700; color:var(--c-muted); padding:0 2px; }
.dp-cal button { min-height:104px; display:flex; flex-direction:column; gap:3px; align-items:stretch; text-align:left; padding:8px; border:1px solid var(--c-border); border-radius:10px;
  background:color-mix(in srgb, var(--c-accent) calc(var(--h) * 1%), var(--c-surface)); color:var(--c-fg); font:inherit; cursor:pointer; overflow:hidden; }
.dp-cal button:hover, .dp-cal button:focus-visible { border-color:var(--dp-link); }
.dp-cal button[disabled] { opacity:.38; cursor:default; }
.dp-cal b { font-size:14px; }
.dp-cal i { font-style:normal; font-size:12px; font-weight:600; }
.dp-cal em { font-style:normal; font-size:12px; line-height:1.3; color:var(--c-muted); display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.dp-pin, .dp-here { width:100%; height:100%; box-sizing:border-box; }
.dp-pin { background:#2563eb; color:#fff; font-weight:800; font-size:12px; border:2px solid #fff; border-radius:50%; box-shadow:0 2px 6px rgba(0,0,0,.4); display:flex; align-items:center; justify-content:center; }
.dp-many { background:#161a24; border-color:#fff; font-size:13px; }
.bm-pin.dp-hot { z-index:5 !important; }
.dp-hot .dp-pin { background:var(--c-accent); color:var(--c-on); transform:scale(1.25); box-shadow:0 0 0 4px color-mix(in srgb, var(--c-accent) 40%, transparent), 0 2px 8px rgba(0,0,0,.5); }
.maplibregl-popup .dp-pop li { border-color:var(--c-border); }
.maplibregl-popup .dp-pop small { color:var(--c-muted); }
.maplibregl-popup .dp-pop button { color:var(--c-fg); }
.maplibregl-popup .dp-pop button:hover, .maplibregl-popup .dp-pop .dp-see { color:var(--dp-link); }
.dp-pop { max-height:240px; overflow-y:auto; font-size:13px; }
.dp-pop strong { font-size:14px; }
.dp-pop ul { list-style:none; margin:6px 0; padding:0; }
.dp-pop li { padding:5px 0; border-top:1px solid #e2e8f0; }
.dp-pop small { display:block; font-size:13px; font-weight:400; color:#475569; }
.dp-pop button { border:0; background:none; padding:0; font:inherit; font-weight:600; color:#1d4ed8; cursor:pointer; text-align:left; }
.dp-notes { margin-top:44px; color:var(--c-muted); font-size:14.5px; line-height:1.6; }
.dp-notes h2 { font-size:18px; color:var(--c-fg); margin:24px 0 6px; }
.dp-notes ul { padding-left:20px; }
.dp-notes a { color:var(--dp-link); }
.dp-notes > * { max-width:760px; }
.dp-notes ~ .hub-more-guides { max-width:1320px; margin:40px auto 0; padding:24px 20px 0; }
@media (max-width:900px) {
  .dp-bar, .dp-layout, .dp-notes { padding-left:14px; padding-right:14px; }
  .ch-dance-parties .ch-hero { padding:14px 14px 12px; }
  .ch-dance-parties .ch-sub, .ch-hero .dp-scenes { display:none; }
  .ch-dance-parties .ch-stats { gap:2px 14px; font-size:13px; }
  .ch-dance-parties .ch-stats strong { font-size:14px; }
  .dp-scenes-end { display:flex; justify-content:flex-start; padding:0 14px; margin-top:28px; }
  .dp-scenes-end a { color:var(--dp-link); line-height:44px; }

  /* Search and the views scroll off; the dates, Filters and what is picked stay. --dp-top (set by the script) is how tall that part is. */
  .dp-bar { position:sticky; top:-60px; z-index:30; grid-template-columns:minmax(0,1fr) auto; gap:8px; padding-top:12px; padding-bottom:8px; background:var(--c-bg); }
  .dp-bar[data-view="map"] { top:0; }
  .dp-bar > * { grid-column:1 / -1; }
  .dp-bar > #dp-q { grid-column:1; grid-row:1; }
  .dp-bar > .dp-views { grid-column:2; grid-row:1; }
  .dp-views button { padding:0 11px; }
  .dp-bar .ch-input, .dp-filters .ch-select { font-size:16px; }   /* under 16px, iPhones zoom the page in on a tap */
  .dp-bar > .dp-filters, .dp-dates > .dp-near-wrap { display:none; }
  .dp-dates { gap:8px; }
  .dp-dates .ch-quick { flex:1; -webkit-mask-image:linear-gradient(90deg,#000 calc(100% - 22px),transparent); mask-image:linear-gradient(90deg,#000 calc(100% - 22px),transparent); padding-right:18px; }
  .dp-bar[data-def="week"] [data-when="week"] { order:1; }
  .dp-bar[data-def="week"] [data-when="all"] { order:2; }
  .dp-bar[data-view="month"] .dp-dates { display:flex; }
  .dp-bar[data-view="month"] .ch-quick { visibility:hidden; }
  .dp-open-sheet { display:block; flex:none; min-height:44px; padding:0 14px; border:1px solid var(--c-border); border-radius:10px; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
  .dp-open-sheet.dp-on { border-color:var(--dp-link); color:var(--dp-link); }
  .dp-active { flex-wrap:nowrap; overflow-x:auto; scrollbar-width:none; }
  .dp-active button { flex:none; min-height:40px; }

  .dp-sheet { width:100%; max-width:560px; max-height:88vh; max-height:88dvh; margin:auto auto 0; padding:0; border:0; border-radius:16px 16px 0 0; background:var(--c-bg); overflow:hidden; }
  .dp-sheet::backdrop { background:rgba(5,7,12,.55); }
  html:has(.dp-sheet[open]) { overflow:hidden; }
  .dp-sheet-in { display:flex; flex-direction:column; max-height:88vh; max-height:88dvh; }
  .dp-sheet-top { display:flex; align-items:center; justify-content:space-between; padding:8px 8px 4px 16px; }
  .dp-sheet-top h2 { margin:0; font-size:18px; }
  .dp-x { width:44px; height:44px; border:0; background:none; color:var(--c-fg); font-size:17px; cursor:pointer; }
  .dp-sheet-body { overflow-y:auto; overscroll-behavior:contain; padding:4px 16px 18px; }
  .dp-sheet .dp-filters { grid-template-columns:minmax(0,1fr); gap:0; margin-top:4px; }
  .dp-sheet .ch-select { order:-1; width:100%; min-height:44px; background-color:var(--c-surface); font-weight:600; }
  .dp-sheet .dp-menu summary { min-height:0; margin:18px 0 8px; padding:0; border:0; background:none; font-size:15px; font-weight:700; pointer-events:none; }
  .dp-sheet .dp-menu summary::after { display:none; }
  .dp-sheet .dp-opts { position:static; display:flex; flex-wrap:wrap; gap:8px; margin:0; padding:0; max-height:none; overflow:visible; border:0; background:none; box-shadow:none; }
  .dp-sheet .dp-opt:not([hidden]) { display:inline-flex; gap:7px; width:auto; min-height:44px; padding:0 13px; border:1px solid var(--c-border); border-radius:10px; background:var(--c-surface); font-size:14px; }
  .dp-sheet .dp-opt::before { display:none; }
  .dp-sheet .dp-opt[aria-pressed="true"] { border-color:var(--c-accent); background:var(--c-accent); color:var(--c-on); }
  .dp-sheet .dp-opt[aria-pressed="true"] small { color:inherit; }
  .dp-sheet-foot { display:flex; gap:8px; padding:10px 16px calc(10px + env(safe-area-inset-bottom, 0px)); border-top:1px solid var(--c-border); }
  .dp-sheet-foot button { min-height:48px; padding:0 18px; border:1px solid var(--c-border); border-radius:10px; background:none; color:var(--c-fg); font:inherit; font-weight:700; cursor:pointer; }
  .dp-sheet-foot .dp-show { flex:1; border-color:var(--c-accent); background:var(--c-accent); color:var(--c-on); }

  .dp-layout { grid-template-columns:minmax(0,1fr); margin-top:0; }
  .dp-head { flex-wrap:nowrap; gap:8px; }
  .dp-head > #dp-count { flex:1; min-width:0; }
  .dp-head-acts { display:none; }
  .dp-head .dp-near-wrap { gap:0; }
  .dp-head .ch-near { display:block; min-height:44px; padding:0 9px; border:0; border-radius:0; background:none; color:var(--c-muted); font-size:13.5px; }
  .dp-head .ch-near::before { display:none; }
  .dp-head .ch-near[aria-pressed="true"] { color:var(--dp-link); font-weight:700; text-decoration:underline; text-decoration-thickness:2px; text-underline-offset:6px; }
  .dp-list-col > #dp-copy { display:block; min-height:44px; margin:10px auto 0; }
  .dp-map-wrap .dp-near-wrap { position:absolute; z-index:2; top:10px; right:10px; }
  .dp-map-wrap .dp-by-time { display:none; }
  .dp-map-wrap .ch-near { min-height:44px; padding:0 13px; background:var(--c-surface); box-shadow:0 2px 8px rgba(0,0,0,.35); }
  .dp-map-wrap .ch-near.on:not(.dp-wait)::after { content:"✕"; }
  .dp-active .dp-wipe { border-color:transparent; padding:0 6px; color:var(--dp-link); text-decoration:underline; text-underline-offset:3px; }
  .dp-active .dp-wipe::after { content:none; }
  .dp-night { position:sticky; top:calc(var(--dp-top, 60px) - 1px); z-index:5; padding-top:8px; background:var(--c-bg); }
  #dp-list > .dp-night:first-child { margin-top:0; }
  .dp-over { display:none; }
  .dp-all { display:block; width:100%; min-height:48px; margin-top:12px; border:1px solid var(--c-border); border-radius:10px; background:var(--c-surface); color:var(--c-fg); font:inherit; font-size:14px; font-weight:700; cursor:pointer; }
  .dp-row .dp-venue { pointer-events:none; }   /* a tap on a line opens it; "See all" at a venue is in the details */
  .ev-panel .dp-here-too { min-height:44px; padding:0; border:0; background:none; color:var(--dp-link); font:inherit; font-size:14px; font-weight:600; text-decoration:underline; text-underline-offset:3px; cursor:pointer; }
  .dp-map-col { display:none; position:static; }
  .dp-layout[data-view="map"] .dp-map-col { display:block; }
  .dp-layout[data-view="map"] .dp-list-col { display:none; }
  #dp-map { height:calc(100vh - var(--dp-top, 120px) - 64px); height:calc(100dvh - var(--dp-top, 120px) - 64px); min-height:300px; }
  .dp-card:not([hidden]) { display:block; position:absolute; left:8px; right:8px; bottom:8px; max-height:58%; overflow-y:auto; overscroll-behavior:contain; border:1px solid var(--c-border); border-radius:14px; background:var(--c-surface); color:var(--c-fg); box-shadow:0 10px 30px rgba(0,0,0,.4); }
  .dp-card .dp-x { position:sticky; float:right; top:0; background:var(--c-surface); border-radius:14px; }
  .dp-card .dp-pop { max-height:none; overflow:visible; padding:12px 14px; font-size:13.5px; }
  .dp-card .dp-pop strong { font-size:16px; }
  .dp-card .dp-pop li { padding:0; border-color:var(--c-border); }
  .dp-card .dp-pop button { width:100%; min-height:44px; padding:8px 0; color:var(--c-fg); font-size:14.5px; }
  .dp-card .dp-pop small { display:block; font-size:13px; font-weight:500; color:var(--c-muted); }
  .dp-card .dp-pop .dp-see { color:var(--dp-link); }
  .dp-row { grid-template-columns:72px minmax(0,1fr) auto; column-gap:8px; }
  .dp-time span { font-size:12.5px; }
  .dp-side { max-width:88px; }
  .dp-side .ev-star { width:44px; height:44px; margin-right:-8px; }
  .dp-cal { gap:4px; }
  .dp-cal button { min-height:58px; padding:6px; align-items:center; text-align:center; }
  .dp-cal em, .dp-cal i span { display:none; }
}
@media (min-width:901px) {
  .dp-views [data-view="map"] { display:none; }
  .dp-views { grid-template-columns:repeat(2,92px); }
  .dp-views button { min-height:40px; }
  .dp-bar { grid-template-columns:auto minmax(140px,1fr) auto; align-items:center; gap:10px 12px; }
  .dp-filters { grid-template-columns:repeat(3,146px); }
  .dp-active, .dp-dates, .dp-near-note { grid-column:1 / -1; }
  .dp-menu { position:relative; }
  .dp-opts { left:auto; right:0; width:290px; }
  .dp-opt { min-height:38px; }
}
"""

JS = near_words.add_to(r"""<script>
(function () {
  var root = document.getElementById('dp');
  if (!root) return;
  var $ = function (id) { return document.getElementById(id); }, all = function (q, r) { return [].slice.call((r || document).querySelectorAll(q)); };
  var TZ = 'America/New_York', listEl = $('dp-list'), D = null, P = [], V = [], shown = [], nightsOut = 2;
  var mq = window.matchMedia('(max-width:900px)'), phone = function () { return mq.matches; }, bar = $('dp-bar'), sheet = $('dp-sheet');
  // BASE is what an address without a date means, on any screen. Phones start on tonight instead of the next seven days.
  var BASE = root.dataset.def || 'week', DEF = phone() && BASE === 'week' ? 'today' : BASE;
  var CAP = 30, whole = {}, lastNight = '';   // phones: rows a night, the nights opened in full; the last night the list shows
  var near = null, picking = false, recentre = false;   // near: { lat, lng, pin } while Near me or a pin is on; never stored or sent
  var st = { when: DEF, q: '', boro: '', genres: [], flags: {}, venue: null };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };

  // --- days: a night runs to 5 AM, so at 2 AM on Saturday "tonight" is still Friday ---
  function isoAt(ms) { return new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date(ms)); }
  function addDays(iso, n) { var d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
  function fmtDay(iso, o) { o.timeZone = 'UTC'; return new Date(iso + 'T12:00:00Z').toLocaleDateString('en-US', o); }
  var now = Date.now(), tonight = isoAt(now - 5 * 3600e3), wd = new Date(tonight + 'T12:00:00Z').getUTCDay();
  var fri = addDays(tonight, wd === 0 ? -2 : wd === 6 ? -1 : 5 - wd), sun = addDays(fri, 2);
  function over(s) { return s.x ? s.x * 1000 < now : s.e ? (s.e + 6 * 3600) * 1000 < now : s.n < tonight; }
  function longDay(iso) { return fmtDay(iso, { weekday: 'long', month: 'long', day: 'numeric' }); }

  // --- filters ---
  function inWhen(n) {
    if (st.when.length === 10) return n === st.when;
    return st.when === 'today' ? n === tonight : st.when === 'tomorrow' ? n === addDays(tonight, 1)
      : st.when === 'weekend' ? n >= fri && n <= sun : st.when === 'week' ? n <= addDays(tonight, 6) : true;
  }
  function startHour(s) { return +new Date(s.e * 1000).toLocaleString('en-US', { timeZone: TZ, hour: 'numeric', hourCycle: 'h23' }); }
  function match(s, skipWhen) {
    var v = V[s.v], f = st.flags;
    if (over(s) || (!skipWhen && !inWhen(s.n))) return false;
    if (st.boro !== '' && v.b !== +st.boro) return false;
    if (st.venue != null && s.v !== st.venue) return false;
    if (st.genres.length && !(s.g.length ? s.g : [-1]).some(function (g) { return st.genres.indexOf(g) >= 0; })) return false;
    if (f.free && !s.f) return false;
    if (f.late && !s.m) return false;
    if (f.phones && v.r == null) return false;
    if (f.young && !(s.a != null && s.a < 21)) return false;
    if (f.queer && !s.q) return false;
    if (f.day && !(s.e && startHour(s) >= 5 && startHour(s) < 18)) return false;
    if (st.q && (s.t + ' ' + v.n + ' ' + v.a + ' ' + (s.pr || '') + ' ' + (s.d || '') + ' ' + s.g.map(function (g) { return D.genres[g][1]; }).join(' ')).toLowerCase().indexOf(st.q) < 0
        && !sameWords(s._w = s._w || flatWords([s.t, v.n, v.a, s.pr, s.d].join(' ')), flatWords(st.q))) return false;
    return true;
  }

  // Draws what row_html() in dance_hub.py draws: change both.
  function star(s, v) {
    return '<button type="button" class="ev-star" data-star="' + esc(JSON.stringify([s.t, s.e || 0, v.n, s.u, s.e ? isoAt(s.e * 1000) : s.n])) + '" aria-pressed="false" aria-label="Save to My Schedule" title="Save to My Schedule">☆</button>';
  }
  function rowHtml(s) {
    var v = V[s.v], r = v.r != null ? D.rules[v.r] : null, tags = s.g.map(function (g) { return '<li>' + esc(D.genres[g][1]) + '</li>'; }).join('');
    if (s.q) tags += '<li>LGBTQ+</li>';
    if (s.a != null) tags += '<li>' + (s.a === 0 ? 'All ages' : s.a + '+') + '</li>';
    if (s.m) tags += '<li class="dp-late">Open until ' + esc(s.te) + '</li>';
    if (r) tags += '<li class="dp-rule"><a href="' + esc(r[2]) + '" target="_blank" rel="noopener" title="' + esc(r[1]) + '">' + esc(r[0]) + '</a></li>';
    return '<article class="dp-row" data-i="' + s._i + '"><p class="dp-time"><b>' + esc(s.tm || 'Time TBA') + '</b>' + (s.te ? '<span>to ' + esc(s.te) + '</span>' : '') + '</p><div class="dp-main"><h4>' +
      (s.u ? '<a href="' + esc(s.u) + '" target="_blank" rel="noopener">' + esc(s.t) + '</a>' : esc(s.t)) + '</h4><p class="dp-where">' + (phone() ? '<span class="dp-venue">' + esc(v.n) + '</span>' : '<button type="button" class="dp-venue" data-venue="' + s.v + '">' + esc(v.n) + '</button>') +
      (v.a ? ' · ' + esc(v.a) : '') + (near && v._d != null ? ' · <span class="dp-dist">' + miles(v._d) + '</span>' : '') + '</p>' + (s.pr ? '<p class="dp-by">Presented by ' + esc(s.pr) + '</p>' : '') + (tags ? '<ul class="dp-tags">' + tags + '</ul>' : '') + '</div><div class="dp-side">' +
      (s.so ? '<span class="dp-price dp-out">Sold out</span>' : s.p ? '<span class="dp-price' + (s.f ? ' dp-free' : '') + '">' + esc(s.p) + '</span>' : '') + star(s, v) + '</div></article>';
  }

  // --- phones: the filters live in a sheet, and the dates stay at the top ---
  function place() {
    var f = document.querySelector('.dp-filters'), n = document.querySelector('.dp-near-wrap'), body = $('dp-sheet-body'), on = phone();
    var home = !on ? bar.querySelector('.dp-dates') : root.dataset.view === 'map' ? $('dp-map').parentNode : document.querySelector('.dp-head');
    if (n.parentNode !== home) home.appendChild(n);
    if (on === (f.parentNode === body)) return;
    if (on) { body.appendChild(f); $('dp-more').parentNode.after($('dp-copy')); } else { shut(); bar.insertBefore(f, bar.querySelector('.dp-dates')); document.querySelector('.dp-head-acts').appendChild($('dp-copy')); }
    all('.dp-menu').forEach(function (m) { m.open = on; m.querySelector('summary').tabIndex = on ? -1 : 0; });
  }
  function shut() { if (sheet.open) sheet.close(); }
  function measure() {   // how much of the bar stays on screen: all of it over the map, else all but the search row
    document.body.style.setProperty('--dp-top', bar.offsetHeight + (parseFloat(getComputedStyle(bar).top) || 0) + 'px');
  }
  function toList() {   // phones: after a change made far down the list, back to where it starts
    if (!phone()) return;
    measure();
    var gap = root.getBoundingClientRect().top - (parseFloat(document.body.style.getPropertyValue('--dp-top')) || 0);
    if (gap < 0 || root.dataset.view === 'map') window.scrollBy({ top: gap, behavior: 'instant' });
  }

  // --- the filter bar: menus count what the other filters leave; what is picked shows as tags to take off ---
  function drawFilters() {
    var tags = [], keep = st.genres, n = {}, flags = 0;
    $('dp-boro').value = st.boro;
    all('.ch-qk[data-when]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.when === st.when)); });
    var strip = document.querySelector('.ch-quick'), day = strip.querySelector('[aria-pressed="true"]');
    if (day && phone()) {   // the date in use stays in sight
      var a = day.getBoundingClientRect(), b = strip.getBoundingClientRect();
      if (a.left < b.left) strip.scrollLeft += a.left - b.left; else if (a.right > b.right - 24) strip.scrollLeft += a.right - b.right + 24;
    }
    st.genres = [];
    P.forEach(function (s) { if (match(s)) (s.g.length ? s.g : [-1]).forEach(function (g) { n[g] = (n[g] || 0) + 1; }); });
    st.genres = keep;
    all('.dp-opt[data-genre]').forEach(function (b) { var g = +b.dataset.genre; b.querySelector('small').textContent = (n[g] || 0).toLocaleString(); b.hidden = !n[g] && keep.indexOf(g) < 0; });
    if (st.when.length === 10) tags.push(['when', fmtDay(st.when, { weekday: 'short', month: 'short', day: 'numeric' })]);
    keep.forEach(function (g) { tags.push(['genre:' + g, g < 0 ? 'Genre not listed' : D.genres[g][1]]); });
    if (st.boro !== '') tags.push(['boro', D.boros[+st.boro]]);
    all('.dp-opt[data-flag]').forEach(function (b) { if (st.flags[b.dataset.flag]) { flags++; tags.push(['flag:' + b.dataset.flag, b.textContent]); } });
    if (st.venue != null) tags.push(['venue', V[st.venue].n]);
    if (st.q) tags.push(['q', '“' + $('dp-q').value.trim() + '”']);
    var on = keep.length + flags + (st.boro !== '' ? 1 : 0), many = shown.length;
    $('dp-open-sheet').textContent = 'Filters' + (on ? ' (' + on + ')' : '');
    $('dp-open-sheet').classList.toggle('dp-on', on > 0);
    $('dp-show').textContent = root.dataset.view === 'month' ? 'Show the month' : many ? 'Show ' + many.toLocaleString() + (many === 1 ? ' party' : ' parties') : 'No parties match';
    $('dp-active').hidden = !tags.length;
    $('dp-active').innerHTML = tags.map(function (x) { return '<button type="button" data-off="' + x[0] + '" aria-label="' + esc('Remove filter: ' + x[1]) + '">' + esc(x[1]) + '</button>'; }).join('') +
      (phone() && tags.length > 1 ? '<button type="button" class="dp-wipe" data-wipe>Clear all</button>' : '');
    all('.dp-menu').forEach(function (m) {
      var c = m.dataset.menu === 'genre' ? keep.length : flags;
      m.classList.toggle('dp-on', c > 0);
      m.querySelector('summary span').textContent = (m.dataset.menu === 'genre' ? 'Genre' : 'More filters') + (c ? ' (' + c + ')' : '');
    });
  }
  function takeOff(k) {
    var v = k.split(':')[1];
    if (k === 'when') st.when = DEF;
    else if (k === 'boro') st.boro = '';
    else if (k === 'venue') st.venue = null;
    else if (k === 'q') { st.q = ''; $('dp-q').value = ''; }
    else if (/^genre/.test(k)) st.genres = st.genres.filter(function (g) { return g !== +v; });
    else st.flags[v] = false;
  }

  // --- list ---
  function drawList() {
    var byNight = {}, nights = [];
    shown.forEach(function (s) { if (!byNight[s.n]) { byNight[s.n] = []; nights.push(s.n); } byNight[s.n].push(s); });
    lastNight = nights[Math.min(nightsOut, nights.length) - 1] || '';
    var out = nights.slice(0, nightsOut).map(function (n) {
      var list = byNight[n], cut = phone() && !whole[n] && list.length > CAP + 5;   // not worth a button for the last few
      return '<h3 class="dp-night">' + esc((n === tonight ? 'Tonight, ' : '') + longDay(n)) + ' <small>' + byNight[n].length + (byNight[n].length === 1 ? ' party' : ' parties') + '</small></h3>' + (cut ? list.slice(0, CAP) : list).map(rowHtml).join('') +
        (cut ? '<button type="button" class="dp-all" data-whole="' + n + '">Show all ' + list.length + ' on ' + esc(fmtDay(n, { weekday: 'long' })) + '</button>' : '');
    });
    listEl.innerHTML = out.join('') || '<p class="dp-empty">No parties match. Try another date or clear a filter.</p>';
    var next = phone() && st.when === 'today' && hasTomorrow();
    $('dp-more').hidden = !next && nights.length <= nightsOut;
    $('dp-more').textContent = next ? 'See tomorrow\'s parties' : 'More nights';
  }
  function hasTomorrow() { var t = addDays(tonight, 1); return P.some(function (s) { return s.n === t && match(s, true); }); }
  function moreNights() {
    if (phone() && st.when === 'today') { st.when = 'tomorrow'; draw(); return toList(); }
    nightsOut += 3; drawList(); drawMap();
  }
  // --- Near me and Drop a pin: each night closest first. Distances are worked out here; the location never leaves the page. ---
  function milesTo(v) {
    var R = Math.PI / 180, a = Math.sin((v.la - near.lat) * R / 2), b = Math.sin((v.lo - near.lng) * R / 2);
    return 7917.6 * Math.asin(Math.sqrt(a * a + Math.cos(near.lat * R) * Math.cos(v.la * R) * b * b));
  }
  function miles(d) { return d < 0.1 ? 'under 0.1 mi' : (d < 10 ? d.toFixed(1) : Math.round(d)) + ' mi'; }
  function byDistance(a, b) {
    if (a.n !== b.n) return a.n < b.n ? -1 : 1;
    var x = V[a.v]._d, y = V[b.v]._d;
    return (x == null) - (y == null) || (x || 0) - (y || 0) || (a.e || 0) - (b.e || 0) || a._i - b._i;
  }
  function note(t) { $('dp-near-note').textContent = t || ''; }
  function nearLabels() {
    var me = $('dp-near'), pin = $('dp-drop'), my = !!near && !near.pin, its = !!near && near.pin;
    me.innerHTML = my ? 'Near you <span aria-hidden="true">✕</span>' : 'Near me';
    pin.innerHTML = picking ? 'Cancel' : its ? 'Near your pin <span aria-hidden="true">✕</span>' : 'Drop a pin';
    if (phone()) { me.textContent = 'Near me'; pin.textContent = picking ? 'Cancel' : its ? 'Your pin' : 'Drop a pin'; }
    pin.classList.toggle('dp-wait', picking);
    $('dp-by-time').setAttribute('aria-pressed', String(!near && !picking));
    [[me, my], [pin, its || picking]].forEach(function (x) { x[0].classList.toggle('on', x[1]); x[0].setAttribute('aria-pressed', String(x[1])); });
  }
  function setNear(pt) {
    var stay = phone() && root.dataset.view === 'map' && !(pt && pt.pin && pinFrom !== 'map');   // asked for on the map: stay there
    near = pt;
    var best = null;
    V.forEach(function (v) { v._d = pt && v.la != null ? milesTo(v) : null; if (v._d != null && (best == null || v._d < best)) best = v._d; });
    recentre = !!pt && best != null && best < 25 && !(stay && pt.pin);   // too far away to be worth moving the map
    stopPicking();
    note(pt ? (best > 25 ? 'The closest venue is ' + miles(best) + ' away. ' : '') + (phone() && !stay ? '' : stay ? 'The list is sorted closest first too.' : 'Each night is sorted closest first.') : '');
    if (pt && !stay && root.dataset.view !== 'list') setView('list'); else draw();
    toList();
  }
  var pinFrom = '';   // the view Drop a pin was tapped in
  function stopPicking() { picking = false; root.classList.remove('dp-picking'); nearLabels(); }
  function pickPin() {
    if (picking) { stopPicking(); note(near && !phone() ? 'Each night is sorted closest first.' : ''); return setView(phone() && pinFrom === 'map' ? 'map' : 'list'); }
    if (near && near.pin) return setNear(null);
    pinFrom = root.dataset.view;
    if (!$('dp-map').offsetWidth) { setView('map'); toList(); }
    if (noMap) return note('The map did not load. Reload the page to drop a pin.');
    picking = true; root.classList.add('dp-picking'); nearLabels(); if (map) map.closePopup(); hideCard();
    note('Tap the map where you want to start from.');
    if ($('dp-map').getBoundingClientRect().top > innerHeight * 0.6) $('dp-map').scrollIntoView({ block: 'center' });
  }
  function findMe() {
    if (near && !near.pin) return setNear(null);
    if (!navigator.geolocation) return note('Your browser can\'t share a location here. Drop a pin instead.');
    $('dp-near').textContent = phone() ? 'Finding…' : 'Finding you…'; note('');
    navigator.geolocation.getCurrentPosition(function (p) { setNear({ lat: p.coords.latitude, lng: p.coords.longitude }); },
      function () { nearLabels(); note('Couldn\'t get your location. Drop a pin instead.'); }, { timeout: 10000, maximumAge: 300000 });
  }

  // --- month ---
  function drawMonth() {
    var by = {}, max = 1, last = tonight;
    P.forEach(function (s) { if (match(s, true)) { (by[s.n] = by[s.n] || []).push(s); } if (s.n > last) last = s.n; });
    if (last > addDays(tonight, 41)) last = addDays(tonight, 41);
    Object.keys(by).forEach(function (k) { max = Math.max(max, by[k].length); });
    var d = addDays(tonight, -((new Date(tonight + 'T12:00:00Z').getUTCDay() + 6) % 7)), out = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(function (x) { return '<span>' + x + '</span>'; });
    for (var first = true; d <= last || new Date(d + 'T12:00:00Z').getUTCDay() !== 1; d = addDays(d, 1)) {
      var list = (by[d] || []).slice().sort(function (a, b) { return (b.w || 0) - (a.w || 0); }), dom = +d.slice(8);
      out.push('<button type="button" data-day="' + d + '" style="--h:' + Math.round(Math.sqrt(list.length / max) * 34) + '"' + (list.length ? '' : ' disabled') + ' aria-label="' + esc(longDay(d) + ', ' + list.length + ' parties') + '"><b>' +
        (first || dom === 1 ? fmtDay(d, { month: 'short', day: 'numeric' }) : dom) + '</b><i>' + (list.length || '') + '<span> ' + (list.length === 1 ? 'party' : list.length ? 'parties' : '') + '</span></i>' +
        list.slice(0, 2).map(function (s) { return '<em>' + esc(s.t) + '</em>'; }).join('') + '</button>');
      first = false;
    }
    $('dp-month').innerHTML = '<h2 class="dp-cal-h">The next six weeks</h2><div class="dp-cal">' + out.join('') + '</div>';
  }

  // --- map: the nights the list is showing, one pin per venue; pins that would overlap are one, with their parties added up ---
  var map = null, asked = false, noMap = false, spots = [], pinOf = {}, hot = null, QUIET = root.dataset.quietMap != null;
  function startMap() {
    asked = true;
    baseMap($('dp-map'), { lat: 40.715, lng: -73.955, zoom: 12, plain: !QUIET }, function (m) {
      map = m;
      map.on('click', function (lat, lng) { hideCard(); if (QUIET) light(null); if (picking) setNear({ lat: lat, lng: lng, pin: true }); });
      map.on('zoomed', drawPins);
      drawMap();
    }, function () { noMap = true; $('dp-map').innerHTML = '<p class="dp-no-map">The map did not load. Every party is still in the list.</p>'; });
  }
  function drawMap() {
    if (!$('dp-map').offsetWidth) return;
    var by = {}, off = 0, days = [], more = false;
    shown.forEach(function (s) {
      if (s.n > lastNight) { more = true; return; }
      if (days.indexOf(s.n) < 0) days.push(s.n);
      if (V[s.v].la == null) off++; else (by[s.v] = by[s.v] || []).push(s);
    });
    days.sort();
    spots = Object.keys(by).map(function (k) { return { k: k, v: V[k], list: by[k] }; }).sort(function (a, b) { return b.list.length - a.list.length; });
    var day = function (n) { return fmtDay(n, { weekday: 'short', month: 'short', day: 'numeric' }); };
    $('dp-map-note').innerHTML = esc((days.length ? day(days[0]) + (days.length > 1 ? ' to ' + day(days[days.length - 1]) : '') + ': ' : '') + spots.length + (spots.length === 1 ? ' venue' : ' venues') + ' on the map.' +
      (off ? ' ' + off + (off === 1 ? ' party has' : ' parties have') + ' no address yet.' : '')) + (more ? ' <button type="button" class="dp-link" data-more>Add more nights</button>' : '');
    if (!map) { if (!asked && window.baseMap) startMap(); return; }
    if (near && recentre) { recentre = false; map.view(near.lat, near.lng, 13); }
    drawPins();
  }
  function drawPins() {
    var groups = [], z = map.zoom(), pins;
    hideCard(); pinOf = {};
    spots.forEach(function (sp) {   // busiest first, so the big rooms gather the small ones around them
      var pt = map.project(sp.v.la, sp.v.lo), g = groups.filter(function (x) { return Math.hypot(x.pt.x - pt.x, x.pt.y - pt.y) < 34; })[0];
      if (g) { g.spots.push(sp); g.n += sp.list.length; } else groups.push({ pt: pt, spots: [sp], n: sp.list.length });
    });
    pins = groups.map(function (g) {
      var one = g.spots.length === 1, v = g.spots[0].v, el = document.createElement('span');
      el.className = 'dp-pin' + (one ? '' : ' dp-many'); el.textContent = g.n;
      g.spots.forEach(function (sp) { pinOf[sp.k] = { el: el, v: v }; });
      return { lat: v.la, lng: v.lo, el: el, size: one ? (g.n > 9 ? 30 : 26) : g.n > 99 ? 42 : 36, title: one ? v.n : g.spots.length + ' venues, ' + g.n + ' parties', click: function () {
        if (picking) return;
        if (!one) {
          var pts = g.spots.map(function (x) { return [x.v.la, x.v.lo]; }), to = Math.min(17, map.fitZoom(pts)), mid = function (i) { var a = pts.map(function (p) { return p[i]; }); return (Math.min.apply(0, a) + Math.max.apply(0, a)) / 2; };
          if (to > z + 0.1) return map.view(mid(0), mid(1), to);   // else they share a building: list them
        }
        var html = g.spots.map(spotHtml).join('');
        if (!phone()) return map.popup(v.la, v.lo, html);
        $('dp-card').innerHTML = '<button type="button" class="dp-x" data-uncard aria-label="Close">✕</button>' + html;
        $('dp-card').hidden = false; $('dp-card').scrollTop = 0;
        if (QUIET) { light(null); lit(el, true); map.above(v.la, v.lo, $('dp-card').offsetHeight + 8); }   // the pin the card is about stands out, clear of the card
      } };
    });
    if (near) { var me = document.createElement('div'); me.className = 'dp-here'; pins.push({ lat: near.lat, lng: near.lng, el: me, size: 20, top: true }); }
    map.pins(pins);
    if (hot != null) light(hot);
  }
  // Pointing at a party in the list (or reaching it with the keyboard) lights up its pin and names the venue. Phones have no
  // pointer and show the list or the map, not both: there, the last party opened in the list is lit when the map comes up.
  function lit(el, on) { var b = el.closest('.bm-pin'); if (b) b.classList.toggle('dp-hot', on); }
  function light(v) {
    all('#dp-map .dp-hot').forEach(function (b) { b.classList.remove('dp-hot'); });
    hot = v;
    if (!map) return;
    var p = v != null && pinOf[v];
    if (!p) return map.point();
    lit(p.el, true);
    map.point(p.v.la, p.v.lo, V[v].n);
  }
  if (QUIET) {
    ['mouseover', 'focusin'].forEach(function (k) {
      listEl.addEventListener(k, function (ev) { var li = ev.target.closest('.dp-row'), v = li && P[+li.dataset.i] ? P[+li.dataset.i].v : null; if (!phone() && v !== hot) light(v); });
    });
    listEl.addEventListener('mouseleave', function () { if (!phone()) light(null); });
    listEl.addEventListener('focusout', function (ev) { if (!phone() && !listEl.contains(ev.relatedTarget)) light(null); });
    listEl.addEventListener('click', function (ev) { var li = phone() && ev.target.closest('.dp-row'); if (li && P[+li.dataset.i]) hot = P[+li.dataset.i].v; });
  }
  function hideCard() { if (!$('dp-card').hidden) { $('dp-card').hidden = true; if (QUIET) light(null); } }
  function spotHtml(sp) {
    var v = sp.v, n = sp.list.length;
    return '<div class="dp-pop"><strong>' + esc(v.n) + '</strong>' + (v.a ? '<br>' + esc(v.a) : '') + '<ul>' + sp.list.slice(0, 6).map(function (s) {
      return '<li><button type="button" data-open="' + s._i + '">' + esc(s.t) + '<small>' + esc(fmtDay(s.n, { weekday: 'short', month: 'short', day: 'numeric' }) + (s.tm ? ', ' + s.tm : '') + (s.te ? ' to ' + s.te : '') + (s.so ? ' · Sold out' : s.p ? ' · ' + s.p : '')) + '</small></button></li>';
    }).join('') + '</ul>' + (n > 6 ? '<button type="button" class="dp-see" data-venue="' + sp.k + '">See all ' + n + ' here</button>' : '') + '</div>';
  }

  // --- everything together; the address keeps the filters, so a filtered page can be shared ---
  function draw(keepNights) {
    if (!D) return;
    if (!keepNights) { nightsOut = st.when === 'all' || st.when === DEF || (phone() && st.when === 'week') ? 2 : 7; whole = {}; }
    shown = P.filter(function (s) { return match(s); });
    if (near) shown.sort(byDistance);
    var any = st.when !== DEF || st.q || st.boro !== '' || st.genres.length || st.venue != null || Object.keys(st.flags).some(function (k) { return st.flags[k]; });
    $('dp-count').textContent = shown.length.toLocaleString() + (shown.length === 1 ? ' party' : ' parties') + (phone() ? '' : (st.venue != null ? ' at ' + V[st.venue].n : '') + (st.when.length === 10 ? ' on ' + longDay(st.when) : ''));   // phones: the tags say it
    $('dp-reset').hidden = !any;
    drawFilters();
    all('[data-genre]').forEach(function (b) { b.setAttribute('aria-pressed', String(st.genres.indexOf(+b.dataset.genre) >= 0)); });
    all('[data-flag]').forEach(function (b) { b.setAttribute('aria-pressed', String(!!st.flags[b.dataset.flag])); });
    drawList(); drawMap(); measure();
    if (root.dataset.view === 'month') drawMonth();
    var h = [];
    if (any && (st.when !== BASE || DEF !== BASE)) h.push('when=' + st.when);
    if (st.boro !== '') h.push('boro=' + D.boros[+st.boro].toLowerCase().replace(/\W+/g, '-'));
    if (st.genres.length) h.push('genre=' + st.genres.map(function (g) { return g < 0 ? 'unlisted' : D.genres[g][0]; }).join(','));
    Object.keys(st.flags).forEach(function (k) { if (st.flags[k]) h.push(k + '=1'); });
    if (st.q) h.push('q=' + encodeURIComponent(st.q));
    if (root.dataset.view !== 'list') h.push('view=' + root.dataset.view);
    try { history.replaceState(history.state, '', h.length ? '#' + h.join('&') : location.pathname + location.search); } catch (e) {}
  }
  function setView(v, quiet) {   // quiet: the caller draws
    root.dataset.view = v; bar.dataset.view = v; place();
    if (picking && v !== 'map' && !$('dp-map').offsetWidth) { stopPicking(); note(''); }
    all('[data-view]').forEach(function (b) { if (b !== root) b.setAttribute('aria-pressed', String(b.dataset.view === v)); });
    measure();
    if (map) map.resize();
    if (D && !quiet) draw(true);
  }
  function readHash() {
    location.hash.slice(1).split('&').forEach(function (kv) {
      var k = kv.split('=')[0], v = decodeURIComponent(kv.split('=')[1] || '');
      if (k === 'when' && /^(all|today|tomorrow|weekend|week|\d{4}-\d\d-\d\d)$/.test(v)) st.when = v;
      else if (k === 'genre') st.genres = v.split(',').reduce(function (a, x) { return a.concat((D.old || {})[x] || x); }, []).map(function (x) { return x === 'unlisted' ? -1 : D.genres.findIndex(function (g) { return g[0] === x; }); }).filter(function (i, n, a) { return (i >= 0 || v.indexOf('unlisted') >= 0) && a.indexOf(i) === n; });
      else if (k === 'boro') { var i = D.boros.findIndex(function (b) { return b.toLowerCase().replace(/\W+/g, '-') === v; }); if (i >= 0) { st.boro = String(i); $('dp-boro').value = st.boro; } }
      else if (k === 'q') { st.q = v.toLowerCase(); $('dp-q').value = v; }
      else if (k === 'view' && /^(map|month)$/.test(v)) root.dataset.view = v;
      else if (/^(free|late|day|phones|young|queer)$/.test(k) && v === '1') st.flags[k] = true;
    });
    // A shared filter without a date was made on the page's usual dates
    if (!/when=/.test(location.hash) && /(genre|boro|q|free|late|day|phones|young|queer)=/.test(location.hash)) st.when = st.q ? 'all' : BASE;
  }
  function reset(quiet) { st = { when: DEF, q: '', boro: '', genres: [], flags: {}, venue: null }; $('dp-q').value = ''; $('dp-boro').value = ''; if (quiet !== true) draw(); }
  function toVenue(i) {
    st.venue = i;
    if (st.when === DEF || phone()) st.when = 'all';
    if (map) map.closePopup();
    setView('list', true); draw();
    if (phone()) toList(); else bar.scrollIntoView({ block: 'start' });
  }

  // The list as text, for a post or a group chat: one line a party, times, price, age, genre, link
  function asText() {
    var out = [], n = '';
    shown.slice(0, 400).forEach(function (s) {
      var v = V[s.v], bits = [(s.tm || 'time TBA') + (s.te ? ' to ' + s.te : ''), s.g.map(function (g) { return D.genres[g][1]; }).join(', '), s.so ? 'Sold out' : s.p, s.a != null ? (s.a ? s.a + '+' : 'All ages') : '', s.pr ? 'Presented by ' + s.pr : '', v.r != null ? D.rules[v.r][0] + ' ([rule](' + D.rules[v.r][2] + '))' : ''];
      if (s.n !== n) { n = s.n; out.push('', '## ' + longDay(n), ''); }
      out.push('* [' + s.t.replace(/[\[\]]/g, '') + '](' + s.u + ') at ' + v.n + (v.b < 5 ? ' (' + D.boros[v.b] + ')' : '') + ' · ' + bits.filter(Boolean).join(' · '));
    });
    return out.join('\n').trim() + '\n\nFrom ' + location.origin + location.pathname + '\n';
  }

  // --- clicks ---
  document.addEventListener('click', function (ev) {
    var t = ev.target.closest('[data-when],[data-wipe],#dp-by-time,#dp-near,#dp-drop,[data-off],[data-genre],[data-flag],[data-day],[data-venue],[data-open],.dp-views button,#dp-reset,#dp-clear,#dp-more,[data-more],[data-whole],[data-uncard],#dp-copy');
    if (!t || !D || t === root) return;
    if (t.id === 'dp-reset' || t.id === 'dp-clear') return reset();
    if (t.dataset.wipe != null) { reset(); return toList(); }
    if (t.id === 'dp-near') return findMe();
    if (t.id === 'dp-drop') return pickPin();
    if (t.id === 'dp-by-time') return near && setNear(null);
    if (t.dataset.when) { st.when = t.dataset.when; st.venue = null; draw(); return toList(); }
    if (t.id === 'dp-more' || t.dataset.more != null) return moreNights();
    if (t.dataset.whole) { whole[t.dataset.whole] = 1; return drawList(); }
    if (t.dataset.uncard != null) return hideCard();
    if (t.id === 'dp-copy') {
      var done = function () { t.textContent = 'Copied'; setTimeout(function () { t.textContent = 'Copy this list'; }, 1600); };
      if (navigator.clipboard) navigator.clipboard.writeText(asText()).then(done, function () {});
      return;
    }
    if (t.parentNode.className === 'dp-views') { setView(t.dataset.view); return toList(); }
    if (t.dataset.open != null) { var s = P[+t.dataset.open]; return panel && panel.open(cardFor(s)); }
    if (t.dataset.venue != null) {
      ev.preventDefault();
      var box = t.closest('.ev-panel'), to = +t.dataset.venue;
      if (!box) return toVenue(to);
      window.addEventListener('popstate', function () { setTimeout(function () { toVenue(to); }, 60); }, { once: true });   // closing the details goes back one step first
      return box.close();
    }
    if (t.dataset.day) { st.when = t.dataset.day; setView('list', true); draw(); return phone() ? toList() : $('dp-count').scrollIntoView({ block: 'center' }); }
    if (t.dataset.off) takeOff(t.dataset.off);
    else if (t.dataset.genre != null) { var g = +t.dataset.genre, at = st.genres.indexOf(g); if (at < 0) st.genres.push(g); else st.genres.splice(at, 1); }
    else if (t.dataset.flag) st.flags[t.dataset.flag] = !st.flags[t.dataset.flag];
    draw();
    if (t.dataset.off) toList();
  });
  var was = '';
  $('dp-open-sheet').addEventListener('click', function () { if (D && !sheet.open) { was = location.hash; sheet.showModal(); } });
  sheet.addEventListener('click', function (ev) { if (ev.target === sheet || ev.target.closest('[data-shut]')) shut(); });
  sheet.addEventListener('close', function () { if (location.hash !== was) toList(); });
  mq.addEventListener('change', function () { place(); nearLabels(); measure(); draw(true); });
  window.addEventListener('resize', measure);
  var typing = 0;
  $('dp-q').addEventListener('input', function () { clearTimeout(typing); var v = this.value; typing = setTimeout(function () { st.q = v.trim().toLowerCase(); if (st.q && st.when === DEF) st.when = 'all'; draw(); toList(); }, 160); });
  // one menu at a time; a click elsewhere or Esc closes it
  document.addEventListener('click', function (ev) { if (!phone()) all('.dp-menu[open]').forEach(function (m) { if (!m.contains(ev.target)) m.open = false; }); });
  document.addEventListener('keydown', function (ev) { if (ev.key === 'Escape' && picking) pickPin(); if (ev.key === 'Escape' && !phone()) all('.dp-menu[open]').forEach(function (m) { m.open = false; m.querySelector('summary').focus(); }); });
  $('dp-boro').addEventListener('change', function () { st.boro = this.value; draw(); });

  // --- the picture row (EDM): arrows, and a card opens the same details as its line in the list ---
  var car = $('ch-carousel');
  if (car) {
    [['ch-prev', -1], ['ch-next', 1]].forEach(function (x) { $(x[0]).addEventListener('click', function () { car.scrollBy({ left: x[1] * Math.max(260, car.clientWidth * 0.8), behavior: 'smooth' }); }); });
    car.addEventListener('click', function (ev) {
      var a = ev.target.closest('a'), s = a && D && panel && !ev.metaKey && !ev.ctrlKey && P.filter(function (s) { return s.u === a.getAttribute('href') && !over(s); })[0];
      if (s) { ev.preventDefault(); panel.open(cardFor(s)); }
    });
  }

  // --- the details panel the other pages use (event_panel.py) ---
  var panel = null, hold = document.createElement('div');
  hold.hidden = true;
  function partyOf(li) { return P[+li.getAttribute('data-i')]; }
  function link(li) { return li.querySelector('h4 a'); }
  function cardFor(s) {   // a party that isn't in the drawn list still needs a card for the panel
    var li = listEl.querySelector('.dp-row[data-i="' + s._i + '"]');
    if (!li) { hold.innerHTML = rowHtml(s); root.appendChild(hold); li = hold.firstChild; }
    return li;
  }
  function info(li) {
    var s = partyOf(li), v = V[s.v], r = v.r != null ? D.rules[v.r] : null, facts = s.g.map(function (g) { return D.genres[g][1]; });
    if (s.a != null) facts.push(s.a === 0 ? 'All ages' : s.a + '+');
    if (s.pr) facts.push('Presented by ' + s.pr);
    var here = phone() ? P.filter(function (x) { return x.v === s.v && !over(x); }).length : 0;
    return { title: s.t, epoch: s.e || 0, endEpoch: s.x || 0, iso: s.n, when: (s.tm || 'time TBA') + (s.te ? ' to ' + s.te : ''), venue: v.n, url: s.u, lat: v.la || 0, lng: v.lo || 0,
      price: s.so ? 'Sold out' : s.p || '', paid: !s.f && !s.so, cal: true, slug: s.pg != null ? D.pages[s.pg] : '', sharePage: !!s.sp, pic: !!s.i, night: s.ni || 0, about: s.d || '', altHTML: esc(facts.join(' · ')),
      noteHTML: r ? '<p class="ev-alt">' + esc(r[1]) + ' <a href="' + esc(r[2]) + '" target="_blank" rel="noopener">The venue\'s rule</a></p>' : '',
      whereHTML: (v.p ? '<a class="venue-link" href="' + esc(v.p) + '">' + esc(v.n) + '</a>' : esc(v.n)) + (v.a ? ' · ' + esc(v.a) : '') +
        (here > 1 ? '<br><button type="button" class="dp-here-too" data-venue="' + s.v + '">See all ' + here + ' parties here</button>' : '') };
  }
  document.addEventListener('DOMContentLoaded', function () {
    if (D) drawMap();   // the data can get here before map.js
    if (!window.eventPanel) return;
    var starOf = function (li) { return li.querySelector('.ev-star') || cardFor(partyOf(li)).querySelector('.ev-star'); };
    panel = eventPanel({ card: '.dp-row', root: function () { return new URL('../', location.href); }, link: link,
      opens: function (li, el) { return !!el.closest('h4 a'); }, ready: function (li) { return !!(D && partyOf(li)); }, key: function (li) { return li.getAttribute('data-i'); },
      sameDay: function (iso) {    // every party that night, drawn or not: a stand-in is enough to read its details
        return shown.filter(function (s) { return s.n === iso && !s.so; }).map(function (s) { var li = document.createElement('article'); li.setAttribute('data-i', s._i); return li; });
      },
      at: function (li) { var s = partyOf(li), v = V[s.v]; return { epoch: s.e || 0, lat: v.la || 0, lng: v.lo || 0 }; }, info: info,
      dayWord: function (iso, epoch) { return evDayWord(iso, epoch, tonight, TZ); },
      saved: function (li) { return starOf(li).getAttribute('aria-pressed') === 'true'; }, save: function (li) { starOf(li).click(); } });
  });

  function ready(d) {
    D = d; P = d.parties; V = d.venues;
    P.forEach(function (s, i) { s._i = i; });
    if (DEF !== BASE && !P.some(function (s) { return s.n === tonight && !over(s); })) st.when = DEF = BASE;   // nothing on tonight
    readHash();
    setView(root.dataset.view, true);
    draw();
    window.addEventListener('hashchange', function () { root.dataset.view = 'list'; reset(true); readHash(); setView(root.dataset.view, true); draw(); });
  }
  place(); measure();
  all('.ch-qk[data-when]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.dataset.when === st.when)); });
  var inline = $('dp-data');
  if (inline) ready(JSON.parse(inline.textContent));
  else fetch(root.dataset.src).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(ready)
    .catch(function () { $('dp-count').textContent += '. Reload to filter.'; });
})();
</script>""")
