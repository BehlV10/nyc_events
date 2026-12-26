"""The workout studios this site knows: the part of studio_classes.py that differs between the Boston and New York sites.

A brand on a shared booking system is one row (its locations come from the system); the rest are listed place by place."""
import re
from datetime import date

import nyc_geo

CITIES = (("manhattan", "Manhattan"), ("brooklyn", "Brooklyn"), ("queens", "Queens"), ("bronx", "The Bronx"), ("staten_island", "Staten Island"))
# How people type a brand when it isn't how the studio writes it
ALIASES = {"CycleBar": "cycle bar", "CorePower Yoga": "core power cpy", "[solidcore]": "solid core", "SoulCycle": "soul cycle", "JETSET Pilates": "jet set", "BODYROK – Chelsea": "body rok bodyrock",
           "BODYROK – Downtown Brooklyn": "body rok bodyrock", "New York Pilates": "nyp", "Physique 57": "physique57 p57", "SotoMethod": "soto method", "Body & Pole": "body and pole dance", "BollyX – Chelsea": "bolly x bollywood dance fitness", "Steps on Broadway": "steps nyc",
           "305 Fitness": "305fitness", "Fhitting Room": "fitting room", "Movement": "the cliffs climbing"}
# /classes/, in this city's words
PAGE = {"title": "NYC Classes Today: Dance, Yoga, Pilates, Cycling & Strength",
        "description": "Dance, yoga, Pilates, cycling and strength classes in New York City by day and time, at {n} studios including Barry's, SoulCycle, SLT, CorePower Yoga and "
                       "Steps on Broadway. Follow the locations you go to and their classes show up in your feed.",
        "list": "New York City dance and workout studios", "place": "Borough", "what": "dance, yoga, Pilates, cycling and strength classes"}

STATE = "NY"
BRAND_PAGES = {"corepower": "https://www.corepoweryoga.com/yoga-studios/ny/new-york-city/"}


def near(lat, lng):
    """In the five boroughs. Their systems also list Hoboken and Long Island."""
    return nyc_geo.borough_at(float(lat), float(lng)) is not None


def city_key(city, address="", lat=None, lng=None):
    return nyc_geo.borough_at(float(lat), float(lng)) or "other"


def hood_of(lat, lng):
    import neighborhood_pages as NP
    return next((NP.area_info(a)["name"] for a in NP.areas_of({}, {"lat": lat, "lng": lng}) if NP.area_info(a)), "")


def event_place(e):
    """(borough, neighborhood) of a class that's on the calendar, ("", "") outside the city or when we can't tell."""
    import neighborhood_pages as NP
    import template
    city = template._event_city(e.get("venue"), e.get("_source_venue"), event=e)
    return (city, next(iter(NP.area_names(e)), "")) if city in dict(CITIES) else ("", "")


def address_of(street, town, lat, lng):
    """ "201 east 67th Street", "NY" -> "201 East 67th Street, New York". In Queens the part of it is the town."""
    borough = city_key(town, lat=lat, lng=lng)
    town = {"manhattan": "New York", "brooklyn": "Brooklyn", "bronx": "Bronx", "staten_island": "Staten Island"}.get(borough) or town.strip().title()
    street = re.sub(r"(?<![\w'-])[a-z]+\b", lambda m: m.group(0).capitalize(), re.sub(r"\s+", " ", street).strip(" .,"))
    street = re.sub(r"(?i),? *(?:brooklyn|new york)$", "", street)
    return f"{re.sub(r'(\d)(St|Nd|Rd|Th)\b', lambda m: m.group(1) + m.group(2).lower(), street)}, {town}"


def place_name(name):
    """A location without the city in front: "New York | Upper East Side | 67th Street" is "Upper East Side, 67th Street". SLT's "E 67" is "East 67th Street"."""
    parts = [p for p in re.split(r"\s*\|\s*", re.sub(r"\s+-\s+NYC$|^NYC\s+-\s+", "", name.strip())) if p]
    if len(parts) > 1 and re.fullmatch(r"(?i)new york(?: city)?|brooklyn|manhattan|queens", parts[0]):
        parts = parts[1:]
    text = ", ".join(parts)
    m = re.fullmatch(r"NY-.*\((.+)\)", text)
    text = m.group(1) if m else text
    m = re.fullmatch(r"([EW]) (\d+)", text)
    if m:
        n = int(m.group(2))
        end = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{'East' if m.group(1) == 'E' else 'West'} {n}{end} Street"
    return {"Noho": "NoHo", "Nomad": "NoMad"}.get(text, text)


