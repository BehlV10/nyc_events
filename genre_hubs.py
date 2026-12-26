"""Which shows belong on /rock/ and /folk/, and their style. guide_hubs.py has the pages' settings (SPECS) and comedy_hub.py draws
them, like /jazz/ and /metal/. The Music page's genre filter goes by the same genre (template.event_genre), so its numbers agree.

A show's genre comes from its source, or is worked out in scrapers.infer_music_genre. When nothing says, it has none: "Rock & Indie"
used to be the guess, and two thirds of the rock shows were karaoke, sake tastings and holiday lights.
"""
import re

_CATS = ("music", "clubbing")

# Rooms that book folk or country and little else
_FOLK_ROOMS = re.compile(r"(?i)\bjalopy\b|skinny dennis|postcrypt|irish arts center|irish center")
# The Jalopy's school: eight weeks of banjo isn't a show
_LESSON = re.compile(r"(?i)\b(?:four|five|six|eight|ten|\d+)[- ]week|\bbeginn(?:er|ing)\b|\bintermediate\b|\badvanced\b|\blevel\b|\bfrom scratch\b|\bclass(?:es)?\b|\bintroduction to\b|\bintro to\b|"
                     r"ukulele club|\bbandcamp\b|ear training|string band \(|singing bluegrass|\bworkshop\b|\blessons?\b|song ?writer circle|producers? meet")
_BIG_ROOMS = re.compile(r"(?i)madison square|barclays|radio city|beacon theat|brooklyn paramount|terminal 5|irving plaza|webster hall|brooklyn steel|music hall of williamsburg|bowery ballroom|forest hills|prudential|ubs arena|sony hall|gramercy")
_FOLK = re.compile(
    r"(?i)\b(?:(?<!grown )folk(?! art|us\b)\w*|bluegrass|newgrass|americana|celtic|irish (?:trad\w*|music|sessions?|session|tunes|songs?|folk)|(?:trad|irish|scottish|cape breton|old[- ]time) (?:\w+ ){0,2}sessions?|"
    r"traditional (?:(?:irish|celtic|scottish|american|appalachian|folk)\b|musicianship)|seisi[uú]n|c[eé]il[ií]d?h?|fiddl(?:e|es|ing)|banjos?|mandolin|old[- ]time(?:y| music)?|string ?band|sea shant\w+|ch?ant(?:e?y|ies) sing|appalachian?|"
    r"roots (?:music|band|rock|jam)|honky[- ]?tonk\w*|country (?:artist|singer|music|songwriter|band|star|night|rock|duo|trio|legend)|outlaw country|alt[- ]country|singer[-/ ]+song ?wri?ter\w*|song ?writers?(?:'|’)? (?:in the round|night|circle|showcase)|songwriters|"
    r"woody guthrie|john prine|townes van zandt|doc watson|hank williams)\b")
# Said of a pop singer as often as a folk one
_WEAK = re.compile(r"(?i)^(?:singer|songwriter|folk(?:s|lore))")
_NOT_FOLK = re.compile(r"(?i)\b(?:folk danc\w*|exhibitions?|crafting|karaoke|trivia|pub quiz|bingo|comedy|candlelight|cover band|school of rock)\b")

_NOT_ROCK = re.compile(
    r"(?i)karaoke|karovation|\bpoetry\b|\bqueeraoke\b|\bquiz\b|\btrivia\b|\bbingo\b|\bopen mic\b|\bcomedy\b|\bdrag\b|lesque\b|\bcabaret\b|watch party|\bcareer summit\b|\(\d{4}\)\s*$|vinyl night|listening party|"
    r"\bgospel choir\b|\ba cappella\b|\bamapiano\b|reggaet[oó]n|\bbailable\b|\bk-?pop\b|\bfunk fest\b|romeo (?:&|and) juliet|^frozen$|\bgift card\b|open for bowling|bowling lane|\bfamily bowl\b|love (?:&|and) lights|\bsheet metal\b|\btalk [|I] |\bpaperweight\b|"
    r"\bgame show\b|\baerobi|\bsong lab\b|\bball ?drop\b|@ hard rock\b|exploring the neighborhood|making music from our|"
    r"\bmulaney\b|\bseinfeld\b|\bbushnell\b|\bpalahniuk\b|\bkiriakou\b|\bmeladze\b|\bfred hammond\b|\bimran khan\b|\bwonho\b|"   # comics, writers and other singers at the big rooms, whose ticket sites say rock
    r"\bcandlelight\b|with the stars\b|\bsoca\b|\breggae\b|\bwailer|\bdance party\b|\bspeed dating\b|\bhip[- ]?hop\b|\bhonors mlk\b|\bshoot your shot\b|\bhot in herre\b|singer[- /]songwriter night")

