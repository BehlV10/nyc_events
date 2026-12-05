"""Which events belong on /edm/ and their music style. The page itself is drawn by comedy_hub.py
(profile "edm"), the same layout as /comedy/ and /music/.
"""
import re

_EDM_NON_WORDS = re.compile(
    r'(?i)\b(workshop|lesson|class|watch party|bake off|drag brunch|trivia|board game|book club|storytime|puppet|for littles|lego build)\b'
)
_EDM_TITLE_EXCLUSIONS = re.compile(
    r'(?i)\b(open mic|comedy|podcast|tribute band|karaoke|jazz night|blues jam|acoustic session|open jam)\b'
)
# Socials, crawls and food/art evenings that feeds file as "clubbing" because they say "party".
# They stay on the main calendar; the EDM page is DJ and dance nights only.
_EDM_NOT_A_CLUB_NIGHT = re.compile(
    r'(?i)\b(speed[- ]?dating|singles|mix\s*(?:&|and)\s*mingle|mixer|meetup|(?:bar|pub|club|santa|sweater)\s+crawl|'
    r'crawl\b|tasting|raclette|cheese|cocktail\s+(?:party|evening)|art\s+and\s+cocktail|dinner\s+party|'
    r'pottery|paint\s*(?:&|and)\s*(?:sip|vibe)|sip\s*(?:&|and)\s*paint|pj\s+party|pajama|volunteers?|clothing\s+swap|'
    r'walk|end\s+of\s+year\s+party|members\s+welcome|peer\s+mentor)\b'
)
# Malls, museums and kids' venues don't host club nights, whatever the feed's category says.
_EDM_NOT_CLUB_VENUES = re.compile(r'(?i)\b(museum|moma|shopping\s+center|kings\s+plaza|mall|cheese\s+shop|caterers)\b')

_EDM_SUBGENRE_PATTERNS = [
    ('techno', '⚡ Techno', '⚡', re.compile(r'(?i)\b(techno|acid\s+techno|hard\s+techno|industrial(\s+dance|\s+techno)?|ebm\b|dark\s+techno|minimal\s+techno)\b')),
    ('house', '🎛️ House', '🎛️', re.compile(r'(?i)\b(house\s+music|tech\s+house|deep\s+house|afro\s+house|acid\s+house|disco\s+house|prog(ressive)?\s+house|chicago\s+house|house\s+party)\b')),
    ('bass', '🔊 Bass & D&B', '🔊', re.compile(r'(?i)\b(drum\s*(&|and)\s*bass|\bdnb\b|\bd&b\b|dubstep|riddim|breakbeat|bass\s+music|jungle|bass\s+house|heavy\s+bass|bass[- ]filled|bass\s+drops?|future\s+bass|melodic\s+bass|midtempo|uk\s+garage|\bukg\b)\b')),
    ('synth', '🌌 Synth & Darkwave', '🌌', re.compile(r'(?i)\b(synthwave|darkwave|electro|electropop|modular\s+synth|synthesizer|vaporwave|ebm|cyberpunk)\b')),
    ('latin', '🌴 Latin & Reggaeton', '🌴', re.compile(r'(?i)\b(reggaeton|perreo|latin|salsa|bachata|dembow|cumbia|afrobeats?|amapiano|soca)\b')),
    ('hiphop', '🎤 Hip-Hop & R&B', '🎤', re.compile(r'(?i)\b(hip[- ]?hop|r&b|rnb|trap|drill)\b')),
    ('club', '🪩 DJ Sets & Dance', '🪩', re.compile(r'(?i)\b(dj\s+(set|night|party|session|lineup|residency)|dance\s+party|club\s+night|all-night\s+dance|rave\b|boiler\s+room|turntablism|guest\s+dj|resident\s+dj|producer.{0,30}\bdj\b|\bdj\b.{0,30}producer|\bb2b\b|open\s+to\s+close)\b')),
]