# Brands on Mariana Tek: site name, brand, what it is, the class type when a title doesn't say, booking page
MARIANA = (
    ("barrysbootcamp", "Barry's", "Run & lift studio", "strength class", "https://www.barrys.com/studios"),
    ("slt", "SLT", "Megaformer Pilates studio", "pilates class", "https://sltnyc.com/"),
    ("sotomethod", "SotoMethod", "HIIT & Pilates studio", "strength class", "https://www.sotomethod.com/"),
    ("305fitness", "305 Fitness", "Dance cardio studio", "dance class", "https://www.305fitness.com/book-a-class"),
    ("barmethod", "The Bar Method", "Barre studio", "pilates class", "https://barmethod.com/"),
    ("pvolve", "Pvolve", "Low-impact strength studio", "strength class", "https://www.pvolve.com/"),
    ("aarmy", "AARMY", "Cycling & boot camp studio", "strength class", "https://aarmy.com/"),
    ("fhittingroom", "Fhitting Room", "HIIT & kettlebell studio", "strength class", "https://www.fhittingroom.com/uws-booking/"),
)
# Xponential brands: members' site, brand, kind, class type
XPONENTIAL = (
    ("members.cyclebar.com", "cyclebar", "CycleBar", "Cycling studio", "cycling class"),
    ("members.rumbleboxinggym.com", "rumble", "Rumble Boxing", "Boxing studio", "boxing class"),
    ("members.clubpilates.com", "clubpilates", "Club Pilates", "Reformer Pilates studio", "pilates class"),
    ("members.purebarre.com", "purebarre", "Pure Barre", "Barre studio", "pilates class"),
)
# CorePower Yoga: place, address, borough, (lat, lng), its page under BRAND_PAGES, its center in the booking system
COREPOWER = (
    ("Bryant Park", "24 West 40th Street, New York", "manhattan", (40.75250, -73.98329), "bryant-park", "9de62159-4104-4a21-9bfa-e876ad3785c3"),
    ("Downtown Brooklyn", "420 Albee Square W, Brooklyn", "brooklyn", (40.69122, -73.98350), "downtown-brooklyn", "c7f13d30-27c0-46e3-8622-5bdb6f3eb63c"),
    ("East Village", "502 East 14th Street, New York", "manhattan", (40.73003, -73.97980), "east-village", "4ece07de-9d5d-4d3f-81f0-83b5079749a2"),
    ("Flatiron", "32 West 18th Street, New York", "manhattan", (40.73910, -73.99378), "flatiron", "ff7161ef-b81c-4d89-b496-e235632c0697"),
    ("Gramercy", "301 3rd Avenue, New York", "manhattan", (40.73892, -73.98270), "gramercy", "8ca1b094-d68c-4d49-a397-555ad33f7547"),
    ("Long Island City", "23-15 44th Road, Long Island City", "queens", (40.74833, -73.94696), "long-island-city", "10d71f7f-0d8c-435d-aa8f-e61ab9de0909"),
    ("Midtown East", "212 East 57th Street, New York", "manhattan", (40.75968, -73.96700), "midtown-east", "5033bece-6e13-440e-b7a4-63da458fabcc"),
    ("NoHo", "59 Bleecker Street, New York", "manhattan", (40.72616, -73.99479), "noho", "d7c59ca9-0fee-403f-8242-b0572256f03f"),
    ("NoMad", "29 West 30th Street, New York", "manhattan", (40.74680, -73.98790), "nomad", "a87c663f-9e72-4368-bb14-b742e99484e2"),
    ("Park Slope", "342 Flatbush Avenue, Brooklyn", "brooklyn", (40.67603, -73.97190), "park-slope", "0e6c9cfd-e119-463c-8979-1847239b66b2"),
    ("Rockefeller Center", "12 West 48th Street, New York", "manhattan", (40.75756, -73.97906), "rock-center", "75e68ec0-686d-4267-b6ce-bd563a851eb3"),
    ("The Village", "56 West 8th Street, New York", "manhattan", (40.73303, -73.99890), "the-village", "a2c9dcd1-5f37-427f-9a19-c9bb7514ca35"),
    ("Tribeca", "25 Hudson Street, New York", "manhattan", (40.71674, -74.00930), "tribeca", "321c94e2-3b84-45cb-a554-c1a5d6f23973"),
    ("UES, 85th & Lex", "1253 Lexington Avenue, New York", "manhattan", (40.77849, -73.95613), "ues-85th-and-lex", "5a4ada93-97eb-4321-94a2-4f86d72ebca8"),
    ("UWS, 70th & Broadway", "2030 Broadway, New York", "manhattan", (40.77668, -73.98179), "uws-70th-and-broadway", "85279c78-d7ca-4eab-b9a8-ce252d1df032"),
    ("Williamsburg", "159 North 4th Street, Brooklyn", "brooklyn", (40.71586, -73.95870), "williamsburg", "7fa06869-2a51-4c43-8fab-93bd34a99c17"),
)
SOLIDCORE_SITE = 847299   # its New York site in the booking system
# [solidcore]: place, address, borough, (lat, lng), its page under /studios/, its location number
SOLIDCORE = (
    ("Chelsea", "155 West 23rd Street, New York", "manhattan", (40.74361, -73.99433), "chelsea", 2),
    ("Downtown Brooklyn", "219 Livingston Street, Brooklyn", "brooklyn", (40.68941, -73.98501), "downtown-brooklyn", 14),
    ("DUMBO", "117 Adams Street, Brooklyn", "brooklyn", (40.70041, -73.98863), "dumbo", 6),
    ("East Village", "504 East 14th Street, New York", "manhattan", (40.73033, -73.98022), "east-village", 11),
    ("FiDi", "20 Pine Street, New York", "manhattan", (40.70765, -74.01000), "fidi", 7),
    ("Gramercy", "200 East 20th Street, New York", "manhattan", (40.73688, -73.98448), "gramercy", 19),
    ("Grand Central", "800 2nd Avenue, New York", "manhattan", (40.75007, -73.97166), "grand-central", 10),
    ("Greenpoint", "771 Manhattan Avenue, Brooklyn", "brooklyn", (40.72713, -73.95278), "greenpoint", 22),
    ("Greenwich Village", "37 West 8th Street, New York", "manhattan", (40.73306, -73.99810), "greenwich-village", 12),
    ("Long Island City", "25-01 Jackson Avenue, Long Island City", "queens", (40.74666, -73.94373), "long-island-city", 15),
    ("Manhattan West", "401 9th Avenue, New York", "manhattan", (40.75280, -73.99682), "manhattan-west", 24),
    ("Nolita", "250 Bowery, New York", "manhattan", (40.72294, -73.99312), "nolita", 8),
    ("NoMad", "31 East 31st Street, New York", "manhattan", (40.74582, -73.98408), "nomad", 4),
    ("SoHo", "259B Hudson Street, New York", "manhattan", (40.72489, -74.00780), "soho", 3),
    ("Upper East Side", "166 East 67th Street, New York", "manhattan", (40.76674, -73.96351), "upper-east-side", 13),
    ("Upper West Side", "2201 Broadway, New York", "manhattan", (40.78324, -73.98050), "upper-west-side", 16),
    ("West 57th Street", "604 West 57th Street, New York", "manhattan", (40.77065, -73.99237), "w-57th", 9),
    ("Williamsburg", "90 North 3rd Street, Brooklyn", "brooklyn", (40.71685, -73.96229), "williamsburg", 5),
)
# SoulCycle: place, address, borough, (lat, lng), its page under /studios/, its schedule under /find-a-class/studio/
SOULCYCLE = (
    ("19th Street", "8 West 19th Street, New York", "manhattan", (40.73932, -73.99187), "ny-newyork-19thst", 30),
    ("Bryant Park", "110 West 41st Street, New York", "manhattan", (40.75398, -73.98573), "ny-newyork-bryantpark", 1034),
    ("East 54th Street", "240 East 54th Street, New York", "manhattan", (40.75746, -73.96746), "ny-newyork-east54th", 1036),
    ("East 63rd Street", "140 East 63rd Street, New York", "manhattan", (40.76454, -73.96607), "ny-newyork-east63rd", 213),
    ("East 83rd Street", "1470 Third Avenue, New York", "manhattan", (40.77713, -73.95562), "ny-newyork-east83rd", 3),
    ("Financial District", "101 Maiden Lane, New York", "manhattan", (40.70696, -74.00681), "ny-newyork-financialdistrict", 1018),
    ("Hudson Yards", "556 West 33rd Street, New York", "manhattan", (40.75457, -74.00227), "ny-hudson-yards", 1107),
    ("NoHo", "384 Lafayette Street, New York", "manhattan", (40.72761, -73.99337), "ny-newyork-noho", 19),
    ("NoMad", "12 West 27th Street, New York", "manhattan", (40.74452, -73.98931), "ny-newyork-nomad", 1022),
    ("Tribeca", "103 Warren Street, New York", "manhattan", (40.71609, -74.01272), "ny-newyork-tribeca", 4),
    ("West 77th Street", "350 Amsterdam Avenue, New York", "manhattan", (40.78160, -73.97966), "ny-newyork-west77th", 1),
    ("West Village", "126 Leroy Street, New York", "manhattan", (40.73031, -74.00813), "ny-newyork-westvillage", 20),
    ("Brooklyn Heights", "55 Court Street, Brooklyn", "brooklyn", (40.69212, -73.99113), "ny-brooklyn-heights", 1027),
    ("Williamsburg", "196 Kent Avenue, Brooklyn", "brooklyn", (40.71796, -73.96421), "ny-brooklyn-williamsburg", 22),
)
WALLA = ()
# Studios on Momence: name, kind, class type, host number, booking page, then each place: name, address, borough, (lat, lng), location numbers (one per room)
MOMENCE = (("Physique 57", "Barre studio", "pilates class", 12391, "https://physique57.com/", (
    ("Uptown", "14 East 60th Street, New York", "manhattan", (40.76428, -73.97127), (19897,)),
    ("SoHo", "550 Broadway, New York", "manhattan", (40.72366, -73.99818), (16171,)),
    ("NoMad", "1182 Broadway, New York", "manhattan", (40.74558, -73.98860), (56516, 81033)))),)