_STYLES = {
    "folk": (("irish", "Irish & Celtic", "music"), ("bluegrass", "Bluegrass & old-time", "music"), ("country", "Country & Americana", "music"),
             ("songwriter", "Singer-songwriters", "mic"), ("other", "Folk & acoustic", "music")),
    "rock": (("punk", "Punk, emo & metal", "music"), ("tribute", "Tributes & cover bands", "music"), ("jam", "Jam bands", "music"), ("other", "Rock & indie", "music")),
}
_READS = {
    "folk": tuple((k, re.compile(rx, re.I)) for k, rx in (
        ("irish", r"\birish|celtic|\bireland|seisi[uú]n|c[eé]il[ií]|scottish|cape breton|\btrad\b|traditional session"),
        ("bluegrass", r"bluegrass|newgrass|old[- ]time|string ?band|banjo|fiddle|appalach"),
        ("country", r"\bcountry\b|americana|honky|\broots\b|hank williams"),
        ("songwriter", r"song ?writ"))),
    "rock": tuple((k, re.compile(rx, re.I)) for k, rx in (
        ("jam", r"\bjam ?bands?\b|\bhippie hour|\bgrateful dead\b|\bphish\b|\bare dead\b"),
        ("tribute", r"\btribute\b(?! to (?:the )?(?:victims|life))|\bcover(?:s| band)\b|\bthe music of\b|\brecreating\b"),
        ("punk", r"\bpunk\b|\bhardcore\b|\bemo\b|\bscreamo\b|\bska\b|\bmetal\b|metalcore|deathcore|\bdoom\b|\bthrash|\bsludge|grindcore|\bstoner"))),
}


def styles(page):
    return _STYLES[page]


def _title(e):
    return e.get("name") or e.get("title") or ""


def _about(e):
    return f"{e.get('description') or ''} {e.get('about') or ''}"


def folk_said(title, about=""):
    """Does the listing say it's folk, Irish, bluegrass or country? A long write-up names many things, so one word deep in it isn't enough."""
    if _FOLK.search(title or ""):
        return True
    said = {m.group(0).lower(): m.start() for m in reversed(list(_FOLK.finditer(about or "")))}
    strong = [at for w, at in said.items() if not _WEAK.search(w)]
    return bool(strong and (len(said) > 1 or min(strong) < 300))


def tidy(e, g):
    """The genre worked out so far, or None where the title says it's something else."""
    title = _title(e)
    if (g == "folk_trad" and _NOT_FOLK.search(title)) or (g == "rock_indie" and _NOT_ROCK.search(title)):
        return None
    return g


def belongs(page, e):
    """page: "rock" or "folk"."""
    from template import event_genre
    return (e.get("category") or "") in _CATS and event_genre(e) == {"rock": "rock_indie", "folk": "folk_trad"}[page] and not _LESSON.search(_title(e))


def style_of(page):
    def style(e):
        text = f"{_title(e)} {_about(e)[:300]}" + (f" {e.get('venue') or ''}" if page == "folk" else "")
        k = next((k for k, rx in _READS[page] if rx.search(text)), "")
        if not k and page == "folk" and _BIG_ROOMS.search(e.get("venue") or "") and not _FOLK.search(text):
            return "country"   # a ticket site's word alone: at the big rooms that's nearly always a country act
        return k or "other"
    return style