BIG_ROOMS = ("avant gardner", "brooklyn mirage", "kings hall", "the great hall", "knockdown center", "brooklyn storehouse",
             "terminal 5", "brooklyn steel", "hammerstein", "webster hall", "nebula", "marquee",
             "superior ingredients", "under the k bridge", "pier 17", "barclays center", "madison square garden",
             "brooklyn paramount", "forest hills stadium", "racket", "palladium")
# The biggest of those rooms rank first in the "Big Shows" row (port of boston_events#224).
HEADLINE_ROOMS = ("avant gardner", "brooklyn mirage", "kings hall", "knockdown center", "brooklyn storehouse",
                  "brooklyn paramount", "barclays center", "madison square garden", "forest hills stadium", "pier 17")
# Nightclubs on that list: they book big DJs but also nightly regulars, so a night there makes the
# "Big Shows" row only with a picture and a $25+ ticket (comedy_hub PROFILES["edm"]["feat_small_room_price"]).
CLUB_ROOMS = ("nebula", "marquee", "superior ingredients")


# Rooms that only book this kind of night
_EDM_VENUES = (
    "nowadays", "elsewhere", "knockdown center", "bossa nova civic club", "good room",
    "h0l0", "public records", "basement", "mirage", "avant gardner", "brooklyn storehouse",
    "signal", "paragon", "le bain", "marquee", "superior ingredients", "silo brooklyn",
    "gabriela", "musica", "market hotel", "trans-pecos", "jupiter disco", "c'mon everybody",
    "the sultan room", "mood ring",
)
_NOT_EDM_CATEGORIES = ("comedy", "family", "theater", "sports", "books", "art", "markets", "services", "dance class", "tech", "deals",
                       "experiences")
_NOT_EDM_GENRES = ("jazz_blues", "folk_trad", "classical")
CARD_LIMIT = 1500  # about three weeks of the 35-day calendar


def is_edm_event(e):
    title = (e.get("name") or "").strip()
    venue = (e.get("venue") or e.get("_source_venue") or "").lower()
    cat = (e.get("category") or "").lower()
    if cat in _NOT_EDM_CATEGORIES or _EDM_NON_WORDS.search(title) or _EDM_TITLE_EXCLUSIONS.search(title):
        return False
    if e.get("genre") in _NOT_EDM_GENRES:
        return False
    if e.get("genre") != "electronic" and (_EDM_NOT_A_CLUB_NIGHT.search(title) or _EDM_NOT_CLUB_VENUES.search(venue)):
        return False
    if e.get("genre") == "electronic" or cat == "clubbing":
        return True
    text = f"{title} {e.get('description') or ''}"
    return any(rx.search(text) for k, _l, _e, rx in _EDM_SUBGENRE_PATTERNS if k not in ("latin", "hiphop")) or any(v in venue for v in _EDM_VENUES)


_DJ_WORDS = re.compile(r"(?i)\b(dj|b2b|djs|all night long|extended set)\b")


def is_dj_night(e, big_room=False):
    """For the "Big Shows" row: a DJ or electronic show, not something else that landed on /edm/ (a museum
    cocktail evening, a jazz set at a listening bar, a talk). A non-electronic genre is out; with no genre,
    a big room, one of the EDM-only rooms or DJ words in the title will do."""
    genre = e.get("genre")
    if genre:
        return genre == "electronic"
    if big_room:
        return True
    title = e.get("name") or ""
    venue = (e.get("venue") or e.get("_source_venue") or "").lower()
    return (bool(_DJ_WORDS.search(title)) or any(v in venue for v in _EDM_VENUES)
            or any(rx.search(title) for k, _l, _e, rx in _EDM_SUBGENRE_PATTERNS if k not in ("latin", "hiphop")))


def _vibe(e):
    text = f"{e.get('name') or ''} {e.get('venue') or ''} {e.get('description') or ''}"
    for key, label, emoji, rx in _EDM_SUBGENRE_PATTERNS:
        if rx.search(text):
            return key, label.split(" ", 1)[1], emoji
    return "club", "DJ Sets & Dance", "🪩"