# JETSET Pilates: place, address, borough, (lat, lng), its page
JETSET = (
    ("Chelsea", "129 West 20th Street, New York", "manhattan", (40.74144, -73.99497), "ny/chelsea"),
    ("Gramercy", "257 3rd Avenue, New York", "manhattan", (40.73761, -73.98395), "ny/gramercy"),
    ("NoHo", "303 Bowery, New York", "manhattan", (40.72498, -73.99222), "ny/noho"),
    ("Park Avenue", "2 Park Avenue, New York", "manhattan", (40.74634, -73.98260), "ny/park-avenue"),
    ("SoHo", "355 West Broadway, New York", "manhattan", (40.72293, -74.00321), "ny/soho"),
    ("Boerum Hill", "476 Atlantic Avenue, Brooklyn", "brooklyn", (40.68588, -73.98229), "ny/boerum-hill"),
)
# Movement climbing gyms: place, address, borough, (lat, lng), its page
MOVEMENT = (("Harlem", "256 West 125th Street, New York", "manhattan", (40.80960, -73.94998), "harlem"),)
# Brands with one Mindbody schedule for all their studios: name, kind, class type, widget, booking page, {its name for a place: (ours, address, borough, pin)}
SHARED = (
    ("New York Pilates", "Reformer Pilates studio", "pilates class", "c084506280d", "https://www.newyorkpilates.com/reformer-class-schedule/?region=nyc", {
        "New York Pilates Flatiron": ("Flatiron", "17 West 17th Street, New York", "manhattan", (40.73821, -73.99276)),
        "New York Pilates West Village": ("West Village", "124 West Houston Street, New York", "manhattan", (40.72761, -74.00116)),
        "New York Pilates Bowery": ("Bowery", "262 Bowery, New York", "manhattan", (40.72326, -73.99300)),
        "New York Pilates SoHo": ("SoHo", "25 Howard Street, New York", "manhattan", (40.71947, -74.00060))}),
    ("Gotham Gym", "Boxing gym", "boxing class", "d2157666306", "https://www.gothamgymnyc.com/book", {
        "Gotham Gym West Village": ("West Village", "600 Washington Street, New York", "manhattan", (40.73050, -74.00913)),
        "Gotham Gym Miami Beach": None, "Gotham Gym Bridgehampton": None}),
)
# Single studios: name, kind, class type, address, borough, (lat, lng), booking page, reader, what the reader needs
SINGLES = (
    ("BODYROK – Chelsea", "Reformer Pilates studio", "pilates class", "110 West 27th Street, New York", "manhattan", (40.74552, -73.99135),
     "https://bodyrok.com/studio/chelsea/", "branded", "9d68069cc5"),
    ("BODYROK – Downtown Brooklyn", "Reformer Pilates studio", "pilates class", "397 Bridge Street, Brooklyn", "brooklyn", (40.69189, -73.98522),
     "https://bodyrok.com/studio/downtown-brooklyn/", "branded", "9d145919cc5"),
    ("Lyons Den Power Yoga – Chelsea", "Hot yoga studio", "yoga class", "267 West 17th Street, New York", "manhattan", (40.74132, -74.00014),
     "https://www.lyonsdenpoweryoga.com/", "branded", "23618099b50"),
    ("Body & Pole", "Pole & aerial studio", "dance class", "115 West 27th Street, New York", "manhattan", (40.74570, -73.99148),
     "https://bodyandpole.com/training-schedule/", "healcode", "4195090b9d5"),
    ("Trooper Fitness", "Strength & HIIT studio", "strength class", "226 East 54th Street, New York", "manhattan", (40.75802, -73.96835),
     "https://trooperfitness.com/classes/class-schedule/", "healcode", "93209933eca3"),
    ("Steps on Broadway", "Dance studio", "dance class", "2121 Broadway, New York", "manhattan", (40.78035, -73.98158),
     "https://www.stepsnyc.com/classes/schedule/", "healcode", "001574820e76"),
    ("Gibney – Dance classes", "Dance studio", "dance class", "280 Broadway, New York", "manhattan", (40.71439, -74.00604),
     "https://gibneydance.org/classes/", "healcode", "4c10831d8ec"),
    ("Mark Morris Dance Center – Classes", "Dance studio", "dance class", "3 Lafayette Avenue, Brooklyn", "brooklyn", (40.68679, -73.97889),
     "https://markmorrisdancegroup.org/dance-center/adult-classes/", "healcode", "c246238a5da"),
    # BollyX's finder, by Google's number for the city, and what it calls the place
    ("BollyX – Chelsea", "Bollywood dance fitness", "dance class", "430 West 25th Street, New York", "manhattan", (40.74834, -74.00191),
     "https://bollyx.com/classes-and-events/", "bollyx", ("ChIJOwg_06VPwokRYv534QaPC8g", "Chelsea Recreation Center")),
)


