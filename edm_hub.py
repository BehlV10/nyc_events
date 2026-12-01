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

_EDM_SUBGENRE_PATTERNS = [
    ('techno', '⚡ Techno', '⚡', re.compile(r'(?i)\b(techno|acid\s+techno|hard\s+techno|industrial(\s+dance|\s+techno)?|ebm\b|dark\s+techno|minimal\s+techno)\b')),
    ('house', '🎛️ House', '🎛️', re.compile(r'(?i)\b(house\s+music|tech\s+house|deep\s+house|afro\s+house|acid\s+house|disco\s+house|prog(ressive)?\s+house|chicago\s+house|house\s+party)\b')),
    ('bass', '🔊 Bass & D&B', '🔊', re.compile(r'(?i)\b(drum\s*(&|and)\s*bass|\bdnb\b|\bd&b\b|dubstep|riddim|breakbeat|bass\s+music|jungle|bass\s+house)\b')),
    ('synth', '🌌 Synth & Darkwave', '🌌', re.compile(r'(?i)\b(synthwave|darkwave|electro|electropop|modular\s+synth|synthesizer|vaporwave|ebm|cyberpunk)\b')),
    ('latin', '🌴 Latin & Reggaeton', '🌴', re.compile(r'(?i)\b(reggaeton|perreo|latin|salsa|bachata|dembow|cumbia|afrobeats?|amapiano|soca)\b')),
    ('hiphop', '🎤 Hip-Hop & R&B', '🎤', re.compile(r'(?i)\b(hip[- ]?hop|r&b|rnb|trap|drill)\b')),
    ('club', '🪩 DJ Sets & Dance', '🪩', re.compile(r'(?i)\b(dj\s+(set|night|party|session|lineup|residency)|dance\s+party|club\s+night|all-night\s+dance|rave\b|boiler\s+room|turntablism|guest\s+dj|resident\s+dj)\b')),
]

BIG_ROOMS = ("avant gardner", "brooklyn mirage", "kings hall", "the great hall", "knockdown center", "brooklyn storehouse",
             "terminal 5", "brooklyn steel", "hammerstein", "webster hall", "nebula", "marquee",
             "superior ingredients", "under the k bridge", "pier 17", "barclays center", "madison square garden",
             "brooklyn paramount", "forest hills stadium", "racket", "palladium")


# Rooms that only book this kind of night
_EDM_VENUES = (
    "nowadays", "elsewhere", "knockdown center", "bossa nova civic club", "good room",
    "h0l0", "public records", "basement", "mirage", "avant gardner", "brooklyn storehouse",
    "signal", "paragon", "le bain", "marquee", "superior ingredients", "silo brooklyn",
    "gabriela", "musica", "market hotel", "trans-pecos", "jupiter disco", "c'mon everybody",
    "the sultan room", "mood ring",
)
_NOT_EDM_CATEGORIES = ("comedy", "family", "theater", "sports", "books", "art", "markets", "services", "dance class", "tech", "deals")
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
    if e.get("genre") == "electronic" or cat == "clubbing":
        return True
    text = f"{title} {e.get('description') or ''}"
    return any(rx.search(text) for k, _l, _e, rx in _EDM_SUBGENRE_PATTERNS if k not in ("latin", "hiphop")) or any(v in venue for v in _EDM_VENUES)


def _vibe(e):
    text = f"{e.get('name') or ''} {e.get('venue') or ''} {e.get('description') or ''}"
    for key, label, emoji, rx in _EDM_SUBGENRE_PATTERNS:
        if rx.search(text):
            return key, label.split(" ", 1)[1], emoji
    return "club", "DJ Sets & Dance", "🪩"