def _equinox(name, address, page, borough="manhattan"):
    return (f"Equinox – {name}", "Health club", f"{address}, {'Brooklyn' if borough == 'brooklyn' else 'New York'}", borough, f"https://www.equinox.com/clubs/new-york/{page}")


_OTF = "https://www.orangetheory.com/en-us/cities/new-york-new-york"
_TMPL = "https://www.tmplclubs.com/locations/"
# Studios with no schedule we read: name, what it is, address, borough, website ("" when we haven't found one that works)
DIRECTORY = (
    # TMPL's schedule needs its site's sign-in token, and Equinox's refuses automated requests; Chelsea Piers' classes are for members only
    ("TMPL – Hell's Kitchen", "Health club", "355 W 49th St, New York", "manhattan", _TMPL + "tmpl-hells-kitchen"),
    ("TMPL – West Village", "Health club", "125 Seventh Ave S, New York", "manhattan", _TMPL + "tmpl-west-village"),
    ("TMPL – Avenue A", "Health club", "28-30 Avenue A, New York", "manhattan", _TMPL + "tmpl-avenue-a"),
    ("TMPL – Astor Place", "Health club", "4 Astor Place, New York", "manhattan", _TMPL + "tmpl-astor-place"),
    ("TMPL – 53rd & Lexington", "Health club", "155 E 53rd St, New York", "manhattan", _TMPL + "tmpl-lexington"),
    ("Broadway Dance Center", "Dance studio", "322 W 45th St, New York", "manhattan", "https://broadwaydancecenter.com/schedule"),
    ("Peridance Center", "Dance studio", "126 E 13th St, New York", "manhattan", "https://www.peridance.com/open-classes"),
    ("Ailey Extension", "Dance studio", "405 W 55th St, New York", "manhattan", "https://ailey.org/classes"),
    ("Mercedes Club", "Health club", "550 W 54th St, New York", "manhattan", "https://www.themercedesclub.com/"),
    ("Chelsea Piers Fitness – Chelsea", "Health club", "Pier 60, New York", "manhattan", "https://www.chelseapiers.com/fitness/classes/schedule"),
    ("Chelsea Piers Fitness – Downtown Brooklyn", "Health club", "Downtown Brooklyn", "brooklyn", "https://www.chelseapiers.com/fitness/classes/schedule"),
    ("Chelsea Piers Fitness – Prospect Heights", "Health club", "Prospect Heights, Brooklyn", "brooklyn", "https://www.chelseapiers.com/fitness/classes/schedule"),
    ("BeFitNYC", "Gym", "2681 Broadway, New York", "manhattan", "https://www.befitnyc.me/"),
    _equinox("Flatiron", "897 Broadway", "downtown/flatiron"),
    _equinox("West 92nd Street", "2465 Broadway", "uptown/west92nd"),
    _equinox("East 85th Street", "203 E 85th St", "uptown/east85th"),
    _equinox("East 63rd Street", "817 Lexington Ave", "uptown/east63rd"),
    _equinox("East 54th Street", "250 E 54th St", "midtown/east54th"),
    _equinox("West 50th Street", "1633 Broadway", "midtown/west50th"),
    _equinox("East 43rd Street", "521 Fifth Ave", "midtown/east43rd"),
    _equinox("East 44th Street", "420 Lexington Ave", "midtown/east44th"),
    _equinox("Wall Street", "14 Wall St", "downtown/wallstreet"),
    _equinox("Tribeca", "54 Murray St", "downtown/tribeca"),
    _equinox("Greenwich Avenue", "97 Greenwich Ave", "downtown/greenwichave"),
    _equinox("Columbus Circle", "10 Columbus Circle", "uptown/columbuscircle"),
    _equinox("SoHo", "69 Prince St", "downtown/soho"),
    _equinox("Park Avenue", "1 Park Ave", "midtown/park"),
    _equinox("High Line", "100 Tenth Ave", "downtown/highline"),
    _equinox("East 74th Street", "1429 2nd Ave", "uptown/east74th"),
    _equinox("West 76th Street", "344 Amsterdam Ave", "uptown/west76th"),
    _equinox("Orchard Street", "200 Orchard St", "downtown/orchardst"),
    _equinox("Printing House", "421 Hudson St", "downtown/printinghouse"),
    _equinox("Rockefeller Center", "45 Rockefeller Plaza", "midtown/rockefeller"),
    _equinox("Bryant Park", "129 W 41st St", "midtown/bryantpark"),
    _equinox("Brookfield Place", "225 Liberty St", "downtown/brookfieldplace"),
    _equinox("East 92nd Street", "203 E 92nd St", "uptown/east92nd"),
    _equinox("Sports Club New York", "160 Columbus Ave", "uptown/sportsclubnewyork"),
    _equinox("East 61st Street", "330 E 61st St", "uptown/east61st"),
    _equinox("East 53rd Street", "10 E 53rd St", "midtown/east53rd"),
    _equinox("Bond Street", "0 Bond St", "downtown/bondst"),
    _equinox("Gramercy", "315 Park Ave S", "downtown/gramercy"),
    _equinox("Hudson Yards", "32 Hudson Yards", "midtown/hudsonyards"),
    _equinox("NoMad", "31 W 27th St", "downtown/nomad"),
    _equinox("Hudson Square", "75 Varick St", "downtown/hudson-square"),
    _equinox("Terminal Warehouse", "261 11th Ave", "midtown/terminal-warehouse"),
    _equinox("Brooklyn Heights", "194 Joralemon St", "brooklyn/brooklynheights", "brooklyn"),
    _equinox("DUMBO", "117 Front St", "brooklyn/dumbo", "brooklyn"),
    _equinox("Williamsburg", "246 Bedford Ave", "brooklyn/williamsburg", "brooklyn"),
    _equinox("Domino", "24 River St", "brooklyn/domino", "brooklyn"),
    ("Orangetheory Fitness – FiDi", "Interval training studio", "100 William St, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – Hell's Kitchen", "Interval training studio", "730 9th Ave, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – East 39th Street", "Interval training studio", "605 3rd Ave, New York", "manhattan", "https://www.orangetheory.com/en-us/locations/manhattan-new-york-0912"),
    ("Orangetheory Fitness – East 86th Street", "Interval training studio", "220 E 86th St, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – West 72nd Street", "Interval training studio", "120 W 72nd St, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – West 92nd Street", "Interval training studio", "73 W 92nd St, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – West Village", "Interval training studio", "391 6th Ave, New York", "manhattan", _OTF),
    ("Orangetheory Fitness – West Harlem", "Interval training studio", "285 W 110th St, New York", "manhattan", _OTF),
    ("Tone House", "Strength & conditioning studio", "32 E 31st St, New York", "manhattan", "https://tonehouse.com/schedule/"),
    ("F45 Training – Financial District", "Interval training studio", "80 Nassau St, New York", "manhattan", "https://f45training.com/"),
    ("Grassroots Fitness Project – Amsterdam Avenue", "Strength gym", "371 Amsterdam Ave, New York", "manhattan", "https://www.grassrootsfitnessproject.com/"),
    ("Grassroots Fitness Project – West 106th Street", "Strength gym", "250 W 106th St, New York", "manhattan", "https://www.grassrootsfitnessproject.com/"),
    ("BK Pilates – Chelsea", "Pilates studio", "248 W 14th St, New York", "manhattan", "https://www.bkpilates.com/"),
    ("FORM50 – Brooklyn Heights", "Reformer strength studio", "175 Remsen St, Brooklyn", "brooklyn", "https://www.form50fitness.com/"),
    ("Peloton Studios", "Cycling, running & strength studio", "370 10th Ave, New York", "manhattan", "https://www.onepeloton.com/"),
    ("Church Street Boxing Gym", "Boxing gym", "153 W 29th St, New York", "manhattan", ""),
    ("Circus Academy New York", "Aerial & circus school", "30 Tompkins Ave, Brooklyn", "brooklyn", ""),
    ("Active Studios NYC", "Sculpt & Pilates studio", "1521 York Ave, New York", "manhattan", "https://www.activestudiosnyc.com/full-class-schedule/"),
    ("bodē nyc – Flatiron", "Hot yoga studio", "182 Fifth Ave, New York", "manhattan", "https://bodenyc.com/classes/"),
    ("bodē nyc – Upper East Side", "Hot yoga studio", "173 E 83rd St, New York", "manhattan", "https://bodenyc.com/classes/"),
    ("SKY TING", "Yoga studio", "17 Allen St, New York", "manhattan", "https://www.skyting.com/"),
    ("the ness", "Trampoline & sculpt studio", "200 Church St, New York", "manhattan", "https://www.thenessnyc.com/classes/"),
)

# What one class costs, for the studios whose schedule doesn't say: brand or studio -> its pricing page ("{page}" is the studio's own page), what to find in the
# page's text, and how to show it when it isn't just "$31". Never an intro offer, a pack or a plan. The MARIANA and MOMENCE ones come with their schedules.
_IN_2027 = date.today() >= date(2027, 1, 1)   # both dance schools' pages have the old and the new price side by side
PRICES = {
    # Its prices are for the city last looked at, which is ours once its schedule has been read
    "SoulCycle": ("https://www.soul-cycle.com/series/", r"Main Content NYC United States .*? 1 SOULCYCLE 1 Class \$(\d+)"),
    "JETSET Pilates": ("{page}/pricing", r"(?<!Offer )(?<!Offer - )Single Class \$(\d+)"),
    "New York Pilates": ("https://www.newyorkpilates.com/reformer-class-pricing/", r"single-class drop-in is \$(\d+)"),
    "Body & Pole": ("https://bodyandpole.com/pricing/", r"CLASS PACKAGES 1 Class \$ ?(\d+)"),
    # "$25.00 $26.00": the second is from January 4, 2027. One price: that one
    "Steps on Broadway": ("https://www.stepsnyc.com/classes/rates-regulations/",
                          r"Single \(30-day expiration\) (?:\$\d+\.00 )?\$(\d+)" if date.today() >= date(2027, 1, 4) else r"Single \(30-day expiration\) \$(\d+)"),
    # Student, drop-in and pay-it-forward rates, in this order: "$20 (no change) $23 (previously $22)" in the 2027 table
    "Mark Morris Dance Center – Classes": ("https://markmorrisdancegroup.org/dance-center/adult-classes/adult-class-policies/",
                                           ((r"as of January 1, 2027 .*?\(In Person\) \$\d+ (?:\(no change\) )?\$(\d+)",) if _IN_2027 else ()) + (r"\(In Person\) \$\d+ \$(\d+)",)),
}
