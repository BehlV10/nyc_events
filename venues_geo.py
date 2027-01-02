"""NYC Events — Venue geocoding and coordinate mapping for OpenStreetMap integration.

Provides pre-geocoded coordinates for New York City music venues, comedy clubs,
theatres, museums, dance spaces, rooftops, and community hubs to enable instant, zero-latency
client-side mapping without rate limits.
"""

import re
from typing import Optional, Dict, Any, Tuple

import nyc_geo

# Curated coordinates for NYC venues across all 5 boroughs
# (lat, lng, neighborhood, street_address, canonical_name)
VENUE_COORDINATES: Dict[str, Tuple[float, float, str, str, str]] = {
    # === MANHATTAN ===
    # Lower East Side, East Village & Bowery
    "bowery ballroom": (40.7204, -73.9934, "Lower East Side", "6 Delancey St, New York, NY", "Bowery Ballroom"),
    "mercury lounge": (40.7224, -73.9868, "Lower East Side", "217 E Houston St, New York, NY", "Mercury Lounge"),
    "webster hall": (40.7317, -73.9891, "East Village", "125 E 11th St, New York, NY", "Webster Hall"),
    # Its own calendar sometimes sends a Crown Heights point and no address
    "oceana theater": (40.5786, -73.9583, "Brighton Beach", "1029 Brighton Beach Ave, Brooklyn, NY", "Oceana Theater"),
    "arlene's grocery": (40.72127, -73.98836, "Lower East Side", "95 Stanton St, New York, NY", "Arlene's Grocery"),
    "arlenes grocery": (40.72127, -73.98836, "Lower East Side", "95 Stanton St, New York, NY", "Arlene's Grocery"),
    "nublu": (40.72566, -73.97803, "Alphabet City", "151 Ave C, New York, NY", "Nublu 151"),
    "drom": (40.72533, -73.98445, "East Village", "85 Ave A, New York, NY", "Drom NYC"),
    "drom nyc": (40.72533, -73.98445, "East Village", "85 Ave A, New York, NY", "Drom NYC"),
    "the back room": (40.71874, -73.98696, "Lower East Side", "102 Norfolk St, New York, NY", "The Back Room"),
    "back room": (40.71874, -73.98696, "Lower East Side", "102 Norfolk St, New York, NY", "The Back Room"),
    "the dl": (40.7188, -73.9890, "Lower East Side", "95 Delancey St, New York, NY", "The DL NYC"),
    "the dl nyc": (40.7188, -73.9890, "Lower East Side", "95 Delancey St, New York, NY", "The DL NYC"),
    "mehanata": (40.71950, -73.98891, "Lower East Side", "113 Ludlow St, New York, NY", "Mehanata"),
    "pangea": (40.7305, -73.9866, "East Village", "178 2nd Ave, New York, NY", "Pangea"),
    "mona's": (40.72919, -73.97848, "East Village", "224 Ave B, New York, NY", "Mona's"),
    "monas": (40.72919, -73.97848, "East Village", "224 Ave B, New York, NY", "Mona's"),
    "cucala dance": (40.7426, -73.9335, "Long Island City", "47-10 32nd Pl, Long Island City, NY", "Cucala Dance Company"),
    "cucala dance company": (40.7426, -73.9335, "Long Island City", "47-10 32nd Pl, Long Island City, NY", "Cucala Dance Company"),
    "caveat": (40.7206, -73.9847, "Lower East Side", "21A Clinton St, New York, NY", "Caveat NYC"),
    "caveat nyc": (40.7206, -73.9847, "Lower East Side", "21A Clinton St, New York, NY", "Caveat NYC"),
    "st. marks comedy": (40.7290, -73.9891, "East Village", "12 St Marks Pl, New York, NY", "St. Marks Comedy Club"),
    "st marks comedy club": (40.7290, -73.9891, "East Village", "12 St Marks Pl, New York, NY", "St. Marks Comedy Club"),
    "stand up ny": (40.7591, -73.9862, "Times Square", "221 W 46th St, New York, NY", "Stand Up NY at Bond 45"),
    "stand up ny at bond 45": (40.7591, -73.9862, "Times Square", "221 W 46th St, New York, NY", "Stand Up NY at Bond 45"),
    "hotel edison": (40.75954, -73.98612, "Times Square", "228 W 47th St, New York, NY", "Hotel Edison"),
    "west side comedy club": (40.7808, -73.9804, "Upper West Side", "201 W 75th St, New York, NY", "West Side Comedy Club"),
    "the stand west": (40.7425, -74.0067, "Chelsea", "407 W 15th St, New York, NY", "The Stand West"),
    "brooklyn improv": (40.72069, -73.96008, "Williamsburg", "64 N 9th St, Brooklyn, NY", "Brooklyn Improv"),
    "greenpoint comedy club": (40.72957, -73.95834, "Greenpoint", "66 Greenpoint Ave, Brooklyn, NY", "Greenpoint Comedy Club"),
    "greenpoint comedy club & bar": (40.72957, -73.95834, "Greenpoint", "66 Greenpoint Ave, Brooklyn, NY", "Greenpoint Comedy Club"),
    "bushwick comedy club": (40.7020, -73.9300, "Bushwick", "259 Melrose St, Brooklyn, NY", "Bushwick Comedy Club"),
    "the pit mainstage": (40.7477, -73.9923, "Chelsea", "154 W 29th St, New York, NY", "The PIT"),
    "the pit lab": (40.7477, -73.9923, "Chelsea", "154 W 29th St, New York, NY", "The PIT"),
    "comedy village": (40.7593, -73.9905, "Hell's Kitchen", "352 W 44th St, New York, NY", "Comedy Village"),
    "barcade st. marks": (40.7290, -73.9895, "East Village", "6 St Marks Pl, New York, NY", "Barcade (St. Marks)"),
    "barcade st marks": (40.7290, -73.9895, "East Village", "6 St Marks Pl, New York, NY", "Barcade (St. Marks)"),
    "os nyc": (40.71592, -73.99677, "Chinatown / LES", "50 Bowery, New York, NY", "OS NYC (Gaming & Smash)"),
    "p&t knitwear": (40.72176, -73.98794, "Lower East Side", "180 Orchard St, New York, NY", "P&T Knitwear Books & Podcasts"),
    "bluestockings": (40.71892, -73.98585, "Lower East Side", "116 Suffolk St, New York, NY", "Bluestockings Cooperative"),
    "kgb bar": (40.7266, -73.9896, "East Village", "85 E 4th St, New York, NY", "KGB Bar"),
    "sara d roosevelt park": (40.7188, -73.9930, "Chinatown / LES", "Chrystie St & Forsyth St, New York, NY", "Sara D. Roosevelt Park"),
    "bibliotheque": (40.72171, -74.00053, "SoHo", "54 Mercer St, New York, NY", "Bibliothèque Wine & Book Bar"),
    "the slipper room": (40.7214, -73.9890, "Lower East Side", "167 Orchard St, New York, NY", "The Slipper Room"),
    "slipper room": (40.7214, -73.9890, "Lower East Side", "167 Orchard St, New York, NY", "The Slipper Room"),
    "metrograph": (40.7149, -73.9912, "Lower East Side", "7 Ludlow St, New York, NY", "Metrograph"),
    "angelika film center": (40.7258, -73.9972, "SoHo", "18 W Houston St, New York, NY", "Angelika Film Center"),
    "angelika": (40.7258, -73.9972, "SoHo", "18 W Houston St, New York, NY", "Angelika Film Center"),
    "roxy cinema": (40.7196, -74.0049, "Tribeca", "2 Ave of the Americas, New York, NY", "Roxy Cinema"),
    "le bain": (40.7408, -74.0080, "Meatpacking District", "848 Washington St, New York, NY", "Le Bain at The Standard"),
    "the shed": (40.75327, -74.00284, "Hudson Yards", "545 W 30th St, New York, NY", "The Shed (Hudson Yards)"),
    "david geffen hall": (40.7728, -73.9828, "Lincoln Square", "10 Lincoln Center Plaza, New York, NY", "David Geffen Hall"),
    "alice tully hall": (40.77382, -73.98315, "Lincoln Square", "1941 Broadway, New York, NY", "Alice Tully Hall"),
    "lincoln center": (40.7725, -73.9835, "Lincoln Square", "Lincoln Center Plaza, New York, NY", "Lincoln Center"),
    "grace church": (40.73197, -73.99080, "East Village", "802 Broadway, New York, NY", "Grace Church"),
    "elizabeth street garden": (40.72258, -73.99439, "Nolita / SoHo", "211 Elizabeth St, New York, NY", "Elizabeth Street Garden"),
    "prospect park boathouse": (40.6617, -73.9669, "Prospect Park", "101 Ocean Ave, Brooklyn, NY", "Prospect Park Boathouse"),
    "the pit loft": (40.74737, -73.99229, "Chelsea", "154 W 29th St, New York, NY", "The PIT Loft"),
    "the pit": (40.74737, -73.99229, "Chelsea", "154 W 29th St, New York, NY", "The PIT Loft"),
    "peoples improv theater": (40.74737, -73.99229, "Chelsea", "154 W 29th St, New York, NY", "The PIT Loft"),
    "museum of the city of new york": (40.7925, -73.9519, "East Harlem", "1220 5th Ave, New York, NY", "Museum of the City of New York"),
    "mcny": (40.7925, -73.9519, "East Harlem", "1220 5th Ave, New York, NY", "Museum of the City of New York"),
    "tomi jazz": (40.75724, -73.96775, "Midtown East", "239 E 53rd St, New York, NY", "Tomi Jazz"),
    "gamestoria": (40.7587, -73.9168, "Astoria", "42-11 Broadway, Astoria, NY", "Gamestoria"),
    "squarrel cafe": (40.68436, -73.97894, "Boerum Hill", "572 Atlantic Ave, Brooklyn, NY", "Squarrel Cafe"),
    "squarrel": (40.68436, -73.97894, "Boerum Hill", "572 Atlantic Ave, Brooklyn, NY", "Squarrel Cafe"),
    "black cat les": (40.71912, -73.98452, "Lower East Side", "172 Rivington St, New York, NY", "Black Cat LES"),
    "black cat": (40.71912, -73.98452, "Lower East Side", "172 Rivington St, New York, NY", "Black Cat LES"),
    "kills boro brewing company": (40.6444, -74.0995, "Staten Island", "814 Richmond Terrace, Staten Island, NY", "Kills Boro Brewing Company"),
    "kills boro": (40.6444, -74.0995, "Staten Island", "814 Richmond Terrace, Staten Island, NY", "Kills Boro Brewing Company"),
    "david rubenstein atrium": (40.77113, -73.98283, "Lincoln Square", "61 W 62nd St, New York, NY", "David Rubenstein Atrium at Lincoln Center"),
    "rubenstein atrium": (40.77113, -73.98283, "Lincoln Square", "61 W 62nd St, New York, NY", "David Rubenstein Atrium at Lincoln Center"),
    "brooklyn music kitchen": (40.69265, -73.96947, "Clinton Hill", "177 Vanderbilt Ave, Brooklyn, NY", "Brooklyn Music Kitchen"),
    "prohibition": (40.78522, -73.97274, "Upper West Side", "503 Columbus Ave, New York, NY", "Prohibition UWS"),
    "sugar mouse": (40.73079, -73.98865, "East Village", "47 3rd Ave, New York, NY", "Sugar Mouse NYC"),
    "sugar mouse nyc": (40.73079, -73.98865, "East Village", "47 3rd Ave, New York, NY", "Sugar Mouse NYC"),
    "ars nova": (40.76767, -73.99050, "Hell's Kitchen", "511 W 54th St, New York, NY", "Ars Nova"),
    "the new school": (40.7355, -73.9972, "Greenwich Village", "66 W 12th St, New York, NY", "The New School"),
    "mannes": (40.73659, -73.99649, "Greenwich Village", "55 W 13th St, New York, NY", "Mannes School of Music"),
    "berlin": (40.72301, -73.98605, "East Village", "25 Ave A, New York, NY", "Berlin Under A"),
    "berlin under a": (40.72301, -73.98605, "East Village", "25 Ave A, New York, NY", "Berlin Under A"),
    "duane park": (40.7247, -73.9926, "Bowery / NoHo", "308 Bowery, New York, NY", "Duane Park"),
    "the cooper union": (40.7291, -73.9905, "East Village", "7 E 7th St, New York, NY", "The Cooper Union"),
    "cooper union": (40.7291, -73.9905, "East Village", "7 E 7th St, New York, NY", "The Cooper Union"),
    "new york comedy club east village": (40.7265, -73.9897, "East Village", "85 E 4th St, New York, NY", "New York Comedy Club East Village"),

    # Greenwich Village, SoHo & West Village
    "le poisson rouge": (40.72844, -74.00020, "Greenwich Village", "158 Bleecker St, New York, NY", "Le Poisson Rouge"),
    "lpr": (40.72844, -74.00020, "Greenwich Village", "158 Bleecker St, New York, NY", "Le Poisson Rouge"),
    "blue note": (40.7306, -74.0006, "Greenwich Village", "131 W 3rd St, New York, NY", "Blue Note Jazz Club"),
    "blue note jazz club": (40.7306, -74.0006, "Greenwich Village", "131 W 3rd St, New York, NY", "Blue Note Jazz Club"),
    "smalls jazz club": (40.7344, -74.0033, "Greenwich Village", "183 W 10th St, New York, NY", "Smalls Jazz Club"),
    "smalls jazz": (40.7344, -74.0033, "Greenwich Village", "183 W 10th St, New York, NY", "Smalls Jazz Club"),
    "jazzcultural": (40.7608, -73.9897, "Hell's Kitchen", "New York, NY 10036", "Jazzcultural"),
    "jazz cultural": (40.7608, -73.9897, "Hell's Kitchen", "New York, NY 10036", "Jazzcultural"),
    "mezzrow": (40.7346, -74.0019, "Greenwich Village", "163 W 10th St, New York, NY", "Mezzrow"),
    # Jazz rooms read from their own calendars (and listed by the Hot House guide)
    "roxy bar": (40.7196, -74.0049, "Tribeca", "2 Ave of the Americas, New York, NY", "Roxy Bar"),
    "the flatiron room nomad": (40.74462, -73.99042, "NoMad", "37 W 26th St, New York, NY", "The Flatiron Room NoMad"),
    "flatiron room nomad": (40.74462, -73.99042, "NoMad", "37 W 26th St, New York, NY", "The Flatiron Room NoMad"),
    "the flatiron room murray hill": (40.7503, -73.9819, "Murray Hill", "9 E 37th St, New York, NY", "The Flatiron Room Murray Hill"),
    "flatiron room murray hill": (40.7503, -73.9819, "Murray Hill", "9 E 37th St, New York, NY", "The Flatiron Room Murray Hill"),
    "the pocket jazz club": (40.7576, -73.9838, "Times Square", "130 W 46th St, New York, NY", "The Pocket Jazz Club"),
    "the rum house": (40.7600, -73.9864, "Times Square", "228 W 47th St, New York, NY", "The Rum House"),
    "the jazz club at aman new york": (40.76287, -73.97472, "Midtown", "730 Fifth Ave, New York, NY", "The Jazz Club at Aman New York"),
    "red rooster harlem": (40.8081, -73.9447, "Harlem", "310 Lenox Ave, New York, NY", "Red Rooster Harlem"),
    "ginny's supper club": (40.8081, -73.9447, "Harlem", "310 Lenox Ave, New York, NY", "Ginny's Supper Club"),
    "bar bayeux": (40.66202, -73.95101, "Prospect Lefferts Gardens", "1066 Nostrand Ave, Brooklyn, NY", "Bar Bayeux"),
    "juna": (40.6771, -73.9412, "Crown Heights", "79 Kingston Ave, Brooklyn, NY", "Juna"),
    # Brooklyn Swings' class rooms: its calendar's LOCATION names them ("LHG Creative, 964 Dean St")
    "lhg creative": (40.67791, -73.95820, "Crown Heights", "964 Dean St, Brooklyn, NY", "Lisah Dance Company"),
    "lisah dance company": (40.67791, -73.95820, "Crown Heights", "964 Dean St, Brooklyn, NY", "Lisah Dance Company"),
    "gemini and scorpio loft": (40.68068, -73.98463, "Gowanus", "267 Douglass St, Brooklyn, NY", "Gemini & Scorpio Loft"),
    "salon on kingston": (40.6762, -73.9414, "Crown Heights", "105 Kingston Ave, Brooklyn, NY", "Salon on Kingston"),
    "barzakh cafe": (40.6738, -73.9304, "Crown Heights", "147 Utica Ave, Brooklyn, NY", "Barzakh Café"),
    "barzakh café": (40.6738, -73.9304, "Crown Heights", "147 Utica Ave, Brooklyn, NY", "Barzakh Café"),
    "brooklyn community pride center": (40.6687, -73.9547, "Crown Heights", "1561 Bedford Ave, Brooklyn, NY", "Brooklyn Community Pride Center"),
    "another world": (40.6755, -73.9497, "Crown Heights", "629 Nostrand Ave, Brooklyn, NY", "Another World"),
    "bedford central presbyterian church": (40.6766, -73.9496, "Crown Heights", "1200 Dean St, Brooklyn, NY", "Bedford Central Presbyterian Church"),
    "the nonbinarian bookstore": (40.6681, -73.9533, "Crown Heights", "1130 President St, Brooklyn, NY", "The Nonbinarian Bookstore"),
    "word brooklyn": (40.7291, -73.9572, "Greenpoint", "126 Franklin St, Brooklyn, NY", "WORD Brooklyn"),
    "recirculation": (40.8368, -73.9465, "Washington Heights", "876 Riverside Dr, New York, NY", "Recirculation"),
    "the rabbit hole astoria": (40.7591, -73.9197, "Astoria", "38-04 Broadway, Astoria, NY", "The Rabbit Hole"),
    "boris & horton": (40.7292, -73.9814, "East Village", "195 Avenue A, New York, NY", "Boris & Horton"),
    "holographic studios": (40.7227, -73.9847, "East Village", "172 E 2nd St, New York, NY", "Holographic Studios"),
    "theater for the new city": (40.7286, -73.9848, "East Village", "155 1st Ave, New York, NY", "Theater for the New City"),
    "the wild project": (40.7230, -73.9834, "East Village", "195 E 3rd St, New York, NY", "The Wild Project"),
    "the ukrainian museum": (40.7277, -73.9898, "East Village", "222 E 6th St, New York, NY", "The Ukrainian Museum"),
    "soapbox gallery": (40.6803, -73.9692, "Prospect Heights", "636 Dean St, Brooklyn, NY", "Soapbox Gallery"),
    "ornithology jazz club": (40.6955, -73.9321, "Bushwick", "6 Suydam St, Brooklyn, NY", "Ornithology Jazz Club"),
    "cafe ornithology": (40.6957, -73.9316, "Bushwick", "1037 Broadway, Brooklyn, NY", "Cafe Ornithology"),
    "café carlyle": (40.7744, -73.9633, "Upper East Side", "35 E 76th St, New York, NY", "Café Carlyle"),
    "cafe carlyle": (40.7744, -73.9633, "Upper East Side", "35 E 76th St, New York, NY", "Café Carlyle"),
    # Jazz rooms, second round (Five Spot left Williamsburg for the East Village)
    "winnie's jazz club": (40.75233, -73.98519, "Midtown", "63 W 38th St, New York, NY", "Winnie's Jazz Club"),
    "winnie's jazz bar": (40.75233, -73.98519, "Midtown", "63 W 38th St, New York, NY", "Winnie's Jazz Club"),
    "barbès": (40.6678, -73.9838, "Park Slope", "376 9th St, Brooklyn, NY", "Barbès"),
    "barbes": (40.6678, -73.9838, "Park Slope", "376 9th St, Brooklyn, NY", "Barbès"),
    "close up": (40.7208, -73.9887, "Lower East Side", "154 Orchard St, New York, NY", "Close Up"),
    "dizzy's club": (40.7686, -73.9830, "Columbus Circle", "10 Columbus Circle, New York, NY", "Dizzy's Club"),
    "dizzys club": (40.7686, -73.9830, "Columbus Circle", "10 Columbus Circle, New York, NY", "Dizzy's Club"),
    "fiction bar/cafe": (40.70726, -73.95375, "Williamsburg", "308 Hooper St, Brooklyn, NY", "Fiction Bar/Cafe"),
    "eris evolution": (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Evolution"),
    "five spot jazz": (40.7292, -73.9877, "East Village", "231 E 9th St, New York, NY", "Five Spot Jazz"),
    "five spot jazz nyc": (40.7292, -73.9877, "East Village", "231 E 9th St, New York, NY", "Five Spot Jazz"),
    "midnight blue": (40.7376, -73.9873, "Gramercy", "106 E 19th St, New York, NY", "Midnight Blue"),
    "village vanguard": (40.7360, -74.0016, "Greenwich Village", "178 7th Ave S, New York, NY", "Village Vanguard"),
    "the bitter end": (40.72843, -73.99914, "Greenwich Village", "147 Bleecker St, New York, NY", "The Bitter End"),
    "bitter end": (40.72843, -73.99914, "Greenwich Village", "147 Bleecker St, New York, NY", "The Bitter End"),
    "terra blues": (40.7288, -73.9997, "Greenwich Village", "149 Bleecker St, New York, NY", "Terra Blues"),
    "gonzalez y gonzalez": (40.72617, -73.99679, "Greenwich Village", "192 Mercer St, New York, NY", "Gonzalez y Gonzalez"),
    "comedy cellar": (40.7301, -74.0003, "Greenwich Village", "117 MacDougal St, New York, NY", "Comedy Cellar"),
    "greenwich village comedy club": (40.72966, -74.00108, "Greenwich Village", "99 MacDougal St, New York, NY", "Greenwich Village Comedy Club"),
    "greenwich village comedy": (40.72966, -74.00108, "Greenwich Village", "99 MacDougal St, New York, NY", "Greenwich Village Comedy Club"),
    "the grisly pear": (40.7298, -74.0003, "Greenwich Village", "107 MacDougal St, New York, NY", "The Grisly Pear"),
    "grisly pear": (40.7298, -74.0003, "Greenwich Village", "107 MacDougal St, New York, NY", "The Grisly Pear"),
    "the uncommons": (40.7293, -73.9987, "Greenwich Village", "230 Thompson St, New York, NY", "The Uncommons Board Game Cafe"),
    "uncommons": (40.7293, -73.9987, "Greenwich Village", "230 Thompson St, New York, NY", "The Uncommons Board Game Cafe"),
    "pieces bar": (40.7340, -74.0004, "West Village", "8 Christopher St, New York, NY", "Pieces Bar"),
    "the stonewall inn": (40.7338, -74.0027, "West Village", "53 Christopher St, New York, NY", "The Stonewall Inn"),
    "stonewall inn": (40.7338, -74.0027, "West Village", "53 Christopher St, New York, NY", "The Stonewall Inn"),
    "stonewall": (40.7338, -74.0027, "West Village", "53 Christopher St, New York, NY", "The Stonewall Inn"),
    "film forum": (40.7283, -74.0039, "South Village", "209 W Houston St, New York, NY", "Film Forum"),
    "sobs": (40.7282, -74.0049, "SoHo / Hudson Sq", "204 Varick St, New York, NY", "S.O.B.'s"),
    "s.o.b.'s": (40.7282, -74.0049, "SoHo / Hudson Sq", "204 Varick St, New York, NY", "S.O.B.'s"),
    "sob's": (40.7282, -74.0049, "SoHo / Hudson Sq", "204 Varick St, New York, NY", "S.O.B.'s"),
    "cafe wha?": (40.7301, -74.0004, "Greenwich Village", "115 MacDougal St, New York, NY", "Cafe Wha?"),
    "cafe wha": (40.7301, -74.0004, "Greenwich Village", "115 MacDougal St, New York, NY", "Cafe Wha?"),
    "pubkey": (40.73223, -73.99999, "Greenwich Village", "85 Washington Pl, New York, NY", "Pubkey"),
    "houston hall": (40.7285, -74.0042, "West Village", "222 W Houston St, New York, NY", "Houston Hall"),
    "bleecker street bar": (40.72590, -73.99509, "NoHo", "56-58 Bleecker St, New York, NY", "Bleecker Street Bar"),
    "club cumming": (40.72541, -73.98338, "East Village", "505 E 6th St, New York, NY", "Club Cumming"),
    "bowery palace": (40.7257, -73.9917, "East Village", "327 Bowery, New York, NY 10003", "Bowery Palace"),
    "pianos": (40.72101, -73.98762, "Lower East Side", "158 Ludlow St, New York, NY", "Pianos NYC"),
    "pianos nyc": (40.72101, -73.98762, "Lower East Side", "158 Ludlow St, New York, NY", "Pianos NYC"),
    "the rooftop at pier 17": (40.7061, -74.0022, "Seaport / FiDi", "89 South St, New York, NY", "The Rooftop at Pier 17"),
    "pier 17": (40.7061, -74.0022, "Seaport / FiDi", "89 South St, New York, NY", "The Rooftop at Pier 17"),
    "sid gold's request room": (40.74596, -73.99359, "Chelsea", "165 W 26th St, New York, NY", "Sid Gold's Request Room"),
    "sid gold's": (40.74596, -73.99359, "Chelsea", "165 W 26th St, New York, NY", "Sid Gold's Request Room"),
    "marquee new york": (40.75010, -74.00283, "Chelsea", "289 10th Ave, New York, NY", "Marquee New York"),
    "marquee": (40.75010, -74.00283, "Chelsea", "289 10th Ave, New York, NY", "Marquee New York"),
    "palladium times square": (40.7578, -73.9863, "Times Square", "1515 Broadway, New York, NY", "Palladium Times Square"),
    "rough trade": (40.75915, -73.97960, "Midtown", "30 Rockefeller Plaza, New York, NY", "Rough Trade NYC"),
    "rough trade nyc": (40.75915, -73.97960, "Midtown", "30 Rockefeller Plaza, New York, NY", "Rough Trade NYC"),
    "berlin": (40.72301, -73.98605, "East Village", "25 Ave A, New York, NY", "Berlin Under A"),
    "night club 101": (40.7262, -73.9840, "East Village", "101 Ave A, New York, NY", "Night Club 101"),
    "the chelsea bell": (40.7470, -73.9970, "Chelsea", "316 8th Ave, New York, NY", "The Chelsea Bell"),
    "the culture club": (40.7516, -73.9840, "Midtown", "20 W 39th St, New York, NY", "The Culture Club"),
    "new world stages": (40.7628, -73.9877, "Hell's Kitchen", "340 W 50th St, New York, NY", "New World Stages"),
    "lena horne theatre": (40.75996, -73.98699, "Theater District", "256 W 47th St, New York, NY", "Lena Horne Theatre"),
    "lena horne": (40.75996, -73.98699, "Theater District", "256 W 47th St, New York, NY", "Lena Horne Theatre"),
    "overlook": (40.7516, -73.9725, "Midtown East", "225 E 44th St, New York, NY", "Overlook"),
    "american whiskey": (40.74938, -73.99407, "Midtown", "247 W 30th St, New York, NY", "American Whiskey"),
    "housing works": (40.7243, -73.9967, "SoHo", "126 Crosby St, New York, NY", "Housing Works Bookstore Cafe"),
    "mcnally jackson": (40.7231, -73.9954, "SoHo", "52 Prince St, New York, NY", "McNally Jackson Books"),
    "washington square park": (40.7308, -73.9973, "Greenwich Village", "Garibaldi Plaza, Washington Square Park, New York, NY", "Washington Square Park (Garibaldi Plaza)"),
    "garibaldi plaza": (40.7308, -73.9973, "Greenwich Village", "Garibaldi Plaza, Washington Square Park, New York, NY", "Washington Square Park (Garibaldi Plaza)"),
    "hudson river park pier 45": (40.7327, -74.0118, "West Village", "Pier 45, Hudson River Park, New York, NY", "Hudson River Park (Pier 45)"),
    "pier 45": (40.7327, -74.0118, "West Village", "Pier 45, Hudson River Park, New York, NY", "Hudson River Park (Pier 45)"),
    "groove": (40.73061, -74.00023, "Greenwich Village", "125 MacDougal St, New York, NY", "Groove"),
    "the stone": (40.73659, -73.99649, "Greenwich Village", "55 W 13th St, New York, NY", "The Stone at The New School"),
    "the stone at the new school": (40.73659, -73.99649, "Greenwich Village", "55 W 13th St, New York, NY", "The Stone at The New School"),
    "the center": (40.7381, -74.0012, "Greenwich Village", "208 W 13th St, New York, NY", "The Center (LGBTQ+ Community Center)"),
    "lgbtq center": (40.7381, -74.0012, "Greenwich Village", "208 W 13th St, New York, NY", "The Center (LGBTQ+ Community Center)"),
    "soho playhouse": (40.72655, -74.00436, "SoHo", "15 Vandam St, New York, NY", "SoHo Playhouse"),
    "soho playhouse nyc": (40.72655, -74.00436, "SoHo", "15 Vandam St, New York, NY", "SoHo Playhouse"),
    "the sheen center": (40.72534, -73.99337, "NoHo", "18 Bleecker St, New York, NY", "The Sheen Center for Thought & Culture"),
    "sheen center": (40.72534, -73.99337, "NoHo", "18 Bleecker St, New York, NY", "The Sheen Center for Thought & Culture"),

    # Union Square, NoHo, Flatiron & Chelsea
    "irving plaza": (40.7349, -73.9884, "Union Square", "17 Irving Pl, New York, NY", "Irving Plaza"),
    "strand book store": (40.7333, -73.9908, "Union Square", "828 Broadway, New York, NY", "Strand Book Store"),
    "strand": (40.7333, -73.9908, "Union Square", "828 Broadway, New York, NY", "Strand Book Store"),
    "the stand": (40.73533, -73.98847, "Union Square", "116 E 16th St, New York, NY", "The Stand NYC"),
    "the stand nyc": (40.73533, -73.98847, "Union Square", "116 E 16th St, New York, NY", "The Stand NYC"),
    "the stand comedy club": (40.73533, -73.98847, "Union Square", "116 E 16th St, New York, NY", "The Stand NYC"),
    "club cache": (40.7344, -73.9921, "Union Square", "35 E 13th St, New York, NY", "Club Cache"),
    "cache": (40.7344, -73.9921, "Union Square", "35 E 13th St, New York, NY", "Club Cache"),
    "joe's pub": (40.7291, -73.9919, "NoHo", "425 Lafayette St, New York, NY", "Joe's Pub"),
    "public theater": (40.7291, -73.9919, "NoHo", "425 Lafayette St, New York, NY", "The Public Theater"),
    "somewhere nowhere": (40.74431, -73.99274, "Chelsea", "112 W 25th St, New York, NY", "Somewhere Nowhere NYC"),
    "somewhere nowhere nyc": (40.74431, -73.99274, "Chelsea", "112 W 25th St, New York, NY", "Somewhere Nowhere NYC"),
    "taj lounge": (40.74105, -73.99292, "Chelsea", "48 W 21st St, New York, NY", "Taj II Lounge"),
    "taj ii": (40.74105, -73.99292, "Chelsea", "48 W 21st St, New York, NY", "Taj II Lounge"),
    "slate nyc": (40.7410, -73.9926, "Chelsea", "54 W 21st St, New York, NY", "Slate NYC"),
    "slate ny": (40.7410, -73.9926, "Chelsea", "54 W 21st St, New York, NY", "Slate NYC"),
    "racket nyc": (40.74308, -74.00572, "Chelsea", "431 W 16th St, New York, NY", "Racket NYC"),
    "racket": (40.74308, -74.00572, "Chelsea", "431 W 16th St, New York, NY", "Racket NYC"),
    "city winery nyc": (40.74344, -74.00990, "Chelsea / Pier 57", "25 11th Ave, New York, NY", "City Winery NYC"),
    "city winery": (40.74344, -74.00990, "Chelsea / Pier 57", "25 11th Ave, New York, NY", "City Winery NYC"),
    "barcade chelsea": (40.7445, -73.9942, "Chelsea", "148 W 24th St, New York, NY", "Barcade (Chelsea)"),
    "magnet theater": (40.74869, -73.99535, "Chelsea", "254 W 29th St, New York, NY", "Magnet Theater"),
    "gotham comedy club": (40.7443, -73.9965, "Chelsea", "208 W 23rd St, New York, NY", "Gotham Comedy Club"),
    "gotham comedy": (40.7443, -73.9965, "Chelsea", "208 W 23rd St, New York, NY", "Gotham Comedy Club"),
    "asylum nyc": (40.74060, -73.98473, "Flatiron", "123 E 24th St, New York, NY", "Asylum NYC"),
    "230 fifth": (40.7440, -73.9882, "Flatiron", "230 5th Ave, New York, NY", "230 Fifth Rooftop"),
    "ysbd": (40.74462, -73.99042, "NoMad / Flatiron", "37 W 26th St, New York, NY", "You Should Be Dancing / YSBD"),
    "you should be dancing": (40.74462, -73.99042, "NoMad / Flatiron", "37 W 26th St, New York, NY", "You Should Be Dancing / YSBD"),
    "frim fram": (40.74462, -73.99042, "NoMad / Flatiron", "37 W 26th St, New York, NY", "Frim Fram Jam (YSBD)"),
    "candela fridays": (40.74462, -73.99042, "NoMad / Flatiron", "37 W 26th St, New York, NY", "Candela Fridays"),
    "the cutting room": (40.74584, -73.98294, "NoMad", "44 E 32nd St, New York, NY", "The Cutting Room"),
    "adelante studios": (40.7471, -73.9877, "NoMad", "25 W 31st St, New York, NY", "Adelante Studios"),
    "adelante": (40.7471, -73.9877, "NoMad", "25 W 31st St, New York, NY", "Adelante Studios"),
    "the high line": (40.7480, -74.0048, "Chelsea", "Gansevoort St & Washington St, New York, NY", "The High Line"),
    "high line": (40.7480, -74.0048, "Chelsea", "Gansevoort St & Washington St, New York, NY", "The High Line"),
    "new york comedy club midtown": (40.7388, -73.9809, "Midtown South", "241 E 24th St, New York, NY", "New York Comedy Club Midtown"),

    # Midtown, Times Square, Hell's Kitchen & Garment District
    "madison square garden": (40.7505, -73.9934, "Midtown", "4 Pennsylvania Plaza, New York, NY", "Madison Square Garden"),
    "msg": (40.7505, -73.9934, "Midtown", "4 Pennsylvania Plaza, New York, NY", "Madison Square Garden"),
    "penn station": (40.7506, -73.9935, "Midtown", "8th Ave & 31st St, New York, NY", "Penn Station"),
    "port authority": (40.75689, -73.99149, "Midtown", "625 8th Ave, New York, NY", "Port Authority Bus Terminal"),
    "port authority bus terminal": (40.75689, -73.99149, "Midtown", "625 8th Ave, New York, NY", "Port Authority Bus Terminal"),
    "pearl studios": (40.75303, -73.99242, "Garment District", "500 8th Ave, New York, NY", "Pearl Studios"),
    "danznik": (40.7533, -73.9909, "Garment District", "240 W 37th St, New York, NY", "Danznik Studios (Midtown Swings)"),
    "danznik studios": (40.7533, -73.9909, "Garment District", "240 W 37th St, New York, NY", "Danznik Studios (Midtown Swings)"),
    "midtown swings": (40.7533, -73.9909, "Garment District", "240 W 37th St, New York, NY", "Midtown Swings (Danznik)"),
    "salsa sabrosa": (40.7501, -73.9950, "Midtown / Chelsea", "410 8th Ave, New York, NY", "Salsa Sabrosa"),
    "bryant park": (40.7536, -73.9832, "Midtown", "42nd St & 6th Ave, New York, NY", "Bryant Park"),
    "columbus circle": (40.7681, -73.9819, "Columbus Circle", "Columbus Circle & Broadway, New York, NY", "Columbus Circle"),
    "columbus circle district": (40.7681, -73.9819, "Columbus Circle", "Columbus Circle & Broadway, New York, NY", "Columbus Circle"),
    "governors island": (40.6908, -74.0169, "Governors Island", "Governors Island, New York, NY", "Governors Island"),
    "times square": (40.7580, -73.9855, "Times Square", "Times Square & Broadway, New York, NY", "Times Square"),
    "times square district": (40.7580, -73.9855, "Times Square", "Times Square & Broadway, New York, NY", "Times Square"),
    "times square (46th-48th st)": (40.7589, -73.9851, "Times Square", "Broadway between 46th & 48th St, New York, NY", "Times Square (46th-48th St)"),
    "diwali at times square": (40.7589, -73.9851, "Times Square", "Broadway between 46th & 48th St, New York, NY", "Times Square (46th-48th St)"),
    "downtown brooklyn partnership": (40.6932, -73.9855, "Downtown Brooklyn", "Fulton St & Flatbush Ave, Brooklyn, NY", "Downtown Brooklyn"),
    "meatpacking district": (40.7408, -74.0080, "Meatpacking District", "Gansevoort St & 9th Ave, New York, NY", "Meatpacking District"),
    "radio city": (40.7599, -73.9799, "Midtown", "1260 6th Ave, New York, NY", "Radio City Music Hall"),
    "radio city music hall": (40.7599, -73.9799, "Midtown", "1260 6th Ave, New York, NY", "Radio City Music Hall"),
    "carnegie hall": (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall"),
    "stern auditorium": (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Stern Auditorium)"),
    "zankel hall": (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Zankel Hall)"),
    "weill recital hall": (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Weill Recital Hall)"),
    "broadway comedy club": (40.7645, -73.9856, "Midtown", "318 W 53rd St, New York, NY", "Broadway Comedy Club"),
    "broadway comedy": (40.7645, -73.9856, "Midtown", "318 W 53rd St, New York, NY", "Broadway Comedy Club"),
    "james earl jones theatre": (40.7593, -73.9830, "Times Square", "138 W 48th St, New York, NY", "James Earl Jones Theatre"),
    "james earl jones": (40.7593, -73.9830, "Times Square", "138 W 48th St, New York, NY", "James Earl Jones Theatre"),
    "cort theatre": (40.7593, -73.9830, "Times Square", "138 W 48th St, New York, NY", "James Earl Jones Theatre"),
    "lena horne theatre": (40.75996, -73.98699, "Times Square", "256 W 47th St, New York, NY", "Lena Horne Theatre"),
    "lena horne": (40.75996, -73.98699, "Times Square", "256 W 47th St, New York, NY", "Lena Horne Theatre"),
    "helen hayes theatre": (40.7577, -73.9873, "Times Square", "240 W 44th St, New York, NY", "Hayes Theater"),
    "hayes theater": (40.7577, -73.9873, "Times Square", "240 W 44th St, New York, NY", "Hayes Theater"),
    "palace theatre": (40.7589, -73.9847, "Times Square", "1564 Broadway, New York, NY", "Palace Theatre"),
    "the town hall": (40.7560, -73.9845, "Times Square", "123 W 43rd St, New York, NY", "The Town Hall"),
    "town hall": (40.7560, -73.9845, "Times Square", "123 W 43rd St, New York, NY", "The Town Hall"),
    "sony hall": (40.7592, -73.9868, "Times Square", "235 W 46th St, New York, NY", "Sony Hall"),
    "connolly's": (40.7573, -73.9837, "Times Square", "121 W 45th St, New York, NY", "Connolly's Pub"),
    "connollys": (40.7573, -73.9837, "Times Square", "121 W 45th St, New York, NY", "Connolly's Pub"),
    "nebula": (40.7548, -73.9855, "Midtown", "135 W 41st St, New York, NY", "Nebula NYC"),
    "nebula nyc": (40.7548, -73.9855, "Midtown", "135 W 41st St, New York, NY", "Nebula NYC"),
    "iguana": (40.76412, -73.98323, "Midtown", "240 W 54th St, New York, NY", "Iguana NYC"),
    "iguana nyc": (40.76412, -73.98323, "Midtown", "240 W 54th St, New York, NY", "Iguana NYC"),
    "kilowatt": (40.7656, -73.9840, "Midtown", "939 8th Ave, New York, NY", "Kilowatt Dance Studio"),
    "kilowatt dance studio": (40.7656, -73.9840, "Midtown", "939 8th Ave, New York, NY", "Kilowatt Dance Studio"),
    "terminal 5": (40.7697, -73.9928, "Hell's Kitchen", "610 W 56th St, New York, NY", "Terminal 5"),
    "harbor nyc": (40.76404, -73.99757, "Hell's Kitchen", "621 W 46th St, New York, NY", "Harbor NYC Rooftop"),
    "hudson river park pier 76": (40.7588, -74.0040, "Hell's Kitchen", "408 12th Ave, New York, NY", "Hudson River Park (Pier 76)"),
    "pier 76": (40.7588, -74.0040, "Hell's Kitchen", "408 12th Ave, New York, NY", "Hudson River Park (Pier 76)"),
    "bella abzug park": (40.7561, -74.0006, "Hudson Yards", "542 W 36th St, New York, NY", "Bella Abzug Park (Hudson Yards)"),
    "the hugh": (40.75841, -73.96994, "Midtown East", "157 E 53rd St, New York, NY", "The Hugh"),
    "estonian house": (40.74520, -73.97615, "Murray Hill", "243 E 34th St, New York, NY", "New York Estonian House"),
    "nypl": (40.7532, -73.9822, "Midtown", "476 5th Ave, New York, NY", "New York Public Library (Schwarzman)"),
    "new york public library": (40.7532, -73.9822, "Midtown", "476 5th Ave, New York, NY", "New York Public Library (Schwarzman)"),
    "dont tell mama": (40.7607, -73.9897, "Midtown / Hell's Kitchen", "343 W 46th St, New York, NY", "Don't Tell Mama"),
    "don't tell mama": (40.7607, -73.9897, "Midtown / Hell's Kitchen", "343 W 46th St, New York, NY", "Don't Tell Mama"),
    "hero nyc": (40.75859, -73.97911, "Midtown", "19 W 49th St, New York, NY", "HERO NYC"),
    "museum of ice cream": (40.72391, -73.99797, "SoHo", "558 Broadway, New York, NY", "Museum of Ice Cream"),
    "the paley center for media": (40.76060, -73.97758, "Midtown", "25 W 52nd St, New York, NY", "The Paley Center for Media"),
    "paley center": (40.76060, -73.97758, "Midtown", "25 W 52nd St, New York, NY", "The Paley Center for Media"),

    # Upper West Side, Upper East Side & Harlem
    "lincoln center": (40.7725, -73.9835, "Upper West Side", "10 Lincoln Center Plaza, New York, NY", "Lincoln Center"),
    "beacon theatre": (40.7803, -73.9814, "Upper West Side", "2124 Broadway, New York, NY", "Beacon Theatre"),
    "symphony space": (40.79391, -73.97289, "Upper West Side", "2537 Broadway, New York, NY", "Symphony Space"),
    "good shepherd": (40.77433, -73.98390, "Upper West Side", "152 W 66th St, New York, NY", "Good Shepherd Faith Presbyterian Church"),
    "kaufman music center": (40.7749, -73.9829, "Upper West Side", "129 W 67th St, New York, NY", "Kaufman Music Center"),
    "merkin concert hall": (40.7749, -73.9829, "Upper West Side", "129 W 67th St, New York, NY", "Merkin Concert Hall"),
    "chamber music society": (40.77382, -73.98315, "Upper West Side", "1941 Broadway, New York, NY", "Chamber Music Society of Lincoln Center"),
    "chamber music society of lincoln center": (40.77382, -73.98315, "Upper West Side", "1941 Broadway, New York, NY", "Chamber Music Society of Lincoln Center"),
    "new york public library for the performing arts": (40.7736, -73.9845, "Lincoln Square", "40 Lincoln Center Plaza, New York, NY", "The New York Public Library for the Performing Arts"),
    "nypl performing arts": (40.7736, -73.9845, "Lincoln Square", "40 Lincoln Center Plaza, New York, NY", "The New York Public Library for the Performing Arts"),
    "lincoln center theater": (40.77355, -73.98450, "Upper West Side", "150 W 65th St, New York, NY", "Lincoln Center Theater"),
    "grand bazaar nyc": (40.78090, -73.97819, "Upper West Side", "100 W 77th St, New York, NY", "Grand Bazaar NYC"),
    "grand bazaar": (40.78090, -73.97819, "Upper West Side", "100 W 77th St, New York, NY", "Grand Bazaar NYC"),
    "new york comedy club upper west side": (40.78282, -73.98017, "Upper West Side", "236 W 78th St, New York, NY", "New York Comedy Club Upper West Side"),
    "hungarian house": (40.77612, -73.95496, "Upper East Side", "213 E 82nd St, New York, NY", "Hungarian House of New York"),
    "bohemian national hall": (40.76913, -73.95643, "Upper East Side", "321 E 73rd St, New York, NY", "Bohemian National Hall"),
    "isham park": (40.8687, -73.9213, "Inwood", "Broadway & Isham St, New York, NY", "Isham Park"),
    "tibet house": (40.73706, -73.99461, "Chelsea", "22 W 15th St, New York, NY", "Tibet House US"),
    "tibet house us": (40.73706, -73.99461, "Chelsea", "22 W 15th St, New York, NY", "Tibet House US"),
    "comic strip live": (40.7749, -73.9536, "Upper East Side", "1568 2nd Ave, New York, NY", "Comic Strip Live NYC"),
    "comic strip live nyc": (40.7749, -73.9536, "Upper East Side", "1568 2nd Ave, New York, NY", "Comic Strip Live NYC"),
    "the met": (40.7794, -73.9632, "Upper East Side", "1000 5th Ave, New York, NY", "The Metropolitan Museum of Art"),
    "metropolitan museum": (40.7794, -73.9632, "Upper East Side", "1000 5th Ave, New York, NY", "The Metropolitan Museum of Art"),
    "the metropolitan museum of art": (40.7794, -73.9632, "Upper East Side", "1000 5th Ave, New York, NY", "The Metropolitan Museum of Art"),
    "american museum of natural history": (40.7813, -73.9740, "Upper West Side", "200 Central Park West, New York, NY", "American Museum of Natural History"),
    "amnh": (40.7813, -73.9740, "Upper West Side", "200 Central Park West, New York, NY", "American Museum of Natural History"),
    "guggenheim": (40.7829, -73.9589, "Upper East Side", "1071 5th Ave, New York, NY", "Solomon R. Guggenheim Museum"),
    "central park": (40.7725, -73.9702, "Central Park", "Central Park, New York, NY", "Central Park"),
    "summerstage": (40.7724, -73.9715, "Central Park", "Rumsey Playfield, Central Park, New York, NY", "Central Park SummerStage"),
    "king jagiello": (40.7725, -73.9702, "Central Park", "Central Park East, New York, NY", "King Jagiello Monument (Central Park)"),
    "hex & company east side": (40.77038, -73.95378, "Upper East Side", "1462 1st Ave, New York, NY 10075", "Hex & Company East Side"),
    "hex & company east": (40.77038, -73.95378, "Upper East Side", "1462 1st Ave, New York, NY 10075", "Hex & Company East Side"),
    "hex and company - east": (40.77038, -73.95378, "Upper East Side", "1462 1st Ave, New York, NY 10075", "Hex & Company East Side"),
    "hex & company union square": (40.73285, -73.9918, "Greenwich Village", "801 Broadway, New York, NY 10003", "Hex & Company Union Square"),
    "hex & company": (40.80651, -73.96550, "Morningside Heights", "2911 Broadway, New York, NY", "Hex & Company"),
    "miller theatre": (40.8080, -73.9634, "Morningside Heights", "2960 Broadway, New York, NY", "Miller Theatre at Columbia University"),
    "miller theatre at columbia university": (40.8080, -73.9634, "Morningside Heights", "2960 Broadway, New York, NY", "Miller Theatre at Columbia University"),
    "shrine": (40.8143, -73.9443, "Harlem", "2271 Adam Clayton Powell Jr Blvd, New York, NY", "Shrine Harlem"),
    "shrine harlem": (40.8143, -73.9443, "Harlem", "2271 Adam Clayton Powell Jr Blvd, New York, NY", "Shrine Harlem"),
    "silvana": (40.80439, -73.95581, "Harlem", "300 W 116th St, New York, NY", "Silvana NYC"),
    "silvana nyc": (40.80439, -73.95581, "Harlem", "300 W 116th St, New York, NY", "Silvana NYC"),
    "apollo theater": (40.8100, -73.9501, "Harlem", "253 W 125th St, New York, NY", "Apollo Theater"),
    "apollo": (40.8100, -73.9501, "Harlem", "253 W 125th St, New York, NY", "Apollo Theater"),
    "united palace": (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace"),
    "united palace theatre": (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace"),
    "united palace theater": (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace"),
    "gw bridge": (40.84887, -73.93842, "Washington Heights", "4211 Broadway, New York, NY", "George Washington Bridge Bus Terminal"),
    "george washington bridge": (40.84887, -73.93842, "Washington Heights", "4211 Broadway, New York, NY", "George Washington Bridge Bus Terminal"),
    "brookfield place": (40.7127, -74.0147, "Battery Park City", "230 Vesey St, New York, NY", "Brookfield Place"),

    # === BROOKLYN ===
    # Williamsburg & Greenpoint
    "brooklyn steel": (40.7193, -73.9388, "East Williamsburg", "319 Frost St, Brooklyn, NY", "Brooklyn Steel"),
    "music hall of williamsburg": (40.7194, -73.9616, "Williamsburg", "66 N 6th St, Brooklyn, NY", "Music Hall of Williamsburg"),
    "warsaw": (40.7224, -73.9489, "Greenpoint", "261 Driggs Ave, Brooklyn, NY", "Warsaw Brooklyn"),
    "warsaw brooklyn": (40.7224, -73.9489, "Greenpoint", "261 Driggs Ave, Brooklyn, NY", "Warsaw Brooklyn"),
    "baby's all right": (40.7101, -73.9634, "Williamsburg", "146 Broadway, Brooklyn, NY", "Baby's All Right"),
    "babys all right": (40.7101, -73.9634, "Williamsburg", "146 Broadway, Brooklyn, NY", "Baby's All Right"),
    "good room": (40.72688, -73.95287, "Greenpoint", "98 Meserole Ave, Brooklyn, NY", "Good Room Greenpoint"),
    "eavesdrop": (40.72485, -73.95136, "Greenpoint", "674 Manhattan Ave, Brooklyn, NY", "Eavesdrop"),
    "troost": (40.73366, -73.95472, "Greenpoint", "1011 Manhattan Ave, Brooklyn, NY", "Troost"),
    "kettl greenpoint": (40.73014, -73.95817, "Greenpoint", "70 Greenpoint Ave, Brooklyn, NY", "Kettl Greenpoint"),
    "black rabbit": (40.72999, -73.95694, "Greenpoint", "91 Greenpoint Ave, Brooklyn, NY", "Black Rabbit"),
    "greenpoint runners": (40.72855, -73.95889, "Greenpoint", "37 Noble St, Brooklyn, NY", "Greenpoint Runners"),
    "index greenpoint": (40.72546, -73.95149, "Greenpoint", "698 Manhattan Ave, Brooklyn, NY", "Index Greenpoint"),
    "north brooklyn parks alliance": (40.72441, -73.94326, "Greenpoint", "McGolrick Park, Brooklyn, NY", "North Brooklyn Parks Alliance"),
    "superior ingredients": (40.72230, -73.95785, "Williamsburg", "74 Wythe Ave, Brooklyn, NY", "Superior Ingredients"),
    "pete's candy store": (40.7183, -73.9501, "Williamsburg", "709 Lorimer St, Brooklyn, NY", "Pete's Candy Store"),
    "skinny dennis": (40.7158, -73.9618, "Williamsburg", "152 Metropolitan Ave, Brooklyn, NY", "Skinny Dennis"),
    "union pool": (40.7150, -73.9517, "Williamsburg", "484 Union Ave, Brooklyn, NY", "Union Pool"),
    "brooklyn comedy collective": (40.70780, -73.94404, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Brooklyn Comedy Collective"),
    "brooklyn bowl": (40.7219, -73.9575, "Williamsburg", "61 Wythe Ave, Brooklyn, NY", "Brooklyn Bowl"),
    "nitehawk cinema prospect park": (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park"),
    "nitehawk cinema - prospect park": (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park"),
    "nitehawk cinema-prospect park": (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park"),
    "nitehawk prospect park": (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park"),
    "the grisly pear midtown": (40.7646, -73.9832, "Hell's Kitchen", "243 W 54th St, New York, NY", "The Grisly Pear Midtown"),
    "the grisly pear - midtown": (40.7646, -73.9832, "Hell's Kitchen", "243 W 54th St, New York, NY", "The Grisly Pear Midtown"),
    "grisly pear midtown": (40.7646, -73.9832, "Hell's Kitchen", "243 W 54th St, New York, NY", "The Grisly Pear Midtown"),
    "city vineyard": (40.7213, -74.0124, "Tribeca", "233 West St, New York, NY", "City Vineyard"),
    "nitehawk cinema": (40.7163, -73.9626, "Williamsburg", "136 Metropolitan Ave, Brooklyn, NY", "Nitehawk Cinema"),
    "nitehawk": (40.7163, -73.9626, "Williamsburg", "136 Metropolitan Ave, Brooklyn, NY", "Nitehawk Cinema"),
    "domino park": (40.7158, -73.9678, "Williamsburg", "15 River St, Brooklyn, NY", "Domino Park"),
    "mccarren parkhouse": (40.72202, -73.95185, "Williamsburg", "855 Lorimer St, Brooklyn, NY", "McCarren Parkhouse"),
    "parkhouse": (40.72202, -73.95185, "Williamsburg", "855 Lorimer St, Brooklyn, NY", "McCarren Parkhouse"),
    "flop house comedy (east village)": (40.7225, -73.9892, "East Village", "201 Allen St, New York, NY", "Flop House Comedy (East Village)"),
    "flop house comedy club (east village)": (40.7225, -73.9892, "East Village", "201 Allen St, New York, NY", "Flop House Comedy (East Village)"),
    "the new york historical": (40.7794, -73.9739, "Upper West Side", "170 Central Park West, New York, NY", "The New York Historical"),
    "brooklyn bridge park": (40.7003, -73.9967, "Brooklyn Heights", "334 Furman St, Brooklyn, NY", "Brooklyn Bridge Park"),
    "brooklyn bridge park - pier 5": (40.6946, -74.0000, "Brooklyn Heights", "Pier 5, Brooklyn, NY", "Brooklyn Bridge Park - Pier 5"),
    "brooklyn bridge park - pier 6": (40.6930, -73.9988, "Brooklyn Heights", "Pier 6, Brooklyn, NY", "Brooklyn Bridge Park - Pier 6"),
    "flop house comedy": (40.71221, -73.95578, "Williamsburg", "362 Grand St, Brooklyn, NY", "Flop House Comedy Club"),
    "flop house": (40.71221, -73.95578, "Williamsburg", "362 Grand St, Brooklyn, NY", "Flop House Comedy Club"),
    "spectacle theater": (40.7125, -73.9628, "Williamsburg", "124 S 3rd St, Brooklyn, NY", "Spectacle Theater"),
    "the box house hotel": (40.73783, -73.95355, "Greenpoint", "77 Box St, Brooklyn, NY", "The Box House Hotel"),
    "box house hotel": (40.73783, -73.95355, "Greenpoint", "77 Box St, Brooklyn, NY", "The Box House Hotel"),
    "java street": (40.73143, -73.95882, "Greenpoint", "59 Java St, Brooklyn, NY", "Java Street Community Garden"),
    "national sawdust": (40.71890, -73.96137, "Williamsburg", "80 N 6th St, Brooklyn, NY", "National Sawdust"),
    "under the k bridge park": (40.7275, -73.9348, "Greenpoint", "Thomas St & Gardner Ave, Brooklyn, NY", "Under the K Bridge Park"),
    "under the k bridge": (40.7275, -73.9348, "Greenpoint", "Thomas St & Gardner Ave, Brooklyn, NY", "Under the K Bridge Park"),
    "saint vitus": (40.7071, -73.9219, "Bushwick", "428 Troutman St, Brooklyn, NY", "Saint Vitus Bar"),
    "saint vitus bar": (40.7071, -73.9219, "Bushwick", "428 Troutman St, Brooklyn, NY", "Saint Vitus Bar"),
    "eris deep space": (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Deep Space"),
    "eris mainstage": (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Mainstage"),
    "st. mazie": (40.71260, -73.95583, "Williamsburg", "345 Grand St, Brooklyn, NY", "St. Mazie"),
    "st mazie": (40.71260, -73.95583, "Williamsburg", "345 Grand St, Brooklyn, NY", "St. Mazie"),
    "old man hustle": (40.7135, -73.9616, "Williamsburg", "308 Bedford Ave, Brooklyn, NY", "Old Man Hustle BKLYN Comedy Club"),
    "old man hustle bklyn comedy club": (40.7135, -73.9616, "Williamsburg", "308 Bedford Ave, Brooklyn, NY", "Old Man Hustle BKLYN Comedy Club"),
    "brooklyn comedy collective pig pen": (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Brooklyn Comedy Collective"),
    "brooklyn art haus": (40.71347, -73.95495, "Williamsburg", "24 Marcy Ave, Brooklyn, NY", "Brooklyn Art Haus"),

    # Bushwick & East Williamsburg
    "elsewhere": (40.7093, -73.9232, "Bushwick", "599 Johnson Ave, Brooklyn, NY", "Elsewhere Brooklyn"),
    "elsewhere brooklyn": (40.7093, -73.9232, "Bushwick", "599 Johnson Ave, Brooklyn, NY", "Elsewhere Brooklyn"),
    "the sultan room": (40.70556, -73.92234, "Bushwick", "234 Starr St, Brooklyn, NY", "The Sultan Room"),
    "sultan room": (40.70556, -73.92234, "Bushwick", "234 Starr St, Brooklyn, NY", "The Sultan Room"),
    "house of yes": (40.7068, -73.9237, "Bushwick", "2 Wyckoff Ave, Brooklyn, NY", "House of Yes"),
    "3 dollar bill": (40.70829, -73.93797, "East Williamsburg", "260 Meserole St, Brooklyn, NY", "3 Dollar Bill"),
    "three dollar bill": (40.70829, -73.93797, "East Williamsburg", "260 Meserole St, Brooklyn, NY", "3 Dollar Bill"),
    "silo": (40.7106, -73.9227, "East Williamsburg", "90 Scott Ave, Brooklyn, NY", "SILO Brooklyn"),
    "silo brooklyn": (40.7106, -73.9227, "East Williamsburg", "90 Scott Ave, Brooklyn, NY", "SILO Brooklyn"),
    "avant gardner": (40.7107, -73.9261, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY", "Avant Gardner"),
    "the brooklyn mirage": (40.7107, -73.9261, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY", "The Brooklyn Mirage"),
    "brooklyn mirage": (40.7107, -73.9261, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY", "The Brooklyn Mirage"),
    "brooklyn made": (40.7070, -73.9221, "Bushwick", "424 Troutman St, Brooklyn, NY", "Brooklyn Made"),
    "market hotel": (40.6969, -73.9347, "Bushwick", "1140 Myrtle Ave, Brooklyn, NY", "Market Hotel"),
    "nowadays": (40.6925, -73.9022, "Ridgewood / Bushwick", "56-06 Cooper Ave, Queens, NY", "Nowadays"),
    "h0l0": (40.69423, -73.90225, "Ridgewood", "1090 Wyckoff Ave, Ridgewood, NY", "H0L0"),
    "paragon": (40.6961, -73.9341, "Bed-Stuy", "990 Broadway, Brooklyn, NY", "Paragon"),
    "gabriela": (40.7218, -73.9583, "Williamsburg", "90 Wythe Ave, Brooklyn, NY", "Gabriela"),
    "mood ring": (40.6977, -73.9269, "Bushwick", "1260 Myrtle Ave, Brooklyn, NY", "Mood Ring"),
    "honey's": (40.7106, -73.9234, "East Williamsburg", "93 Scott Ave, Brooklyn, NY", "Honey's"),
    "honeys": (40.7106, -73.9234, "East Williamsburg", "93 Scott Ave, Brooklyn, NY", "Honey's"),
    "the brooklyn monarch": (40.7107, -73.9358, "East Williamsburg", "23 Meadow St, Brooklyn, NY", "The Brooklyn Monarch"),
    "brooklyn monarch": (40.7107, -73.9358, "East Williamsburg", "23 Meadow St, Brooklyn, NY", "The Brooklyn Monarch"),
    "the meadows": (40.7106, -73.9360, "East Williamsburg", "17 Meadow St, Brooklyn, NY", "The Meadows"),
    "the meadows brooklyn": (40.7106, -73.9360, "East Williamsburg", "17 Meadow St, Brooklyn, NY", "The Meadows"),
    "basement ny": (40.7156, -73.9142, "Maspeth", "52-19 Flushing Ave, Maspeth, NY", "Basement NY"),
    "basement": (40.7156, -73.9142, "Maspeth", "52-19 Flushing Ave, Maspeth, NY", "Basement NY"),
    "bossa nova civic club": (40.69795, -73.92793, "Bushwick", "1271 Myrtle Ave, Brooklyn, NY", "Bossa Nova Civic Club"),
    "bossa nova": (40.69795, -73.92793, "Bushwick", "1271 Myrtle Ave, Brooklyn, NY", "Bossa Nova Civic Club"),
    "jupiter disco": (40.70823, -73.92359, "Bushwick", "1237 Flushing Ave, Brooklyn, NY", "Jupiter Disco"),
    "wonderville": (40.69240, -73.92761, "Bushwick", "1186 Broadway, Brooklyn, NY", "Wonderville"),
    "smashville": (40.69240, -73.92761, "Bushwick", "1186 Broadway, Brooklyn, NY", "Wonderville (Smashville)"),
    "the tiny cupboard": (40.6836, -73.9112, "Bushwick", "10 Cooper St, Brooklyn, NY", "The Tiny Cupboard"),
    "tiny cupboard": (40.6836, -73.9112, "Bushwick", "10 Cooper St, Brooklyn, NY", "The Tiny Cupboard"),
    "the keep": (40.7083, -73.9196, "Bushwick", "205 Cypress Ave, Brooklyn, NY", "The Keep"),
    "alphaville": (40.70049, -73.92586, "Bushwick", "140 Wilson Ave, Brooklyn, NY", "Alphaville"),
    "the broadway": (40.69090, -73.92495, "Bushwick", "1272 Broadway, Brooklyn, NY", "The Broadway"),
    "sleepwalk": (40.70734, -73.93954, "Bushwick", "251 Bushwick Ave, Brooklyn, NY", "Sleepwalk"),
    "the red pavilion": (40.70823, -73.92359, "Bushwick", "1241 Flushing Ave, Brooklyn, NY", "The Red Pavilion"),
    # Dance halls, placed at their address in the city's list (GeoSearch, 2026-12-24)
    "church of the village": (40.73817, -74.00039, "West Village", "201 W 13th St, New York, NY", "The Church of the Village"),
    "camp friendship": (40.66908, -73.98377, "Park Slope", "339 8th St, Brooklyn, NY", "Camp Friendship"),
    "press room": (40.70775, -74.00883, "Financial District", "28 Liberty St, New York, NY", "The Press Room"),   # Alamo Drafthouse's bar
    "empress room": (40.75642, -73.96779, "Midtown East", "987 2nd Ave, New York, NY", "The Empress Room"),
    "three west club": (40.75966, -73.97731, "Midtown", "3 W 51st St, New York, NY", "Three West Club"),
    "new yorker hotel": (40.75274, -73.99364, "Hell's Kitchen", "481 8th Ave, New York, NY", "New Yorker Hotel"),
    "st paul st andrew united methodist church": (40.78895, -73.97729, "Upper West Side", "263 W 86th St, New York, NY", "St Paul St Andrew United Methodist Church"),
    "urbane arts club": (40.64357, -73.96942, "Flatbush", "1016 Beverley Rd, Brooklyn, NY", "The Urbane Arts Club"),
    "red pavilion": (40.70823, -73.92359, "Bushwick", "1241 Flushing Ave, Brooklyn, NY", "The Red Pavilion"),
    "purgatory": (40.6872, -73.9057, "Bushwick", "675 Central Ave, Brooklyn, NY", "Purgatory"),
    "starr bar": (40.70498, -73.92291, "Bushwick", "214 Starr St, Brooklyn, NY", "Starr Bar"),

    # Gowanus, Park Slope, Downtown Brooklyn, Cobble Hill & Bed-Stuy
    "liz's book bar": (40.68117, -73.99395, "Carroll Gardens", "315 Smith St, Brooklyn, NY", "Liz's Book Bar"),
    "lizs book bar": (40.68117, -73.99395, "Carroll Gardens", "315 Smith St, Brooklyn, NY", "Liz's Book Bar"),
    "liz's book_bar": (40.68117, -73.99395, "Carroll Gardens", "315 Smith St, Brooklyn, NY", "Liz's Book Bar"),
    "crown hill theater": (40.67116, -73.95010, "Crown Heights", "763 Nostrand Ave, Brooklyn, NY", "Crown Hill Theater"),
    "mama tried": (40.66052, -74.00078, "Sunset Park", "787 3rd Ave, Brooklyn, NY", "Mama Tried"),
    "brooklyn storehouse": (40.7011, -73.9715, "Brooklyn Navy Yard", "Building 293, Brooklyn Navy Yard, Brooklyn, NY", "Brooklyn Storehouse"),
    "alamo drafthouse (lower manhattan)": (40.70786, -74.00898, "Financial District", "28 Liberty St, New York, NY 10005", "Alamo Drafthouse (Lower Manhattan)"),
    "alamo drafthouse lower manhattan": (40.70786, -74.00898, "Financial District", "28 Liberty St, New York, NY 10005", "Alamo Drafthouse (Lower Manhattan)"),
    "alamo drafthouse (staten island)": (40.56658, -74.10967, "Staten Island", "2636 Hylan Blvd, Staten Island, NY 10306", "Alamo Drafthouse (Staten Island)"),
    "alamo drafthouse staten island": (40.56658, -74.10967, "Staten Island", "2636 Hylan Blvd, Staten Island, NY 10306", "Alamo Drafthouse (Staten Island)"),
    "alamo drafthouse": (40.69107, -73.98287, "Downtown Brooklyn", "445 Albee Square W, Brooklyn, NY", "Alamo Drafthouse Cinema"),
    "alamo drafthouse cinema": (40.69107, -73.98287, "Downtown Brooklyn", "445 Albee Square W, Brooklyn, NY", "Alamo Drafthouse Cinema"),
    "threes brewing": (40.67973, -73.98217, "Gowanus", "333 Douglass St, Brooklyn, NY", "Threes Brewing"),
    "public records": (40.68218, -73.98639, "Gowanus", "233 Butler St, Brooklyn, NY", "Public Records Gowanus"),
    "the bell house": (40.67374, -73.99168, "Gowanus", "149 7th St, Brooklyn, NY", "The Bell House"),
    "bell house": (40.67374, -73.99168, "Gowanus", "149 7th St, Brooklyn, NY", "The Bell House"),
    "littlefield": (40.6786, -73.9834, "Gowanus", "635 Sackett St, Brooklyn, NY", "Littlefield Brooklyn"),
    "littlefield brooklyn": (40.6786, -73.9834, "Gowanus", "635 Sackett St, Brooklyn, NY", "Littlefield Brooklyn"),
    "union hall": (40.6760, -73.9796, "Park Slope", "702 Union St, Brooklyn, NY", "Union Hall Brooklyn"),
    "young ethel's": (40.66722, -73.98828, "Park Slope", "506 5th Ave, Brooklyn, NY", "Young Ethel's"),
    "young ethel": (40.66722, -73.98828, "Park Slope", "506 5th Ave, Brooklyn, NY", "Young Ethel's"),
    "freddy's": (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom"),
    "uniondocs": (40.7083, -73.915, "Ridgewood", "352 Onderdonk Ave, Queens, NY", "UnionDocs"),
    "westbeth (own calendar)": (40.7365, -74.0087, "West Village", "55 Bethune St, New York, NY", "Westbeth"),
    "the morgan library & museum": (40.7492, -73.9814, "Murray Hill", "225 Madison Ave, New York, NY", "The Morgan Library & Museum"),
    "the morgan library + museum": (40.7492, -73.9814, "Murray Hill", "225 Madison Ave, New York, NY", "The Morgan Library & Museum"),
    "the billie holiday theatre": (40.6799, -73.9456, "Bedford-Stuyvesant", "1368 Fulton St, Brooklyn, NY", "The Billie Holiday Theatre"),
    "freddy's bar": (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom"),
    "freddy's bar & backroom": (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom"),
    "freddys bar": (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom"),
    "freddys bar & backroom": (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom"),
    "gold sounds": (40.7026, -73.9296, "Bushwick", "44 Wilson Ave, Brooklyn, NY", "Gold Sounds"),
    "gold sounds bar": (40.7026, -73.9296, "Bushwick", "44 Wilson Ave, Brooklyn, NY", "Gold Sounds"),
    "jalopy theatre": (40.68134, -74.00421, "Red Hook", "315 Columbia St, Brooklyn, NY", "Jalopy Theatre"),
    "jalopy theatre & tavern": (40.68134, -74.00421, "Red Hook", "315 Columbia St, Brooklyn, NY", "Jalopy Theatre"),
    "jalopy": (40.68134, -74.00421, "Red Hook", "315 Columbia St, Brooklyn, NY", "Jalopy Theatre"),
    "flux factory": (40.7524, -73.9347, "Long Island City", "39-31 29th St, Queens, NY", "Flux Factory"),
    "flux iv": (40.7524, -73.9347, "Long Island City", "39-31 29th St, Queens, NY", "Flux Factory"),
    "syndicated bar theater kitchen": (40.7049, -73.9333, "Bushwick", "40 Bogart St, Brooklyn, NY", "Syndicated Bar Theater Kitchen"),
    "syndicated": (40.7049, -73.9333, "Bushwick", "40 Bogart St, Brooklyn, NY", "Syndicated Bar Theater Kitchen"),
    "threes brewing (greenpoint)": (40.7302, -73.9574, "Greenpoint", "113 Franklin St, Brooklyn, NY", "Threes Brewing Greenpoint"),
    "threes brewing greenpoint": (40.7302, -73.9574, "Greenpoint", "113 Franklin St, Brooklyn, NY", "Threes Brewing Greenpoint"),
    "threes brewing (gowanus)": (40.67973, -73.98217, "Gowanus", "333 Douglass St, Brooklyn, NY", "Threes Brewing"),
    "threes brewing (moynihan)": (40.7513, -73.9958, "Midtown West", "421 8th Ave, New York, NY", "Threes Brewing Moynihan"),
    "hive mind books": (40.70102, -73.91748, "Bushwick", "219 Irving Ave, Brooklyn, NY", "Hive Mind Books"),
    "book club bar": (40.72300, -73.98323, "East Village", "197 E 3rd St, New York, NY", "Book Club Bar"),
    "the mysterious bookshop": (40.7153, -74.0091, "TriBeCa", "58 Warren St, New York, NY", "The Mysterious Bookshop"),
    "mysterious bookshop": (40.7153, -74.0091, "TriBeCa", "58 Warren St, New York, NY", "The Mysterious Bookshop"),
    "anyone comics": (40.6688, -73.9511, "Crown Heights", "1216 Union St, Brooklyn, NY", "Anyone Comics"),
    "studio museum in harlem": (40.8086, -73.9476, "Harlem", "144 W 125th St, New York, NY", "Studio Museum in Harlem"),
    "studio museum": (40.8086, -73.9476, "Harlem", "144 W 125th St, New York, NY", "Studio Museum in Harlem"),
    "italian cultural institute of new york": (40.7689, -73.9658, "Upper East Side", "686 Park Ave, New York, NY", "Italian Cultural Institute of New York"),
    "italian cultural institute": (40.7689, -73.9658, "Upper East Side", "686 Park Ave, New York, NY", "Italian Cultural Institute of New York"),
    "hester street fair": (40.7138, -73.9896, "Lower East Side", "185 E Broadway, New York, NY", "Hester Street Fair"),
    "salsa salsa": (40.68268, -73.97912, "Park Slope", "55 4th Ave, Brooklyn, NY", "Salsa Salsa Dance Studio"),
    "salsa salsa dance": (40.68268, -73.97912, "Park Slope", "55 4th Ave, Brooklyn, NY", "Salsa Salsa Dance Studio"),
    "265 4th ave": (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Prospect Park Board Gaming Club"),
    "prospect park board": (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Prospect Park Board Gaming Club"),
    "the brooklyn strategist": (40.6830, -73.9961, "Cobble Hill", "333 Court St, Brooklyn, NY", "The Brooklyn Strategist"),
    "brooklyn strategist": (40.6830, -73.9961, "Cobble Hill", "333 Court St, Brooklyn, NY", "The Brooklyn Strategist"),
    "books are magic": (40.6840, -73.9920, "Cobble Hill", "225 Smith St, Brooklyn, NY", "Books Are Magic"),
    "greenlight bookstore": (40.68605, -73.97469, "Fort Greene", "686 Fulton St, Brooklyn, NY", "Greenlight Bookstore"),
    "greenlight": (40.68605, -73.97469, "Fort Greene", "686 Fulton St, Brooklyn, NY", "Greenlight Bookstore"),
    "bam": (40.6865, -73.9777, "Fort Greene", "30 Lafayette Ave, Brooklyn, NY", "Brooklyn Academy of Music (BAM)"),
    "bam rose cinemas": (40.6865, -73.9777, "Fort Greene", "30 Lafayette Ave, Brooklyn, NY 11217", "BAM Rose Cinemas"),
    "barclays center": (40.6826, -73.9754, "Prospect Heights", "620 Atlantic Ave, Brooklyn, NY", "Barclays Center"),
    "barclays": (40.6826, -73.9754, "Prospect Heights", "620 Atlantic Ave, Brooklyn, NY", "Barclays Center"),
    "brooklyn brainery": (40.67492, -73.96701, "Prospect Heights", "190 Underhill Ave, Brooklyn, NY", "Brooklyn Brainery"),
    "branded saloon": (40.67924, -73.96797, "Prospect Heights", "603 Vanderbilt Ave, Brooklyn, NY", "Branded Saloon"),
    "vanderbilt open streets": (40.6784, -73.9688, "Prospect Heights", "Vanderbilt Ave, Brooklyn, NY", "Vanderbilt Ave Open Streets"),
    "transit museum": (40.6906, -73.9897, "Downtown Brooklyn", "99 Schermerhorn St, Brooklyn, NY", "New York Transit Museum"),
    "abolitionist place": (40.6917, -73.9853, "Downtown Brooklyn", "225 Duffield St, Brooklyn, NY", "Abolitionist Place Park"),
    "abolitionist place park": (40.6917, -73.9853, "Downtown Brooklyn", "225 Duffield St, Brooklyn, NY", "Abolitionist Place Park"),
    "brooklyn paramount": (40.69031, -73.98093, "Downtown Brooklyn", "385 Flatbush Ave Ext, Brooklyn, NY", "Brooklyn Paramount"),
    "roulette intermedium": (40.68568, -73.98074, "Downtown Brooklyn", "509 Atlantic Ave, Brooklyn, NY", "Roulette Intermedium"),
    "roulette": (40.68568, -73.98074, "Downtown Brooklyn", "509 Atlantic Ave, Brooklyn, NY", "Roulette Intermedium"),
    "xanadu": (40.70643, -73.92146, "Bushwick", "262 Starr St, Brooklyn, NY", "Xanadu Roller Arts"),
    "xanadu roller arts": (40.70643, -73.92146, "Bushwick", "262 Starr St, Brooklyn, NY", "Xanadu Roller Arts"),
    "eastville comedy club": (40.68592, -73.98162, "Boerum Hill", "487 Atlantic Ave, Brooklyn, NY", "EastVille Comedy Club"),
    "eastville comedy": (40.68592, -73.98162, "Boerum Hill", "487 Atlantic Ave, Brooklyn, NY", "EastVille Comedy Club"),
    "montague diner": (40.69432, -73.99341, "Brooklyn Heights", "148 Montague St, Brooklyn, NY", "Montague Diner"),
    "sweet catch bk": (40.65738, -73.95052, "Prospect Lefferts", "1222 Nostrand Ave, Brooklyn, NY", "Sweet Catch BK"),
    "vacations bar": (40.70808, -73.92050, "Bushwick", "48 Cypress Ave, Brooklyn, NY", "Vacations Bar & Rooftop"),
    "c'mon everybody": (40.68831, -73.95682, "Bed-Stuy", "325 Franklin Ave, Brooklyn, NY", "C'mon Everybody"),
    "lunatico": (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico"),
    "bar lunatico": (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico"),
    "lunàtico": (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico"),
    "bar lunàtico": (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico"),
    "kings theatre": (40.64604, -73.95735, "Flatbush", "1027 Flatbush Ave, Brooklyn, NY", "Kings Theatre Flatbush"),
    "pioneer works": (40.67922, -74.01213, "Red Hook", "159 Pioneer St, Brooklyn, NY", "Pioneer Works Red Hook"),
    "brooklyn public library": (40.6725, -73.9682, "Grand Army Plaza", "10 Grand Army Plaza, Brooklyn, NY", "Brooklyn Public Library Central"),
    "bpl": (40.6725, -73.9682, "Grand Army Plaza", "10 Grand Army Plaza, Brooklyn, NY", "Brooklyn Public Library Central"),
    "brooklyn public library central branch": (40.6725, -73.9682, "Grand Army Plaza", "10 Grand Army Plaza, Brooklyn, NY", "Brooklyn Public Library Central"),
    "brooklyn museum": (40.6713, -73.9638, "Prospect Heights", "200 Eastern Parkway, Brooklyn, NY 11238", "Brooklyn Museum"),

    # === QUEENS ===
    "knockdown center": (40.71560, -73.91418, "Maspeth", "52-19 Flushing Ave, Queens, NY", "Knockdown Center"),
    "tv eye": (40.69792, -73.90533, "Ridgewood", "1647 Weirfield St, Queens, NY", "TV Eye Ridgewood"),
    "trans-pecos": (40.6974, -73.9059, "Ridgewood", "915 Wyckoff Ave, Queens, NY", "Trans-Pecos"),
    "nowadays": (40.6928, -73.9015, "Ridgewood", "56-06 Cooper Ave, Queens, NY", "Nowadays"),
    "h0l0": (40.6942, -73.9023, "Ridgewood", "1090 Wyckoff Ave, Queens, NY", "H0L0"),
    "bar freda": (40.70159, -73.90519, "Ridgewood", "801 Seneca Ave, Queens, NY", "Bar Freda"),
    "the windjammer": (40.70907, -73.90705, "Ridgewood", "552 Grandview Ave, Queens, NY", "The Windjammer"),
    "windjammer": (40.70907, -73.90705, "Ridgewood", "552 Grandview Ave, Queens, NY", "The Windjammer"),
    "gottscheer hall": (40.70687, -73.90550, "Ridgewood", "657 Fairview Ave, Queens, NY", "Gottscheer Hall"),
    "topos bookstore": (40.7035, -73.9042, "Ridgewood", "788 Woodward Ave, Queens, NY", "Topos Bookstore Cafe"),
    "topos bookstore cafe": (40.7035, -73.9042, "Ridgewood", "788 Woodward Ave, Queens, NY", "Topos Bookstore Cafe"),
    "q.e.d.": (40.77556, -73.91494, "Astoria", "27-16 23rd Ave, Queens, NY", "Q.E.D. Astoria"),
    "qed astoria": (40.77556, -73.91494, "Astoria", "27-16 23rd Ave, Queens, NY", "Q.E.D. Astoria"),
    "qed": (40.77556, -73.91494, "Astoria", "27-16 23rd Ave, Queens, NY", "Q.E.D. Astoria"),
    "grove 34": (40.7611, -73.9226, "Astoria", "31-83 34th St, Queens, NY", "Grove 34"),
    "grove 34 astoria": (40.7611, -73.9226, "Astoria", "31-83 34th St, Queens, NY", "Grove 34"),
    "bohemian hall": (40.7728, -73.9157, "Astoria", "29-19 24th Ave, Queens, NY", "Bohemian Hall & Beer Garden"),
    "bohemian hall & beer garden": (40.7728, -73.9157, "Astoria", "29-19 24th Ave, Queens, NY", "Bohemian Hall & Beer Garden"),
    "singlecut beersmiths": (40.7782, -73.9022, "Astoria", "19-33 37th St, Queens, NY", "SingleCut Beersmiths QNS"),
    "singlecut": (40.7782, -73.9022, "Astoria", "19-33 37th St, Queens, NY", "SingleCut Beersmiths QNS"),
    "albatross bar": (40.7705, -73.9115, "Astoria", "36-19 24th Ave, Queens, NY", "Albatross Bar"),
    "sek'end sun": (40.7618, -73.9235, "Astoria", "32-11 Broadway, Queens, NY", "Sek'end Sun"),
    "madam marie's": (40.76038, -73.92151, "Astoria", "35-15 Broadway, Queens, NY", "Madam Marie's"),
    "heart of gold": (40.76167, -73.91832, "Astoria", "37-14 31st Ave, Queens, NY", "Heart of Gold"),
    "sweet afton": (40.76537, -73.91901, "Astoria", "30-09 34th St, Queens, NY", "Sweet Afton"),
    "the wolfhound": (40.7634, -73.9152, "Astoria", "38-14 30th Ave, Queens, NY", "The Wolfhound"),
    "wolfhound": (40.7634, -73.9152, "Astoria", "38-14 30th Ave, Queens, NY", "The Wolfhound"),
    "31st avenue open street": (40.7635, -73.9206, "Astoria", "31st Ave & 34th St, Queens, NY", "31st Avenue Open Street"),
    "the last word": (40.77532, -73.91003, "Astoria", "31-30 Ditmars Blvd, Queens, NY", "The Last Word"),
    "last word": (40.77532, -73.91003, "Astoria", "31-30 Ditmars Blvd, Queens, NY", "The Last Word"),
    "the gaf astoria": (40.76085, -73.90897, "Astoria", "47-22 30th Ave, Queens, NY", "The Gaf Astoria"),
    "the ditty": (40.77491, -73.90853, "Astoria", "35-03 Ditmars Blvd, Queens, NY", "The Ditty"),
    "judy & punch": (40.7655, -73.9188, "Astoria", "34-08 30th Ave, Queens, NY", "Judy & Punch"),
    "judy and punch": (40.7655, -73.9188, "Astoria", "34-08 30th Ave, Queens, NY", "Judy & Punch"),
    "mosaic": (40.7747, -73.9184, "Astoria", "25-19 24th Ave, Queens, NY", "Mosaic Astoria"),
    "corner bistro east": (40.7255, -73.9838, "East Village", "94 Avenue A, New York, NY", "Corner Bistro East"),
    "hunters point south park": (40.7418, -73.9587, "Long Island City", "50th Ave & Center Blvd, Queens, NY", "Hunters Point South Park"),
    "hunters point": (40.7418, -73.9587, "Long Island City", "50th Ave & Center Blvd, Queens, NY", "Hunters Point South Park"),
    "gantry plaza state park": (40.7455, -73.9587, "Long Island City", "4-09 47th Rd, Queens, NY", "Gantry Plaza State Park"),
    "gantry plaza": (40.7455, -73.9587, "Long Island City", "4-09 47th Rd, Queens, NY", "Gantry Plaza State Park"),
    "culture lab lic": (40.7476, -73.9541, "Long Island City", "5-25 46th Ave, Queens, NY", "Culture Lab LIC"),
    "culture lab": (40.7476, -73.9541, "Long Island City", "5-25 46th Ave, Queens, NY", "Culture Lab LIC"),
    "fifth hammer brewing": (40.74643, -73.95156, "Long Island City", "10-28 46th Ave, Queens, NY", "Fifth Hammer Brewing Co."),
    "fifth hammer": (40.74643, -73.95156, "Long Island City", "10-28 46th Ave, Queens, NY", "Fifth Hammer Brewing Co."),
    "focal point beer co": (40.7501, -73.9482, "Long Island City", "43-50 12th St, Queens, NY", "Focal Point Beer Co."),
    "focal point": (40.7501, -73.9482, "Long Island City", "43-50 12th St, Queens, NY", "Focal Point Beer Co."),
    "rockaway brewing co": (40.7471, -73.9548, "Long Island City", "46-01 5th St, Queens, NY", "Rockaway Brewing Co."),
    "moma ps1": (40.7456, -73.9472, "Long Island City", "22-25 Jackson Ave, Queens, NY", "MoMA PS1"),
    "museum of the moving image": (40.7563, -73.9239, "Astoria", "36-01 35th Ave, Queens, NY", "Museum of the Moving Image"),
    "socrates sculpture": (40.7686, -73.9360, "Long Island City", "32-01 Vernon Blvd, Queens, NY", "Socrates Sculpture Park"),
    "socrates sculpture park": (40.7686, -73.9360, "Long Island City", "32-01 Vernon Blvd, Queens, NY", "Socrates Sculpture Park"),
    "alewife brewing": (40.74695, -73.92524, "Sunnyside", "41-11 39th St, Queens, NY", "Alewife Brewing"),
    "alewife": (40.74695, -73.92524, "Sunnyside", "41-11 39th St, Queens, NY", "Alewife Brewing"),
    "sanger hall": (40.7459, -73.9154, "Sunnyside", "48-20 Skillman Ave, Queens, NY", "Sanger Hall"),
    "the skillman": (40.7463, -73.9185, "Sunnyside", "45-20 Skillman Ave, Queens, NY", "The Skillman"),
    "donovan's pub": (40.74516, -73.90694, "Woodside", "57-24 Roosevelt Ave, Queens, NY", "Donovan's Pub"),
    "terraza 7": (40.7476, -73.8818, "Elmhurst / Jackson Heights", "40-19 Gleane St, Queens, NY", "Terraza 7"),
    "terrasa 7": (40.7476, -73.8818, "Elmhurst / Jackson Heights", "40-19 Gleane St, Queens, NY", "Terraza 7"),
    "34th avenue open street": (40.7536, -73.8888, "Jackson Heights", "34th Ave & 78th St, Queens, NY", "34th Avenue Open Street"),
    "diversity plaza": (40.7472, -73.8914, "Jackson Heights", "37th Rd & 74th St, Queens, NY", "Diversity Plaza"),
    "the world's borough bookshop": (40.75257, -73.89350, "Jackson Heights", "34-06 73rd St, Queens, NY", "The World's Borough Bookshop"),
    "world's borough bookshop": (40.75257, -73.89350, "Jackson Heights", "34-06 73rd St, Queens, NY", "The World's Borough Bookshop"),
    "82nd street partnership": (40.74957, -73.88424, "Jackson Heights", "37-06 82nd St, Jackson Heights, NY", "82nd Street Partnership"),
    "d'antigua restaurant bar": (40.75567, -73.88329, "Jackson Heights", "84-16 Northern Blvd, Jackson Heights, NY", "D'Antigua Restaurant Bar"),
    "d'antigua": (40.75567, -73.88329, "Jackson Heights", "84-16 Northern Blvd, Jackson Heights, NY", "D'Antigua Restaurant Bar"),
    "espresso 77": (40.75013, -73.88885, "Jackson Heights", "35-57 77th St, Jackson Heights, NY", "Espresso 77"),
    "the queensboro": (40.75553, -73.88719, "Jackson Heights", "80-02 Northern Blvd, Jackson Heights, NY", "The Queensboro"),
    "flushing town hall": (40.76388, -73.83007, "Flushing", "137-35 Northern Blvd, Queens, NY", "Flushing Town Hall"),
    "queens museum": (40.7458, -73.8467, "Flushing Meadows", "New York City Building, Flushing Meadows Corona Park, Queens, NY", "Queens Museum"),
    "queens theatre": (40.7443, -73.8444, "Flushing Meadows", "14 United Nations Ave S, Flushing Meadows Corona Park, Queens, NY", "Queens Theatre"),
    "queens botanical garden": (40.7510, -73.8290, "Flushing", "43-50 Main St, Queens, NY", "Queens Botanical Garden"),
    "queens county farm museum": (40.7478, -73.7244, "Floral Park / Glen Oaks", "73-50 Little Neck Pkwy, Queens, NY", "Queens County Farm Museum"),
    "queens farm": (40.7478, -73.7244, "Floral Park / Glen Oaks", "73-50 Little Neck Pkwy, Queens, NY", "Queens County Farm Museum"),
    "louis armstrong house museum": (40.75458, -73.86155, "Corona", "34-56 107th St, Queens, NY", "Louis Armstrong House Museum"),
    "louis armstrong house": (40.75458, -73.86155, "Corona", "34-56 107th St, Queens, NY", "Louis Armstrong House Museum"),
    "kupferberg center for the arts": (40.73619, -73.81616, "Flushing / Kew Gardens Hills", "65-30 Kissena Blvd, Queens, NY", "Kupferberg Center for the Arts"),
    "kupferberg center": (40.73619, -73.81616, "Flushing / Kew Gardens Hills", "65-30 Kissena Blvd, Queens, NY", "Kupferberg Center for the Arts"),
    "jamaica center for arts & learning": (40.7037, -73.7984, "Jamaica", "161-04 Jamaica Ave, Queens, NY", "Jamaica Center for Arts & Learning (JCAL)"),
    "jcal": (40.7037, -73.7984, "Jamaica", "161-04 Jamaica Ave, Queens, NY", "Jamaica Center for Arts & Learning (JCAL)"),
    "forest hills stadium": (40.7202, -73.8447, "Forest Hills", "1 Tennis Pl, Queens, NY", "Forest Hills Stadium"),
    "forest hills": (40.7202, -73.8447, "Forest Hills", "1 Tennis Pl, Queens, NY", "Forest Hills Stadium"),
    "citi field": (40.75701, -73.84464, "Flushing", "41 Seaver Way, Queens, NY", "Citi Field"),
    "noguchi museum": (40.76681, -73.93809, "Long Island City / Astoria", "9-01 33rd Rd, Queens, NY", "The Noguchi Museum"),
    "the noguchi museum": (40.76681, -73.93809, "Long Island City / Astoria", "9-01 33rd Rd, Queens, NY", "The Noguchi Museum"),
    "queens night market": (40.7476, -73.8519, "Flushing Meadows", "47-01 111th St, Queens, NY", "Queens Night Market"),
    "new york hall of science": (40.7476, -73.8519, "Flushing Meadows", "47-01 111th St, Queens, NY", "New York Hall of Science"),
    "hall of science": (40.7476, -73.8519, "Flushing Meadows", "47-01 111th St, Queens, NY", "New York Hall of Science"),
    "rockaway beach boardwalk": (40.5835, -73.8185, "Rockaway Beach", "Beach 97th St & Shore Front Pkwy, Queens, NY", "Rockaway Beach Boardwalk"),

    # === THE BRONX ===
    "yankee stadium": (40.8296, -73.9262, "South Bronx", "1 E 161st St, Bronx, NY", "Yankee Stadium"),
    "lehman center": (40.87461, -73.89284, "Bedford Park", "250 Bedford Park Blvd W, Bronx, NY", "Lehman Center"),
    "lehman center for the performing arts": (40.87461, -73.89284, "Bedford Park", "250 Bedford Park Blvd W, Bronx, NY", "Lehman Center"),
    "bronx zoo": (40.8506, -73.8770, "Bronx Park", "2300 Southern Blvd, Bronx, NY", "Bronx Zoo"),
    "new york botanical garden": (40.8624, -73.8778, "Bronx Park", "2900 Southern Blvd, Bronx, NY", "New York Botanical Garden"),
    "nybg": (40.8624, -73.8778, "Bronx Park", "2900 Southern Blvd, Bronx, NY", "New York Botanical Garden"),
    "wave hill": (40.89889, -73.91244, "Riverdale", "4900 Independence Ave, Bronx, NY", "Wave Hill Public Garden"),

    # === STATEN ISLAND ===
    "st. george theatre": (40.6424, -74.0772, "St. George", "35 Hyatt St, Staten Island, NY", "St. George Theatre"),
    "snug harbor": (40.6438, -74.1018, "Livingston", "1000 Richmond Terrace, Staten Island, NY", "Snug Harbor Cultural Center"),
    "conference house": (40.5034, -74.2531, "Tottenville", "298 Satterlee St, Staten Island, NY", "Conference House Park"),

    # === LOCAL COMMUNITY HUBS, BOOKSHOPS & NEIGHBORHOOD MEETS ===
    "astoria bookshop": (40.7564, -73.9308, "Astoria", "36-19 30th St, Queens, NY", "The Astoria Bookshop"),
    "the astoria bookshop": (40.7564, -73.9308, "Astoria", "36-19 30th St, Queens, NY", "The Astoria Bookshop"),
    "community bookstore": (40.67266, -73.97643, "Park Slope", "143 7th Ave, Brooklyn, NY", "Community Bookstore"),
    "yu & me books": (40.71496, -73.99944, "Chinatown", "44 Mulberry St, New York, NY", "Yu & Me Books"),
    "yu and me books": (40.71496, -73.99944, "Chinatown", "44 Mulberry St, New York, NY", "Yu & Me Books"),
    "rizzoli bookstore": (40.74370, -73.98930, "NoMad", "1133 Broadway, New York, NY", "Rizzoli Bookstore"),
    "center for fiction": (40.6869, -73.9789, "Fort Greene", "15 Lafayette Ave, Brooklyn, NY", "The Center for Fiction"),
    "the center for fiction": (40.6869, -73.9789, "Fort Greene", "15 Lafayette Ave, Brooklyn, NY", "The Center for Fiction"),
    "sip & play": (40.6681, -73.9869, "Park Slope", "471 5th Ave, Brooklyn, NY", "Sip & Play"),
    "sip and play": (40.6681, -73.9869, "Park Slope", "471 5th Ave, Brooklyn, NY", "Sip & Play"),
    "pete's candy store": (40.71810, -73.95029, "Williamsburg", "709 Lorimer St, Brooklyn, NY", "Pete's Candy Store"),
    "the craic": (40.71854, -73.95516, "Williamsburg", "488 Driggs Ave, Brooklyn, NY", "The Craic"),
    "sunswick 35/35": (40.75633, -73.92575, "Astoria", "35-02 35th St, Queens, NY", "Sunswick 35/35"),
    "boobie trap": (40.7002, -73.9161, "Bushwick", "308 Bleecker St, Brooklyn, NY", "The Boobie Trap"),
    "the boobie trap": (40.7002, -73.9161, "Bushwick", "308 Bleecker St, Brooklyn, NY", "The Boobie Trap"),
    "the dead poet": (40.78499, -73.97733, "Upper West Side", "450 Amsterdam Ave, New York, NY", "The Dead Poet"),
    "slattery's midtown pub": (40.7492, -73.9832, "Midtown", "8 E 36th St, New York, NY", "Slattery's Midtown Pub"),
    "11th st bar": (40.72805, -73.98126, "East Village", "510 E 11th St, New York, NY", "The 11th St Bar"),
    "the 11th st bar": (40.72805, -73.98126, "East Village", "510 E 11th St, New York, NY", "The 11th St Bar"),
    "phoenix bar": (40.7300, -73.9812, "East Village", "447 E 13th St, New York, NY", "Phoenix Bar"),
    "paddy reilly's music bar": (40.74166, -73.97852, "Kips Bay", "519 2nd Ave, New York, NY", "Paddy Reilly's Music Bar"),
    "paddy reillys": (40.74166, -73.97852, "Kips Bay", "519 2nd Ave, New York, NY", "Paddy Reilly's Music Bar"),
    "hartley's": (40.68254, -73.96131, "Clinton Hill", "14 Putnam Ave, Brooklyn, NY", "Hartley's"),
    "hartleys": (40.68254, -73.96131, "Clinton Hill", "14 Putnam Ave, Brooklyn, NY", "Hartley's"),
    "an beal bocht cafe": (40.88752, -73.90501, "Riverdale", "445 W 238th St, Bronx, NY", "An Beal Bocht Cafe"),
    "the ear inn": (40.7258, -74.0097, "SoHo", "326 Spring St, New York, NY", "The Ear Inn"),
    "ear inn": (40.7258, -74.0097, "SoHo", "326 Spring St, New York, NY", "The Ear Inn"),
    "arthur's tavern": (40.73321, -74.00345, "West Village", "57 Grove St, New York, NY", "Arthur's Tavern"),
    "arthurs tavern": (40.73321, -74.00345, "West Village", "57 Grove St, New York, NY", "Arthur's Tavern"),
    "mccarren park track": (40.7202, -73.9525, "Williamsburg", "Driggs Ave & Lorimer St, Brooklyn, NY", "McCarren Park Track"),
    "grand army plaza": (40.6738, -73.9701, "Park Slope", "Grand Army Plaza, Brooklyn, NY", "Grand Army Plaza"),
    "astoria park track": (40.7785, -73.9238, "Astoria", "19th St & 23rd Ave, Queens, NY", "Astoria Park"),
    "travers park (jackson heights)": (40.7546, -73.8890, "Jackson Heights", "34th Ave & 78th St, Queens, NY", "Travers Park"),
    "travers park": (40.7546, -73.8890, "Jackson Heights", "34th Ave & 78th St, Queens, NY", "Travers Park"),
    "inwood hill park": (40.8698, -73.9262, "Inwood", "218th St & Indian Rd, New York, NY", "Inwood Hill Park"),
    "fort tryon park": (40.8627, -73.9317, "Washington Heights", "741 Fort Washington Ave, New York, NY", "Fort Tryon Park"),
    "rockefeller plaza": (40.75912, -73.97755, "Midtown", "45 Rockefeller Plaza, New York, NY", "Rockefeller Plaza"),
    "little italy (mulberry st)": (40.7185, -73.9975, "Little Italy", "Mulberry St between Canal & Houston, New York, NY", "Little Italy"),
    "atlantic avenue (brooklyn)": (40.6895, -73.9890, "Brooklyn Heights", "Atlantic Ave between 4th Ave & Hicks St, Brooklyn, NY", "Atlantic Avenue"),
    "talea beer co": (40.7188, -73.9482, "Williamsburg", "87 Richardson St, Brooklyn, NY", "Talea Beer Co"),
    "talea beer co (williamsburg)": (40.7188, -73.9482, "Williamsburg", "87 Richardson St, Brooklyn, NY", "Talea Beer Co (Williamsburg)"),
    "talea beer co (cobble hill)": (40.68716, -73.99086, "Cobble Hill", "61 Bergen St, Brooklyn, NY", "Talea Beer Co (Cobble Hill)"),
    "torch & crown brewing company": (40.72593, -74.00479, "SoHo", "12 Vandam St, New York, NY", "Torch & Crown Brewing Company"),
    "torch and crown": (40.72593, -74.00479, "SoHo", "12 Vandam St, New York, NY", "Torch & Crown Brewing Company"),
    "brooklyn brainery": (40.67492, -73.96701, "Prospect Heights", "190 Underhill Ave, Brooklyn, NY", "Brooklyn Brainery"),
    "nyc resistor": (40.6834, -73.9818, "Boerum Hill", "87 3rd Ave, Brooklyn, NY", "NYC Resistor"),
    "twenty sided store": (40.71221, -73.95578, "Williamsburg", "362 Grand St, Brooklyn, NY", "Twenty Sided Store"),
    "brooklan": (40.70523, -73.92456, "Bushwick", "339 Troutman St, Brooklyn, NY", "BrookLAN"),
    "nook": (40.70523, -73.92456, "Bushwick", "45 Irving Ave, Brooklyn, NY", "Nook"),
    "mccarren parkhouse": (40.72202, -73.95185, "Williamsburg / Greenpoint", "855 Lorimer St, Brooklyn, NY", "McCarren Parkhouse"),
    "spritzenhaus33": (40.72331, -73.95304, "Greenpoint", "33 Nassau Ave, Brooklyn, NY", "Spritzenhaus33"),
    "kent ale house": (40.72234, -73.95927, "Williamsburg", "51 Kent Ave, Brooklyn, NY", "Kent Ale House"),
    "old stone house": (40.6728, -73.9845, "Park Slope", "336 3rd St, Brooklyn, NY", "Old Stone House"),
    "intrepid museum": (40.7647, -74.0008, "Hell's Kitchen", "Pier 86, W 46th St & 12th Ave, New York, NY", "Intrepid Museum"),
    "salt marsh nature center (marine park)": (40.6041, -73.9306, "Marine Park", "3302 Avenue U, Brooklyn, NY", "Salt Marsh Nature Center"),
    "blue heron nature center": (40.53087, -74.17778, "Annadale", "222 Poillon Ave, Staten Island, NY 10312", "Blue Heron Nature Center"),
    "salt marsh nature center": (40.6041, -73.9306, "Marine Park", "3302 Avenue U, Brooklyn, NY", "Salt Marsh Nature Center"),
    "brooklyn society for ethical culture": (40.67537, -73.98409, "Park Slope", "269 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture"),
    "new york society for ethical culture": (40.77084, -73.98019, "Upper West Side", "2 W 64th St, New York, NY", "New York Society for Ethical Culture"),
    "265 4th ave": (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture"),
    "269 4th ave": (40.67537, -73.98409, "Park Slope", "269 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture"),
    "whoopsie daisy": (40.66869, -73.95316, "Crown Heights", "225 Rogers Ave, Brooklyn, NY", "Whoopsie Daisy"),
    "ange noir cafe": (40.70426, -73.93419, "Bushwick", "247 Varet St, Brooklyn, NY", "Ange Noir Cafe"),
    "city league coffee roasters": (40.6352, -74.0235, "Bay Ridge", "6808 4th Ave, Brooklyn, NY", "City League Coffee Roasters"),
    "kew & willow books": (40.70787, -73.83074, "Kew Gardens", "81-63 Lefferts Blvd, Queens, NY", "Kew & Willow Books"),
    "kew and willow books": (40.70787, -73.83074, "Kew Gardens", "81-63 Lefferts Blvd, Queens, NY", "Kew & Willow Books"),
    "astoria food pantry": (40.76610, -73.91358, "Astoria", "25-82 Steinway St, Queens, NY", "Astoria Food Pantry"),
    "cobblestones pub": (40.71498, -73.83274, "Forest Hills", "117-18 Queens Blvd, Queens, NY", "Cobblestones Pub"),
    "pete's grill": (40.74360, -73.92557, "Sunnyside", "39-14 Queens Blvd, Queens, NY", "Pete's Grill"),
    "the queensboro": (40.7556, -73.8869, "Jackson Heights", "80-02 Northern Blvd, Queens, NY", "The Queensboro"),
    "glow cultural center": (40.75791, -73.83070, "Flushing", "133-29 41st Ave, Flushing, NY", "Glow Cultural Center"),
    "glow community center": (40.75791, -73.83070, "Flushing", "133-29 41st Ave, Flushing, NY", "Glow Cultural Center"),
    "card quest inc.": (40.75178, -73.85431, "Corona", "112-02 Roosevelt Ave, Corona, NY", "Card Quest Inc."),
    "card quest": (40.75178, -73.85431, "Corona", "112-02 Roosevelt Ave, Corona, NY", "Card Quest Inc."),
    "sheraton laguardia east hotel": (40.75954, -73.83148, "Flushing", "135-20 39th Ave, Flushing, NY", "Sheraton LaGuardia East Hotel"),
    "four points by sheraton flushing": (40.76478, -73.83234, "Flushing", "33-68 Farrington St, Flushing, NY", "Four Points by Sheraton Flushing"),
    "queens center mall": (40.73463, -73.87071, "Elmhurst", "90-15 Queens Blvd, Elmhurst, NY", "Queens Center Mall"),
    "cozy art land": (40.74759, -73.95066, "Long Island City", "10-40 45th Ave, Long Island City, NY", "Cozy Art Land"),
    "queens library at flushing": (40.75774, -73.82884, "Flushing", "41-17 Main St, Flushing, NY", "Queens Library at Flushing"),
    "doubletree lga hilton": (40.76691, -73.86691, "East Elmhurst", "104-04 Ditmars Blvd, East Elmhurst, NY", "DoubleTree by Hilton New York LaGuardia Airport"),
    "st. louise de marillac hall": (40.72190, -73.79498, "Jamaica Estates", "80-00 Utopia Pkwy, Queens, NY", "St. Louise de Marillac Hall (St. John's University)"),
    "our lady of mt carmel parish gym": (40.77097, -73.92380, "Astoria", "23-25 Newtown Ave, Astoria, NY", "Our Lady of Mt. Carmel Parish Gym"),
    "maxs bratwurst und bier": (40.76103, -73.90942, "Astoria", "47-02 30th Ave, Queens, NY", "Max Bratwurst und Bier"),
    "tech incubator at queens college": (40.7367, -73.8202, "Flushing", "65-30 Kissena Blvd, Queens, NY", "Tech Incubator at Queens College"),
    "downtown galway hooker": (40.7347, -74.0016, "West Village", "133 7th Ave S, New York, NY", "Downtown Galway Hooker"),
    "cellar dog": (40.7336, -74.0036, "West Village", "75 Christopher St, New York, NY", "Cellar Dog"),
    "royal palms shuffleboard club": (40.6788, -73.9875, "Gowanus", "514 Union St, Brooklyn, NY", "Royal Palms Shuffleboard Club"),
    "the royal palms shuffleboard club": (40.6788, -73.9875, "Gowanus", "514 Union St, Brooklyn, NY", "Royal Palms Shuffleboard Club"),
    "barcade brooklyn": (40.7121, -73.9511, "Williamsburg", "388 Union Ave, Brooklyn, NY", "Barcade Brooklyn"),
    "barcade chelsea": (40.74426, -73.99450, "Chelsea", "148 W 24th St, New York, NY", "Barcade Chelsea"),
    "jackbar": (40.71183, -73.95718, "Williamsburg", "143 Havemeyer St, Brooklyn, NY", "Jackbar"),
    "sunshine laundromat & pinball": (40.7294, -73.9538, "Greenpoint", "860 Manhattan Ave, Brooklyn, NY", "Sunshine Laundromat & Pinball"),
    "sunshine laundromat": (40.7294, -73.9538, "Greenpoint", "860 Manhattan Ave, Brooklyn, NY", "Sunshine Laundromat & Pinball"),
    "break bar & billiards": (40.7615, -73.9242, "Astoria", "32-04 Broadway, Queens, NY", "Break Bar & Billiards"),
    "break bar": (40.7615, -73.9242, "Astoria", "32-04 Broadway, Queens, NY", "Break Bar & Billiards"),
    "pig beach bbq queens": (40.75508, -73.92511, "Astoria", "35-37 36th St, Queens, NY", "Pig Beach BBQ Queens"),
    "chilo's": (40.68837, -73.95690, "Bed-Stuy", "323 Franklin Ave, Brooklyn, NY", "Chilo's"),
    "chilo's greenwood": (40.65969, -73.99571, "Sunset Park", "740 5th Ave, Brooklyn, NY 11215", "Chilo's Greenwood"),
    "chilos": (40.68837, -73.95690, "Bed-Stuy", "323 Franklin Ave, Brooklyn, NY", "Chilo's"),
    "the juilliard school": (40.7737, -73.9832, "Lincoln Square", "60 Lincoln Center Plaza, New York, NY", "The Juilliard School"),
    # === Pinned 2026-11-05 from OpenStreetMap (Nominatim) / NYC GeoSearch lookups ===
    'chelsea piers': (40.7467, -74.00998, 'Chelsea District', '62 Chelsea Piers, New York, NY', 'Chelsea Piers'),
    'chelsea piers sports & entertainment complex': (40.7467, -74.00998, 'Chelsea District', '62 Chelsea Piers, New York, NY', 'Chelsea Piers'),
    'muse paintbar - tribeca': (40.7177, -74.01041, 'Tribeca', '329 Greenwich Street, New York, NY', 'Muse Paintbar Tribeca'),
    'muse paintbar tribeca': (40.7177, -74.01041, 'Tribeca', '329 Greenwich Street, New York, NY', 'Muse Paintbar Tribeca'),
    'upright citizens brigade (ucb)': (40.7322, -73.9861, 'East Village', '242 E 14th St, New York, NY', 'Upright Citizens Brigade (UCB)'),
    'upright citizens brigade': (40.7322, -73.9861, 'East Village', '242 E 14th St, New York, NY', 'Upright Citizens Brigade (UCB)'),
    'ucb': (40.7322, -73.9861, 'East Village', '242 E 14th St, New York, NY', 'Upright Citizens Brigade (UCB)'),
    'ucb theatre': (40.7322, -73.9861, 'East Village', '242 E 14th St, New York, NY', 'Upright Citizens Brigade (UCB)'),
    'upright citizens brigade theatre': (40.7322, -73.9861, 'East Village', '242 E 14th St, New York, NY', 'Upright Citizens Brigade (UCB)'),
    'john f. kennedy international airport': (40.64295, -73.77937, 'Queens', 'JFK Access Road, Queens, NY', 'JFK Airport'),
    'jfk airport': (40.64295, -73.77937, 'Queens', 'JFK Access Road, Queens, NY', 'JFK Airport'),
    'the wood shop': (40.71081, -73.9363, 'Brooklyn', '21 Meadow Street, Brooklyn, NY', 'The Wood Shop'),
    'new york city center': (40.76394, -73.97946, 'Columbus Circle', '131 West 55th Street, New York, NY', 'New York City Center'),
    'nuyorican poets cafe': (40.72204, -73.98179, 'Manhattan Community Board 3', 'East 3rd Street, New York, NY', 'Nuyorican Poets Cafe'),
    'nuyorican poets café': (40.72204, -73.98179, 'Manhattan Community Board 3', 'East 3rd Street, New York, NY', 'Nuyorican Poets Cafe'),
    'the nuyorican poets cafe': (40.72204, -73.98179, 'Manhattan Community Board 3', 'East 3rd Street, New York, NY', 'Nuyorican Poets Cafe'),
    'cooper hewitt': (40.78428, -73.9577, 'Carnegie Hill', '2 East 91st Street, New York, NY', 'Cooper Hewitt'),
    'cooper hewitt arthur ross terrace & gardens': (40.78428, -73.9577, 'Carnegie Hill', '2 East 91st Street, New York, NY', 'Cooper Hewitt'),
    'cooper hewitt, smithsonian design museum': (40.78428, -73.9577, 'Carnegie Hill', '2 East 91st Street, New York, NY', 'Cooper Hewitt'),
    'cooper hewitt smithsonian design museum': (40.78428, -73.9577, 'Carnegie Hill', '2 East 91st Street, New York, NY', 'Cooper Hewitt'),
    'hungarian pastry shop': (40.80356, -73.96368, 'Manhattan Community Board 9', '1030 Amsterdam Avenue, New York, NY', 'Hungarian Pastry Shop'),
    'chelsea waterside park': (40.75118, -74.01043, 'Manhattan Community Board 4', 'New York, NY', 'Chelsea Waterside Park'),
    'manhattan university (draddy gymnasium)': (40.89074, -73.90027, 'Fieldston', 'Tibbett Avenue, Bronx, NY', 'Draddy Gymnasium (Manhattan University)'),
    'essex market': (40.71792, -73.98805, 'Lower East Side', '88 Essex Street, New York, NY', 'Essex Market'),
    'essex market events': (40.71792, -73.98805, 'Lower East Side', '88 Essex Street, New York, NY', 'Essex Market'),
    'hammerstein ballroom': (40.75294, -73.99412, 'Chelsea District', '311 West 34th Street, New York, NY', 'Hammerstein Ballroom'),
    'the hammerstein ballroom': (40.75294, -73.99412, 'Chelsea District', '311 West 34th Street, New York, NY', 'Hammerstein Ballroom'),
    'manhattan center': (40.75294, -73.99412, 'Chelsea District', '311 West 34th Street, New York, NY', 'Hammerstein Ballroom'),
    'bedford falls nyc': (40.76622, -73.96247, 'Lenox Hill', '206 East 67th Street, New York, NY', 'Bedford Falls'),
    'flatiron nomad partnership': (40.74184, -73.98917, 'Flatiron District', 'Flatiron Public Plaza, New York, NY', 'Flatiron Plaza'),
    'flatiron plaza': (40.74184, -73.98917, 'Flatiron District', 'Flatiron Public Plaza, New York, NY', 'Flatiron Plaza'),
    'college of mount saint vincent': (40.91286, -73.90697, 'The Bronx', '6301 Riverdale Avenue, Bronx, NY', 'College of Mount Saint Vincent'),
    'film noir cinema': (40.72731, -73.95161, 'Greenpoint', '122 Meserole Avenue, Brooklyn, NY', 'Film Noir Cinema'),
    'the tank theater': (40.75366, -73.99329, 'Hudson Yards', '312 West 36th Street, New York, NY', 'The Tank'),
    'the tank': (40.75366, -73.99329, 'Hudson Yards', '312 West 36th Street, New York, NY', 'The Tank'),
    'tank theater': (40.75366, -73.99329, 'Hudson Yards', '312 West 36th Street, New York, NY', 'The Tank'),
    'david h koch theater': (40.77179, -73.98377, 'Lincoln Square', '20 Jaffe Drive, New York, NY', 'David H. Koch Theater'),
    'david h. koch theater': (40.77179, -73.98377, 'Lincoln Square', '20 Jaffe Drive, New York, NY', 'David H. Koch Theater'),
    'wagner college': (40.61472, -74.09356, 'Grymes Hill', 'Howard Avenue, Staten Island, NY', 'Wagner College'),
    'wagner college (spiro sports center)': (40.61472, -74.09356, 'Grymes Hill', 'Howard Avenue, Staten Island, NY', 'Wagner College'),
    'wagner college pool - spiro sports center': (40.61472, -74.09356, 'Grymes Hill', 'Howard Avenue, Staten Island, NY', 'Wagner College'),
    'austrian cultural forum': (40.75957, -73.97526, 'Midtown East', '11 East 52nd Street, New York, NY', 'Austrian Cultural Forum'),
    'chelsea market': (40.74205, -74.0049, 'Chelsea District', '75 9th Avenue, New York, NY', 'Chelsea Market'),
    'chelsea market events': (40.74205, -74.0049, 'Chelsea District', '75 9th Avenue, New York, NY', 'Chelsea Market'),
    'liu brooklyn (brooklyn athletic center)': (40.6911, -73.9804, 'Downtown Brooklyn', '1 University Plaza, Brooklyn, NY', 'LIU Brooklyn'),
    'liu brooklyn': (40.6911, -73.9804, 'Downtown Brooklyn', '1 University Plaza, Brooklyn, NY', 'LIU Brooklyn'),
    'seaport district': (40.70552, -74.00157, 'Seaport', '95 South Street, New York, NY', 'Pier 17 (Seaport)'),
    'seaport district events': (40.70552, -74.00157, 'Seaport', '95 South Street, New York, NY', 'Pier 17 (Seaport)'),
    'drawing new york': (40.73775, -73.98668, 'Gramercy', '15 Gramercy Park South, New York, NY', 'National Arts Club (15 Gramercy Park S)'),
    'victory field': (40.70135, -73.85387, 'Queens', 'Forest Park Drive, Queens, NY', 'Victory Field (Forest Park)'),
    'berry park': (40.72247, -73.95525, 'Greenpoint', '4 Berry Street, Brooklyn, NY', 'Berry Park'),
    'bethesda fountain': (40.77422, -73.97105, 'Manhattan', 'Bethesda Terrace, New York, NY', 'Bethesda Fountain'),
    'the metropolitan opera': (40.77287, -73.98479, 'Lincoln Square', '30 Josie Robertson Plaza, New York, NY', 'The Metropolitan Opera'),
    'metropolitan opera': (40.77287, -73.98479, 'Lincoln Square', '30 Josie Robertson Plaza, New York, NY', 'The Metropolitan Opera'),
    'metropolitan opera house': (40.77287, -73.98479, 'Lincoln Square', '30 Josie Robertson Plaza, New York, NY', 'The Metropolitan Opera'),
    'the metropolitan opera house': (40.77287, -73.98479, 'Lincoln Square', '30 Josie Robertson Plaza, New York, NY', 'The Metropolitan Opera'),
    'met opera': (40.77287, -73.98479, 'Lincoln Square', '30 Josie Robertson Plaza, New York, NY', 'The Metropolitan Opera'),
    'jazz gallery': (40.74464, -73.9886, 'NoMad', '1160 Broadway, New York, NY', 'The Jazz Gallery'),
    'the jazz gallery': (40.74464, -73.9886, 'NoMad', '1160 Broadway, New York, NY', 'The Jazz Gallery'),
    'fordham university (rose hill gym)': (40.86217, -73.88385, 'Belmont', '455 East Fordham Road, Bronx, NY', 'Fordham Rose Hill Gym'),
    'gapstow bridge': (40.76693, -73.97383, 'Manhattan', 'Inscope Arch, New York, NY', 'Gapstow Bridge'),
    'nyu (john a. paulson center)': (40.7265, -73.99754, 'University Village', '181 Mercer Street, New York, NY', 'NYU Paulson Center'),
    'uss maine monument': (40.76825, -73.98098, 'Columbus Circle', 'Central Park South, New York, NY', 'USS Maine Monument'),
    'yeshiva university': (40.84898, -73.92984, 'Fort George', '2475 Amsterdam Avenue, New York, NY', 'Yeshiva University'),
    'anne loftus playground': (40.86506, -73.9287, 'Fort George', 'Overlook Path, New York, NY', 'Anne Loftus Playground'),
    'john murray park': (40.74719, -73.94884, 'Queens', 'Queens, NY', 'John Murray Park'),
    'rooftop cinema club midtown': (40.74767, -73.98785, 'Koreatown', '1250 Broadway, New York, NY', 'Rooftop Cinema Club Midtown'),
    'rooftop cinema club': (40.74767, -73.98785, 'Koreatown', '1250 Broadway, New York, NY', 'Rooftop Cinema Club Midtown'),
    'bric house': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'BRIC House'),
    'bric': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'BRIC House'),
    'bric house gallery': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'BRIC House'),
    'bric house media center': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'BRIC House'),
    'bric house ballroom': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'BRIC House'),
    'urbanglass': (40.688666, -73.979088, 'Brooklyn', '647 Fulton St, Brooklyn, NY', 'UrbanGlass'),
    "don't tell mama nyc": (40.76063, -73.989477, 'Manhattan', '343 W 46Th St, New York, NY', "Don't Tell Mama"),
    # === RESIDENT ADVISOR NYC VENUES ===
    # Manhattan Nightlife & Underground Venues
    "public arts": (40.7231, -73.992, "Lower East Side", "215 Chrystie St, New York, NY 10002, USA", "Public Arts"),
    "silence please": (40.7190, -73.9950, "Lower East Side", "132 Bowery Floor 2, New York, NY 10013", "Silence Please"),
    "performance space new york": (40.7282, -73.9845, "New York", "150 First Avenue, East Village, New York, USA", "Performance Space New York"),
    "outer heaven": (40.722, -73.9923, "Lower East Side", "191 Chrystie Street, New York, NY 10002", "Outer Heaven"),
    "feedbk": (40.7094, -73.9333, "New York", "153 Morgan Avenue", "feedbk"),
    "club rawhide": (40.7466, -73.9963, "New York", "250 W 26TH ST", "Club Rawhide"),
    "san antonios": (40.7228, -73.9898, "Lower East Side", "247 Eldridge St, New York, NY 10002, US", "San Antonios"),
    "madame x": (40.7274, -74.0, "Manhattan", "94 West Houston Street, New York, NY 10012, United States", "Madame X"),
    "the parkside lounge": (40.721, -73.9833, "Manhattan", "317 E Houston St, New York, NY 10002", "The Parkside Lounge"),
    "mercer labs": (40.71061, -74.01078, "SoHo", "21 Dey St, New York, NY 10007", "Mercer Labs"),
    "the apollo theater": (40.81, -73.95, "Manhattan", "253 W 125th St, New York, NY 10027, USA", "The Apollo Theater"),
    "mehanata bar": (40.7194, -73.9888, "New York", "113 Ludlow St, New York, NY 10002", "Mehanata Bar"),
    "red eye ny": (40.7578, -73.9925, "Manhattan", "355 W 41st Street, New York, NY 10036", "Red Eye NY"),
    "avenida nyc": (40.75117, -73.99203, "Midtown", "1 Pennsylvania Plaza, New York, NY 10119, USA", "Avenida NYC"),
    "virgo": (40.7173, -73.9904, "New York", "324 Grand St", "Virgo"),
    "the crown": (40.7159, -73.9968, "Lower East Side", "50 Bowery Street, Rooftop, New York, NY 10013, United States", "The Crown"),
    "nexo": (40.7506, -73.9851, "Midtown", "29 W 36th St., New York, NY 10018, USA", "Nexo"),
    "high bar nyc": (40.7569, -73.9933, "Manhattan", "346 W. 40th Street, NY, NY 10018", "High Bar NYC"),
    "walnut bar & grill": (40.8005, -73.9105, "New York", "883 E 134th St, Bronx, NY 10454, USA", "Walnut Bar & Grill"),
    "walnut bar  grill": (40.8005, -73.9105, "New York", "883 E 134th St, Bronx, NY 10454, USA", "Walnut Bar & Grill"),
    "bar 13": (40.7346, -73.992, "East Village", "35 East 13th Street, New York, NY 10003, United States", "Bar 13"),
    "rumi": (40.748, -73.9947, "Manhattan", "229 W 28th St, New York, NY 10001", "Rumi"),
    "lost in paradise rooftop": (40.7518, -73.948, "Long Island City", "11-01 43rd Avenue, Long Island City, NYC", "Lost in Paradise Rooftop"),
    "the rose": (40.7449, -73.9943, "Manhattan", "160 W 25th St, New York, NY 10001", "The Rose"),
    "church of our saviour": (40.75, -73.98, "New York", "58 Park Avenue", "Church of Our Saviour"),
    "the mercury lounge": (40.7221, -73.9868, "Manhattan", "217 East Houston Street, New York, NY 10002, United States", "The Mercury Lounge"),
    "eden": (40.7500, -73.9850, "Midtown", "20 West 36th Street, New York, NY US 10018", "Eden"),
    "melrose ballroom": (40.7556, -73.9285, "New York", "36-08 33rd st. Astoria, NY 11106", "Melrose Ballroom"),
    "eden nyc": (40.7501, -73.985, "New York", "20 w 36th St", "Eden NYC"),
    "la noxe trinity": (40.70872, -74.01164, "Manhattan", "111 Broadway, New York, NY 10006, USA", "La Noxe Trinity"),
    "music for a while": (40.75045, -74.00340, "Chelsea", "518 W 27th St, New York, NY 10001", "Music For A While"),
    "fushimi times square": (40.75843, -73.99001, "Manhattan", "311 West 43rd St, New York, NY 10036", "Fushimi Times Square"),
    "the delancey": (40.718, -73.9853, "Lower East Side", "168 Delancey Street, New York, NY 10002, United States", "The Delancey"),
    "nowhere bar": (40.7317, -73.9842, "Meatpacking District", "322 E. 14th St, New York, NY 10003, USA", "Nowhere bar"),
    "the bowery electric": (40.7257, -73.9917, "Lower East Side", "327 Bowery, New York, NY 10003", "The Bowery Electric"),
    "dixon place": (40.72068, -73.99314, "Lower East Side", "161A Chrystie St, New York, NY 10002", "Dixon Place"),
    "high bar new york": (40.7567, -73.9931, "Manhattan", "346 West 40th Street, NY, 10018, USA", "High Bar New York"),
    "jean’s": (40.72851, -73.99224, "Manhattan", "415 Lafayette St, New York, NY 10003", "Jean’s"),
    "jeans": (40.72851, -73.99224, "Manhattan", "415 Lafayette St, New York, NY 10003", "Jean’s"),
    # Brooklyn Nightlife & Underground Venues
    "head hifi": (40.6977, -73.971, "Bushwick", "146 Flushing Ave. Brooklyn,NY 11205", "Head Hifi"),
    "moondog hifi": (40.7076, -73.9291, "Brooklyn", "119 Ingraham Street, Brooklyn, NY 11237", "Moondog Hifi"),
    "nightmoves": (40.7131, -73.9573, "Brooklyn", "295 grand street, brooklyn ny 11211", "Nightmoves"),
    "loafers cocktail bar": (40.6751, -73.9992, "Brooklyn", "517 Court Street, Brooklyn NY 11231", "Loafers Cocktail Bar"),
    "mad radio nyc": (40.7112, -73.9664, "Williamsburg", "395 WYTHE AVE, BROOKLYN, NEW YORK", "MAD Radio NYC"),
    "friends & lovers": (40.6785, -73.9584, "Crown Heights", "641 Classon Avenue Brooklyn NY", "Friends & Lovers"),
    "friends  lovers": (40.6785, -73.9584, "Crown Heights", "641 Classon Avenue Brooklyn NY", "Friends & Lovers"),
    "qncc": (40.6729, -73.9012, "Brooklyn", "100 Hinsdale Street, Brooklyn, NY", "Qncc"),
    "signal": (40.7101, -73.9336, "Williamsburg", "175 Morgan Ave, Brooklyn, NY 11237", "Signal"),
    "the ornate studio": (40.6782, -73.9835, "Brooklyn", "650 Sackett Street, Brooklyn, NY 11217", "The Ornate Studio"),
    "erf studios": (40.7069, -73.9335, "Brooklyn", "1 ingraham st, Brooklyn NY, 11206", "ErF Studios"),
    "bar  milagro": (40.7116, -73.9674, "Brooklyn", "29 Dunham Place Brooklyn, NY 11249", "Bar  Milagro"),
    "green room nyc": (40.7108, -73.9338, "Williamsburg", "195 Morgan Ave, Brooklyn, NY 11237", "Green Room NYC"),
    "99 scott ave": (40.7105, -73.9237, "Williamsburg", "99 Scott Ave, Brooklyn, NY 11237", "99 Scott Ave"),
    "the onyx room at house of yes": (40.7066, -73.9234, "Bushwick", "8 Wyckoff Avenue, Brooklyn NY 11237", "The Onyx Room at House of Yes"),
    "314 scholes": (40.7095, -73.9353, "Brooklyn", "314 Scholes St Brooklyn, NY 11206", "314 Scholes"),
    "brooklyn pacha": (40.7106, -73.9262, "Brooklyn", "140 Stewart Ave, BROOKLYN, NY 11237, UNITED STATES", "Brooklyn Pacha"),
    "refuge": (40.7118, -73.9352, "Williamsburg", "366 Ten Eyck St, Brooklyn, NY 11206", "Refuge"),
    "telos.haus": (40.7116, -73.937, "Williamsburg", "303 Ten Eyck St, Brooklyn NY 11206", "telos.haus"),
    "teloshaus": (40.7116, -73.937, "Williamsburg", "303 Ten Eyck St, Brooklyn NY 11206", "telos.haus"),
    "the woodshop": (40.7107, -73.9364, "Brooklyn", "21a Meadow Street, Brooklyn, NY 11206", "The Woodshop"),
    "the house": (40.6995, -73.9376, "Brooklyn", "29 Locust St, Brooklyn, NY 11206 USA", "The House"),
    "the gutter": (40.7226, -73.9554, "Brooklyn", "200 N 14th St, Brooklyn, NY, 11211", "The Gutter"),
    "talon bar": (40.7011, -73.9143, "Bushwick", "220 Wyckoff Ave, Brooklyn, New York 11237", "Talon Bar"),
    "very friendly music": (40.6804, -73.9699, "Brooklyn", "610 Dean St, Brooklyn, NY 11238", "Very Friendly Music"),
    "apollo studio": (40.7266, -73.9377, "Greenpoint", "72 Apollo St Brooklyn, NY 11222", "Apollo Studio"),
    "the chocolate factory": (40.7099, -73.9224, "Williamsburg", "70 Scott Ave Brooklyn, NY 11237", "The Chocolate Factory"),
    "brooklyn roots collective": (40.7108, -73.9224, "Brooklyn", "255 Randolph St, Brooklyn, NY 11237, USA", "Brooklyn Roots Collective"),
    "the house on locust": (40.6995, -73.9376, "Brooklyn", "29 Locust Street, Brooklyn, NY 11206  USA", "The House On Locust"),
    # Addresses from the venues' own sites, 2026-12-21. Guides list these by name alone.
    "keybar": (40.70008, -73.92955, "Bushwick", "143 Troutman St, Brooklyn, NY 11206", "Keybar"),
    "metropolitan bar": (40.71363, -73.9495, "Williamsburg", "559 Lorimer St, Brooklyn, NY 11211", "Metropolitan Bar"),
    "listen brooklyn": (40.70939, -73.92517, "East Williamsburg", "198 Randolph St, Brooklyn, NY 11237", "Listen Brooklyn"),
    "public hotel artspace": (40.72311, -73.99209, "Lower East Side", "215 Chrystie St, New York, NY 10002", "ArtSpace at PUBLIC Hotel"),
    "harriet's lounge": (40.70228, -73.99552, "Brooklyn Heights", "60 Furman St, Brooklyn, NY 11201", "Harriet's Lounge"),
    "the africa center": (40.79631, -73.9491, "East Harlem", "1280 5th Ave, New York, NY 10029", "The Africa Center"),
    "alke café": (40.80037, -73.95506, "Harlem", "1838 Adam Clayton Powell Jr Blvd, New York, NY 10026", "Alke Café"),
    "alke cafe": (40.80037, -73.95506, "Harlem", "1838 Adam Clayton Powell Jr Blvd, New York, NY 10026", "Alke Café"),
    "pacha new york": (40.7106, -73.9262, "Brooklyn", "140 Stewart Ave, Brooklyn, NY 11237", "Pacha New York"),
    "jade": (40.6966, -73.935, "Brooklyn", "4 Stuyvesant Ave, Brooklyn, NY 11221, USA", "Jade"),
    "idle mind tavern": (40.7236, -73.9509, "Brooklyn", "623 Manhattan Ave, Brooklyn, NY 11222", "Idle Mind Tavern"),
    "happy munkey brooklyn": (40.6916, -73.9868, "Brooklyn", "453 Fulton St, Brooklyn, NY 11201", "Happy Munkey Brooklyn"),
    "baby cobra - bushwick": (40.7053, -73.9309, "Bushwick", "47 Thames St Brooklyn, NY 11237", "Baby Cobra - Bushwick"),
    "baby cobra  bushwick": (40.7053, -73.9309, "Bushwick", "47 Thames St Brooklyn, NY 11237", "Baby Cobra - Bushwick"),
    "delirium": (40.7085, -73.9366, "Greenpoint", "286 Meserole, Brooklyn, NY 11206, United States", "Delirium"),
    "bar laika": (40.687, -73.9621, "Brooklyn", "224 Greene Ave Brooklyn, New York", "Bar Laika"),
    "duggal greenhouse": (40.6971, -73.9804, "Brooklyn", "26 Navy St Brooklyn, NY 11201", "Duggal Greenhouse"),
    "unveiled": (40.7224, -73.9569, "Brooklyn", "94 n 13th st, brooklyn, NY 11249", "Unveiled"),
    "empire stage": (40.664, -73.9545, "Brooklyn", "229 Empire Blvd, Brooklyn, NY 11225, USA", "Empire Stage"),
    "sugar hill disco": (40.6915, -73.9516, "Brooklyn", "217 Nostrand Ave, Brooklyn, NY 11205, USA", "Sugar Hill Disco"),
    "cloud ultra studio": (40.7064, -73.9282, "Brooklyn", "117 Grattan St, Brooklyn, NY 11237, USA", "Cloud Ultra Studio"),
    "margarita island tiki bar": (40.5747, -73.9791, "Brooklyn", "1105 Bowery Street, Brooklyn, NY, 11224", "Margarita Island Tiki Bar"),
    "ciao ciao": (40.7209, -73.958, "Brooklyn", "97 N 10th St, Brooklyn, NY 11249", "Ciao Ciao"),
    "crossroads cafe": (40.7051, -73.929, "Brooklyn", "119 Knickerbocker Ave, Brooklyn, NY 11237, USA", "Crossroads Cafe"),
    "ernest records": (40.6858, -73.9385, "Brooklyn", "337 Marcus Garvey Blvd, Brooklyn, NY 11221", "Ernest Records"),
    "one77 brooklyn": (40.6696, -73.9955, "Brooklyn", "177 2nd Ave Brooklyn, NY  11215 , USA", "One77 Brooklyn"),
    "9 bob note": (40.7085, -73.9377, "Greenpoint", "270 Meserole St, Brooklyn, NY 11206", "9 Bob Note"),
    "first unitarian congregational society": (40.6954, -73.9927, "Brooklyn", "116 Pierrepont St., Brooklyn, NY 11201", "First Unitarian Congregational Society"),
    "happyfun hideaway": (40.6974, -73.9316, "Bushwick", "1211 Myrtle Ave, Brooklyn, NY 11221, USA", "Happyfun Hideaway"),
    # Queens Nightlife & Underground Venues
    "mansions": (40.714, -73.9214, "Queens", "46-63 Metropolitan Ave, Queens, NY, 11385, USA", "Mansions"),
    "amma cafe": (40.7020, -73.9009, "Ridgewood", "68-64 Forest Ave, Ridgewood, NY 11385, USA", "Amma Cafe"),
    "fringe records nyc": (40.7054, -73.907, "Ridgewood", "656 Woodward Ave, Ridgewood, NY 11385", "Fringe Records NYC"),
    "transpecos": (40.697, -73.9062, "Queens", "9-15 Wyckoff Ave, Queens, NY 11385", "Trans-Pecos"),
    "the deep end": (40.6944, -73.9025, "Ridgewood", "1080 Wyckoff Ave, Ridgewood, NY 11385, USA", "The Deep End"),
    "pixelated records": (40.7024, -73.9048, "Ridgewood", "792 Onderdonk Ave, Ridgewood, NY 11385, USA", "Pixelated Records"),
    "mr. nancy’s": (40.7014, -73.9052, "Ridgewood", "7-02 Seneca Ave, Ridgewood, NY 11385", "Mr. Nancy’s"),
    "mr nancys": (40.7014, -73.9052, "Ridgewood", "7-02 Seneca Ave, Ridgewood, NY 11385", "Mr. Nancy’s"),
    # NYC Christmas & Holiday Markets across all 5 boroughs
    "bryant park": (40.7536, -73.9832, "Midtown", "42nd St & 6th Ave, New York, NY 10018", "Bryant Park"),
    "winter village at bryant park": (40.7536, -73.9832, "Midtown", "42nd St & 6th Ave, New York, NY 10018", "Bryant Park"),
    "union square park": (40.7359, -73.9911, "Union Square", "E 14th St & Broadway, New York, NY 10003", "Union Square Park"),
    "union square holiday market": (40.7359, -73.9911, "Union Square", "E 14th St & Broadway, New York, NY 10003", "Union Square Park"),
    "columbus circle": (40.7681, -73.9819, "Columbus Circle", "59th St & Central Park West, New York, NY 10019", "Columbus Circle"),
    "columbus circle holiday market": (40.7681, -73.9819, "Columbus Circle", "59th St & Central Park West, New York, NY 10019", "Columbus Circle"),
    "grand central terminal (vanderbilt hall)": (40.7527, -73.9772, "Midtown East", "89 E 42nd St, New York, NY 10017", "Grand Central Terminal (Vanderbilt Hall)"),
    "grand central terminal": (40.7527, -73.9772, "Midtown East", "89 E 42nd St, New York, NY 10017", "Grand Central Terminal"),
    "vanderbilt hall": (40.7527, -73.9772, "Midtown East", "89 E 42nd St, New York, NY 10017", "Grand Central Terminal (Vanderbilt Hall)"),
    "herald square": (40.7501, -73.9878, "Herald Square", "Broadway between 32nd & 36th St, New York, NY 10001", "Herald Square"),
    "the oculus at world trade center": (40.7115, -74.0114, "Financial District", "185 Greenwich St, New York, NY 10007", "The Oculus at World Trade Center"),
    "the oculus": (40.7115, -74.0114, "Financial District", "185 Greenwich St, New York, NY 10007", "The Oculus at World Trade Center"),
    "empire stores": (40.7034, -73.9915, "DUMBO", "55 Water St, Brooklyn, NY 11201", "Empire Stores"),
    "st. paul's church cobble hill": (40.68756, -73.99385, "Cobble Hill", "190 Court St, Brooklyn, NY 11201", "St. Paul's Church Cobble Hill"),
    "st pauls church cobble hill": (40.68756, -73.99385, "Cobble Hill", "190 Court St, Brooklyn, NY 11201", "St. Paul's Church Cobble Hill"),
    "the invisible dog art center": (40.68726, -73.99114, "Boerum Hill", "51 Bergen St, Brooklyn, NY 11201", "The Invisible Dog Art Center"),
    "invisible dog art center": (40.68726, -73.99114, "Boerum Hill", "51 Bergen St, Brooklyn, NY 11201", "The Invisible Dog Art Center"),
    "brooklyn navy yard (duggal greenhouse)": (40.7005, -73.9748, "Brooklyn Navy Yard", "63 Flushing Ave, Brooklyn, NY 11205", "Brooklyn Navy Yard (Duggal Greenhouse)"),
    "duggal greenhouse": (40.7005, -73.9748, "Brooklyn Navy Yard", "63 Flushing Ave, Brooklyn, NY 11205", "Brooklyn Navy Yard (Duggal Greenhouse)"),
    "brooklyn flea": (40.70271, -73.98805, "DUMBO", "80 Pearl St, Brooklyn, NY 11201", "Brooklyn Flea"),
    "chelsea flea": (40.7438, -73.9905, "Chelsea", "29 W 25th St, New York, NY 10001", "Chelsea Flea"),
    "grand bazaar nyc": (40.7808, -73.9776, "Upper West Side", "100 W 77th St, New York, NY 10024", "Grand Bazaar NYC"),
    "metropolitan pavilion": (40.7405, -73.9958, "Chelsea", "125 W 18th St, New York, NY 10011", "Metropolitan Pavilion"),
    "cathedral of st. john the divine": (40.8038, -73.9619, "Morningside Heights", "1047 Amsterdam Ave, New York, NY 10025", "Cathedral of St. John the Divine"),
    "cathedral of st john the divine": (40.8038, -73.9619, "Morningside Heights", "1047 Amsterdam Ave, New York, NY 10025", "Cathedral of St. John the Divine"),
    "church of sweden new york": (40.7571, -73.9768, "Midtown", "5 E 48th St, New York, NY 10017", "Church of Sweden New York"),
    "norwegian seamen's church": (40.75595, -73.96657, "Midtown East", "317 E 52nd St, New York, NY 10022", "Norwegian Seamen's Church"),
    "norwegian seamens church": (40.75595, -73.96657, "Midtown East", "317 E 52nd St, New York, NY 10022", "Norwegian Seamen's Church"),
    "la marqueta": (40.7982, -73.9438, "East Harlem", "1590 Park Ave, New York, NY 10029", "La Marqueta"),
    "bk backyard bar": (40.7244, -73.9562, "Williamsburg", "151 Banker St, Brooklyn, NY 11222", "Bk Backyard Bar"),
    "city point": (40.6911, -73.9825, "Downtown Brooklyn", "445 Albee Square W, Brooklyn, NY 11201", "City Point"),
    "arts gowanus": (40.67711, -73.98518, "Gowanus", "540 President St, Brooklyn, NY 11215", "Arts Gowanus"),
    "hook studio": (40.6781, -74.0149, "Red Hook", "161 Dikeman St, Brooklyn, NY 11231", "Hook Studio"),
    "made bush terminal": (40.6512, -74.0185, "Sunset Park", "43 51st St, Brooklyn, NY 11232", "MADE Bush Terminal"),
    "artists & fleas williamsburg": (40.71980, -73.96133, "Williamsburg", "70 N 7th St, Brooklyn, NY 11249", "Artists & Fleas Williamsburg"),
    "artists and fleas williamsburg": (40.71980, -73.96133, "Williamsburg", "70 N 7th St, Brooklyn, NY 11249", "Artists & Fleas Williamsburg"),
    "bohemian hall & beer garden": (40.77274, -73.91572, "Astoria", "29-19 24th Ave, Astoria, NY 11102", "Bohemian Hall & Beer Garden"),
    "bohemian hall and beer garden": (40.77274, -73.91572, "Astoria", "29-19 24th Ave, Astoria, NY 11102", "Bohemian Hall & Beer Garden"),
    "katch astoria": (40.76726, -73.92025, "Astoria", "31-19 Newtown Ave, Astoria, NY 11102", "Katch Astoria"),
    "culture lab lic": (40.74756, -73.95409, "Long Island City", "5-25 46th Ave, Long Island City, NY 11101", "Culture Lab LIC"),
    "snug harbor cultural center": (40.6438, -74.1018, "Staten Island", "1000 Richmond Terrace, Staten Island, NY 10301", "Snug Harbor Cultural Center"),
    "bartow-pell mansion museum": (40.8718, -73.8056, "Pelham Bay Park", "895 Shore Rd, Bronx, NY 10464", "Bartow-Pell Mansion Museum"),
    "bartow pell mansion museum": (40.8718, -73.8056, "Pelham Bay Park", "895 Shore Rd, Bronx, NY 10464", "Bartow-Pell Mansion Museum"),
    "wave hill": (40.89889, -73.91244, "Riverdale", "4900 Independence Ave, Bronx, NY 10471", "Wave Hill"),
    "the merry meeple": (40.68759, -73.97703, "Fort Greene", "709 Fulton St, Brooklyn, NY 11217", "The Merry Meeple"),
    "next move cafe": (40.60395, -73.99659, "Bensonhurst", "2059 86th St, Brooklyn, NY 11214", "Next Move Cafe"),
    "marshall chess club": (40.73413, -73.99664, "Greenwich Village", "23 W 10th St, New York, NY 10011", "Marshall Chess Club"),
    "the corner bookstore": (40.78512, -73.95543, "Upper East Side", "1313 Madison Ave, New York, NY 10128", "The Corner Bookstore"),
    "p.i.t. records and books": (40.70735, -73.95184, "Williamsburg", "411 S 5th St, Brooklyn, NY 11211", "P.I.T. Records and Books"),
    "pit records and books": (40.70735, -73.95184, "Williamsburg", "411 S 5th St, Brooklyn, NY 11211", "P.I.T. Records and Books"),
    "sunny's bar": (40.67563, -74.01680, "Red Hook", "253 Conover St, Brooklyn, NY 11231", "Sunny's Bar"),
    "sunnys bar": (40.67563, -74.01680, "Red Hook", "253 Conover St, Brooklyn, NY 11231", "Sunny's Bar"),
    "parklife": (40.67862, -73.98342, "Gowanus", "636 Degraw St, Brooklyn, NY 11217", "Parklife"),
    "kissa kissa": (40.67567, -73.95594, "Crown Heights", "667 Franklin Ave, Brooklyn, NY 11238", "Kissa Kissa"),
    "camp friendship": (40.66908, -73.98377, "Park Slope", "339 8th St, Brooklyn, NY 11215", "Camp Friendship"),
    "tryon public house": (40.86505, -73.92768, "Inwood", "4740 Broadway, New York, NY 10040", "Tryon Public House"),
    "bat haus": (40.71137, -73.95238, "Williamsburg", "459 Grand St, Brooklyn, NY 11211", "Bat Haus"),
    "buunni coffee - haven plaza": (40.84276, -73.94261, "Washington Heights", "711 W 168th St, New York, NY 10032", "Buunni Coffee - Haven Plaza"),
    "buunni coffee haven plaza": (40.84276, -73.94261, "Washington Heights", "711 W 168th St, New York, NY 10032", "Buunni Coffee - Haven Plaza"),
    "lithos mediterranean cuisine": (40.70576, -74.00508, "Financial District", "151 Maiden Ln, New York, NY 10038", "Lithos Mediterranean Cuisine"),
    "noble maritime collection": (40.64405, -74.10176, "Staten Island", "1000 Richmond Terrace, Staten Island, NY 10301", "Noble Maritime Collection"),
    "kitty kiernans": (40.61527, -74.03414, "Bay Ridge", "9715 3rd Ave, Brooklyn, NY 11209", "Kitty Kiernans"),
    "kitty kiernan's": (40.61527, -74.03414, "Bay Ridge", "9715 3rd Ave, Brooklyn, NY 11209", "Kitty Kiernans"),
    "delia's lounge & restaurant": (40.61883, -74.03329, "Bay Ridge", "9224 3rd Ave, Brooklyn, NY 11209", "Delia's Lounge & Restaurant"),
    "delias lounge": (40.61883, -74.03329, "Bay Ridge", "9224 3rd Ave, Brooklyn, NY 11209", "Delia's Lounge & Restaurant"),
    "the red doors": (40.57582, -73.97995, "Coney Island", "1205 Surf Ave, Brooklyn, NY 11224", "The Red Doors"),
    "bronx documentary center": (40.81802, -73.91867, "South Bronx", "614 Courtlandt Ave, Bronx, NY 10451", "Bronx Documentary Center"),
    "bronx documentary center annex": (40.81757, -73.91794, "South Bronx", "364 E 151st St, Bronx, NY 10455", "Bronx Documentary Center"),
    "deja brew cafe": (40.69501, -73.84492, "Richmond Hill", "102-10 Jamaica Ave, Richmond Hill, NY 11418", "Deja Brew Cafe"),
    "elm roastery": (40.74035, -73.87934, "Elmhurst", "83-30 Broadway, Elmhurst, NY 11373", "Elm Roastery"),
    "mimi circle": (40.74953, -73.94550, "Long Island City", "43-32 22nd St, Long Island City, NY 11101", "Mimi Circle"),
    "art retail therapy": (40.74978, -73.88195, "Jackson Heights", "84-26 37th Ave, Jackson Heights, NY 11372", "Art Retail Therapy"),
    "ballet factory": (40.74910, -73.86809, "Corona", "97-12 Roosevelt Ave, Corona, NY 11368", "Ballet Factory"),
    # 7-neighborhood expansion & missing pins (Dec 2026)
    # Upper East Side
    "92ny": (40.78294, -73.95252, "Upper East Side", "1395 Lexington Ave, New York, NY 10128", "92NY"),
    "92nd street y": (40.78294, -73.95252, "Upper East Side", "1395 Lexington Ave, New York, NY 10128", "92NY"),
    "the frick collection": (40.77121, -73.96673, "Upper East Side", "1 E 70th St, New York, NY 10021", "The Frick Collection"),
    "frick collection": (40.77121, -73.96673, "Upper East Side", "1 E 70th St, New York, NY 10021", "The Frick Collection"),
    "the jewish museum": (40.78541, -73.95719, "Upper East Side", "1109 5th Ave, New York, NY 10128", "The Jewish Museum"),
    "jewish museum": (40.78541, -73.95719, "Upper East Side", "1109 5th Ave, New York, NY 10128", "The Jewish Museum"),
    "el museo del barrio": (40.79312, -73.9514, "East Harlem", "1230 5th Ave, New York, NY 10029", "El Museo del Barrio"),
    "albertine books": (40.77657, -73.96365, "Upper East Side", "972 5th Ave, New York, NY 10075", "Albertine Books"),
    "albertine": (40.77657, -73.96365, "Upper East Side", "972 5th Ave, New York, NY 10075", "Albertine Books"),
    "59e59 theaters": (40.76341, -73.97038, "Upper East Side", "59 E 59th St, New York, NY 10022", "59E59 Theaters"),
    "59e59": (40.76341, -73.97038, "Upper East Side", "59 E 59th St, New York, NY 10022", "59E59 Theaters"),
    "rodney's comedy club": (40.76101, -73.96059, "Upper East Side", "1118 1st Ave, New York, NY 10065", "Rodney's Comedy Club"),
    "rodneys comedy club": (40.76101, -73.96059, "Upper East Side", "1118 1st Ave, New York, NY 10065", "Rodney's Comedy Club"),
    "bedford ave comedy club": (40.71148, -73.9629, "Williamsburg", "353 Bedford Ave, Brooklyn, NY 11211", "Moxy Williamsburg"),
    "upper east side comedy club": (40.76619, -73.9625, "Upper East Side", "206 E 67th St, New York, NY 10065", "Bedford Falls"),
    "bedford falls": (40.76619, -73.9625, "Upper East Side", "206 E 67th St, New York, NY 10065", "Bedford Falls"),
    "asia society": (40.76985, -73.96429, "Upper East Side", "725 Park Ave, New York, NY 10021", "Asia Society"),
    "park avenue armory": (40.76724, -73.9655, "Upper East Side", "643 Park Ave, New York, NY 10065", "Park Avenue Armory"),
    "kaye playhouse": (40.7686, -73.9647, "Upper East Side", "695 Park Ave, New York, NY 10065", "Kaye Playhouse at Hunter College"),
    "church of st. ignatius loyola": (40.77862, -73.95876, "Upper East Side", "980 Park Ave, New York, NY 10028", "Church of St. Ignatius Loyola"),
    "st. ignatius loyola": (40.77862, -73.95876, "Upper East Side", "980 Park Ave, New York, NY 10028", "Church of St. Ignatius Loyola"),
    "church of the heavenly rest": (40.7837, -73.95821, "Upper East Side", "1085 5th Ave, New York, NY 10128", "Church of the Heavenly Rest"),
    "bohemian national hall": (40.76913, -73.95643, "Upper East Side", "321 E 73rd St, New York, NY 10021", "Bohemian National Hall"),
    "the stumble inn": (40.77116, -73.95624, "Upper East Side", "1454 2nd Ave, New York, NY 10021", "The Stumble Inn"),
    "brandy's piano bar": (40.77712, -73.95346, "Upper East Side", "235 E 84th St, New York, NY 10028", "Brandy's Piano Bar"),
    "biddy's pub": (40.78106, -73.94908, "Upper East Side", "301 E 91st St, New York, NY 10128", "Biddy's Pub"),
    "biddys pub": (40.78106, -73.94908, "Upper East Side", "301 E 91st St, New York, NY 10128", "Biddy's Pub"),
    "plug uglies ues": (40.77073, -73.95432, "Upper East Side", "1467 1st Ave, New York, NY 10075", "Plug Uglies UES"),
    "dylan murphy's": (40.77625, -73.95553, "Upper East Side", "1453 3rd Ave, New York, NY 10028", "Dylan Murphy's"),
    # Fort Greene / Clinton Hill / Downtown Brooklyn
    "theatre for a new audience": (40.68745, -73.9788, "Fort Greene", "262 Ashland Pl, Brooklyn, NY 11217", "Polonsky Shakespeare Center (TFANA)"),
    "polonsky shakespeare center": (40.68745, -73.9788, "Fort Greene", "262 Ashland Pl, Brooklyn, NY 11217", "Polonsky Shakespeare Center (TFANA)"),
    "the center for fiction": (40.68705, -73.97859, "Fort Greene", "15 Lafayette Ave, Brooklyn, NY 11217", "The Center for Fiction"),
    "center for fiction": (40.68705, -73.97859, "Fort Greene", "15 Lafayette Ave, Brooklyn, NY 11217", "The Center for Fiction"),
    "651 arts": (40.68617, -73.97846, "Fort Greene", "10 Lafayette Ave, Brooklyn, NY 11217", "651 ARTS"),
    "mark morris dance center": (40.68703, -73.97889, "Fort Greene", "3 Lafayette Ave, Brooklyn, NY 11217", "Mark Morris Dance Center"),
    "irondale": (40.687, -73.97328, "Fort Greene", "85 S Oxford St, Brooklyn, NY 11217", "Irondale"),
    "issue project room": (40.6908, -73.99, "Downtown Brooklyn", "22 Boerum Pl, Brooklyn, NY 11201", "ISSUE Project Room"),
    "e-flux screening room": (40.69465, -73.96162, "Clinton Hill", "172 Classon Ave, Brooklyn, NY 11205", "e-flux Screening Room"),
    "e-flux": (40.69465, -73.96162, "Clinton Hill", "172 Classon Ave, Brooklyn, NY 11205", "e-flux Screening Room"),
    "putnam's pub": (40.69329, -73.96905, "Clinton Hill", "419 Myrtle Ave, Brooklyn, NY 11205", "Putnam's Pub & Cooker"),
    "putnam's pub & cooker": (40.69329, -73.96905, "Clinton Hill", "419 Myrtle Ave, Brooklyn, NY 11205", "Putnam's Pub & Cooker"),
    "downtown brooklyn partnership": (40.69148, -73.98451, "Downtown Brooklyn", "Albee Square, Brooklyn, NY 11201", "Downtown Brooklyn Partnership"),
    "pratt institute": (40.69178, -73.96416, "Clinton Hill", "200 Willoughby Ave, Brooklyn, NY 11205", "Pratt Institute"),
    "jazz966": (40.68225, -73.96222, "Clinton Hill", "966 Fulton St, Brooklyn, NY 11238", "JAZZ966"),
    "black forest brooklyn - fort greene": (40.68678, -73.9751, "Fort Greene", "733 Fulton St, Brooklyn, NY 11217", "Black Forest Brooklyn (Fort Greene)"),
    "fancyfree brooklyn pub": (40.68737, -73.97547, "Fort Greene", "71 Lafayette Ave, Brooklyn, NY 11217", "FancyFree Brooklyn Pub"),
    "center for brooklyn history": (40.6948, -73.99241, "Brooklyn Heights", "128 Pierrepont St, Brooklyn, NY 11201", "Center for Brooklyn History"),
    "mcnally jackson downtown brooklyn": (40.69107, -73.98287, "Downtown Brooklyn", "445 Albee Square W, Brooklyn, NY 11201", "McNally Jackson (Downtown Brooklyn)"),
    # Carroll Gardens / Cobble Hill / Gowanus / Red Hook
    "powerhouse arts": (40.67646, -73.98854, "Gowanus", "322 3rd Ave, Brooklyn, NY 11215", "Powerhouse Arts"),
    "other half brewing": (40.67389, -73.99908, "Carroll Gardens", "195 Centre St, Brooklyn, NY 11231", "Other Half Brewing"),
    "other half brewing centre street": (40.67389, -73.99908, "Carroll Gardens", "195 Centre St, Brooklyn, NY 11231", "Other Half Brewing"),
    "lucky 13 saloon": (40.67821, -73.9836, "Gowanus", "644 Sackett St, Brooklyn, NY 11217", "Lucky 13 Saloon"),
    "finback brooklyn": (40.67752, -73.98475, "Gowanus", "545 President St, Brooklyn, NY 11215", "Finback Brooklyn"),
    "gowanus gardens": (40.67652, -73.98402, "Gowanus", "256 4th Ave, Brooklyn, NY 11215", "Gowanus Gardens"),
    "textile arts center": (40.67711, -73.98518, "Gowanus", "505 Carroll St, Brooklyn, NY 11215", "Textile Arts Center"),
    "brooklyn bouldering project": (40.67977, -73.98392, "Gowanus", "575 Degraw St, Brooklyn, NY 11217", "Brooklyn Bouldering Project"),
    "bouldering project - gowanus": (40.67977, -73.98392, "Gowanus", "575 Degraw St, Brooklyn, NY 11217", "Brooklyn Bouldering Project"),
    "abilene bar": (40.67895, -73.99773, "Carroll Gardens", "442 Court St, Brooklyn, NY 11231", "Abilene Bar"),
    "black forest brooklyn - smith street": (40.68561, -73.99094, "Cobble Hill", "181 Smith St, Brooklyn, NY 11201", "Black Forest Brooklyn (Smith St)"),
    "the good fork pub": (40.67596, -74.01426, "Red Hook", "391 Van Brunt St, Brooklyn, NY 11231", "The Good Fork Pub"),
    "smith street stage": (40.68085, -73.99535, "Carroll Gardens", "Carroll Park, Brooklyn, NY 11231", "Smith Street Stage"),
    # Sunnyside / Woodside
    "thalia spanish theatre": (40.74032, -73.92373, "Sunnyside", "41-17 Greenpoint Ave, Sunnyside, NY 11104", "Thalia Spanish Theatre"),
    "sunnyside shines": (40.74378, -73.92412, "Sunnyside", "40th St-Lowery Plaza, Sunnyside, NY 11104", "Sunnyside Shines"),
    "sunnyside gardens park": (40.74959, -73.91483, "Sunnyside", "48-21 39th Ave, Sunnyside, NY 11104", "Sunnyside Gardens Park"),
    "alewife brewing": (40.74695, -73.92524, "Sunnyside", "41-11 39th St, Sunnyside, NY 11104", "Alewife Brewing"),
    "claret wine bar": (40.74632, -73.91791, "Sunnyside", "46-02 Skillman Ave, Sunnyside, NY 11104", "Claret Wine Bar"),
    "the courtyard ale house": (40.74333, -73.9237, "Sunnyside", "40-18 Queens Blvd, Sunnyside, NY 11104", "The Courtyard Ale House"),
    "the lowery bar & kitchen": (40.74499, -73.92069, "Sunnyside", "43-02 43rd Ave, Sunnyside, NY 11104", "The Lowery Bar & Kitchen"),
    "ida's nearabout": (40.74377, -73.92083, "Sunnyside", "43-13 Queens Blvd, Sunnyside, NY 11104", "Ida's Nearabout"),
    "the wild goose": (40.74474, -73.90993, "Woodside", "54-20 Roosevelt Ave, Woodside, NY 11377", "The Wild Goose"),
    "sean og's irish pub": (40.74481, -73.90424, "Woodside", "60-02 Woodside Ave, Woodside, NY 11377", "Sean Og's Irish Pub"),
    "solid state": (40.74443, -73.91088, "Woodside", "53-22 Roosevelt Ave, Woodside, NY 11377", "Solid State"),
    # Washington Heights & Inwood
    "word up community bookshop": (40.83764, -73.93824, "Washington Heights", "2113 Amsterdam Ave, New York, NY 10032", "Word Up Community Bookshop"),
    "nomaa": (40.84646, -73.93787, "Washington Heights", "4140 Broadway, New York, NY 10033", "NoMAA"),
    "nomaa uptown arts calendar": (40.84646, -73.93787, "Washington Heights", "4140 Broadway, New York, NY 10033", "NoMAA"),
    "inwood art works": (40.86875, -73.92406, "Inwood", "112 Seaman Ave, New York, NY 10034", "Inwood Art Works"),
    "morris-jumel mansion": (40.83447, -73.93858, "Washington Heights", "65 Jumel Terrace, New York, NY 10032", "Morris-Jumel Mansion"),
    "ym & ywha of washington heights and inwood": (40.86022, -73.92953, "Washington Heights", "54 Nagle Ave, New York, NY 10040", "YM & YWHA of Washington Heights and Inwood"),
    "hispanic society museum & library": (40.83315, -73.94612, "Washington Heights", "3741 Broadway, New York, NY 10032", "Hispanic Society Museum & Library"),
    "hispanic society": (40.83315, -73.94612, "Washington Heights", "3741 Broadway, New York, NY 10032", "Hispanic Society Museum & Library"),
    "dyckman farmhouse museum": (40.86739, -73.92289, "Inwood", "4881 Broadway, New York, NY 10034", "Dyckman Farmhouse Museum"),
    "dyckman farmhouse": (40.86739, -73.92289, "Inwood", "4881 Broadway, New York, NY 10034", "Dyckman Farmhouse Museum"),
    "the met cloisters": (40.86482, -73.9318, "Washington Heights", "99 Margaret Corbin Dr, New York, NY 10040", "The Met Cloisters"),
    "people's theatre project": (40.86505, -73.92768, "Inwood", "4740 Broadway, New York, NY 10040", "People's Theatre Project"),
    "inwood local": (40.86816, -73.92055, "Inwood", "4957 Broadway, New York, NY 10034", "Inwood Local Wine Bar & Beer Garden"),
    "tubby hook tavern": (40.86752, -73.92074, "Inwood", "4946 Broadway, New York, NY 10034", "Tubby Hook Tavern"),
    "le chéile": (40.85156, -73.9398, "Washington Heights", "839 W 181st St, New York, NY 10033", "Le Chéile"),
    "le cheile": (40.85156, -73.9398, "Washington Heights", "839 W 181st St, New York, NY 10033", "Le Chéile"),
    # The Bronx
    "pregones/prtt": (40.81958, -73.92836, "Mott Haven", "575 Walton Ave, Bronx, NY 10451", "Pregones/PRTT"),
    "pregones": (40.81958, -73.92836, "Mott Haven", "575 Walton Ave, Bronx, NY 10451", "Pregones/PRTT"),
    "baad! bronx academy of arts and dance": (40.83825, -73.84457, "Westchester Square", "2474 Westchester Ave, Bronx, NY 10461", "BAAD! Bronx Academy of Arts and Dance"),
    "bronx music hall": (40.82456, -73.91169, "Melrose", "438 E 163rd St, Bronx, NY 10451", "Bronx Music Hall"),
    "hostos center for the arts & culture": (40.81741, -73.92721, "Mott Haven", "450 Grand Concourse, Bronx, NY 10451", "Hostos Center for the Arts & Culture"),
    "the bronx brewery": (40.80192, -73.9106, "Port Morris", "856 E 136th St, Bronx, NY 10454", "The Bronx Brewery"),
    "bronx brewery": (40.80192, -73.9106, "Port Morris", "856 E 136th St, Bronx, NY 10454", "The Bronx Brewery"),
    "the lit. bar": (40.80726, -73.92755, "Mott Haven", "131 Alexander Ave, Bronx, NY 10454", "The Lit. Bar"),
    "gun hill brewing": (40.87213, -73.85593, "Williamsbridge", "3227 Laconia Ave, Bronx, NY 10469", "Gun Hill Brewing Co."),
    "gun hill brewing co.": (40.87213, -73.85593, "Williamsbridge", "3227 Laconia Ave, Bronx, NY 10469", "Gun Hill Brewing Co."),
    "casita maria": (40.8204, -73.89296, "Hunts Point", "928 Simpson St, Bronx, NY 10459", "Casita Maria Center for Arts & Education"),
    "the bronx beer hall": (40.85416, -73.8881, "Belmont", "2344 Arthur Ave, Bronx, NY 10458", "The Bronx Beer Hall"),
    "bx eatery": (40.80751, -73.93068, "Mott Haven", "2 Bruckner Blvd, Bronx, NY 10454", "BX Eatery"),
    "woodlawn conservancy": (40.88918, -73.87344, "Woodlawn", "Webster Ave & E 233rd St, Bronx, NY 10470", "Woodlawn Conservancy"),
    # Forest Hills & Kew Gardens
    "cinemart cinemas (forest hills)": (40.71008, -73.84677, "Forest Hills", "106-03 Metropolitan Ave, Forest Hills, NY 11375", "Cinemart Cinemas"),
    "cinemart cinemas": (40.71008, -73.84677, "Forest Hills", "106-03 Metropolitan Ave, Forest Hills, NY 11375", "Cinemart Cinemas"),
    "forest hills stadium": (40.71961, -73.8473, "Forest Hills", "1 Tennis Pl, Forest Hills, NY 11375", "Forest Hills Stadium"),
    "forest hills station house": (40.72018, -73.84547, "Forest Hills", "106-11 71st Ave, Forest Hills, NY 11375", "Forest Hills Station House"),
    "rove": (40.71922, -73.84176, "Forest Hills", "72-27 Austin St, Forest Hills, NY 11375", "Rove"),
    "rove forest hills": (40.71922, -73.84176, "Forest Hills", "72-27 Austin St, Forest Hills, NY 11375", "Rove"),
    "painting with a twist - forest hills": (40.71097, -73.85518, "Forest Hills", "97-14 Metropolitan Ave, Forest Hills, NY 11375", "Painting with a Twist (Forest Hills)"),
    "painting with a twist (forest hills)": (40.71097, -73.85518, "Forest Hills", "97-14 Metropolitan Ave, Forest Hills, NY 11375", "Painting with a Twist (Forest Hills)"),
    "commonpoint queens": (40.72872, -73.84709, "Forest Hills", "67-09 108th St, Forest Hills, NY 11375", "Commonpoint Queens (Forest Hills)"),
    "forest hills jewish center": (40.72167, -73.84752, "Forest Hills", "106-06 Queens Blvd, Forest Hills, NY 11375", "Forest Hills Jewish Center"),
    "forest park trust": (40.70108, -73.85620, "Forest Park", "Forest Park, Queens, NY 11375", "Forest Park Trust"),
    "friends of maple grove": (40.70722, -73.82415, "Kew Gardens", "127-15 Kew Gardens Rd, Kew Gardens, NY 11415", "Maple Grove Cemetery (Brownson Center)"),
    "brownson center at maple grove": (40.70722, -73.82415, "Kew Gardens", "127-15 Kew Gardens Rd, Kew Gardens, NY 11415", "Maple Grove Cemetery (Brownson Center)"),
    "austin's ale house": (40.70941, -73.83006, "Kew Gardens", "82-70 Austin St, Kew Gardens, NY 11415", "Austin's Ale House"),
    "cobblestones pub": (40.71498, -73.83274, "Forest Hills", "117-18 Queens Blvd, Forest Hills, NY 11375", "Cobblestones Pub"),
    "dirty pierre's": (40.71933, -73.84556, "Forest Hills", "13 Station Sq, Forest Hills, NY 11375", "Dirty Pierre's"),
    "banter irish bar & kitchen": (40.72047, -73.84358, "Forest Hills", "108-22 Queens Blvd, Forest Hills, NY 11375", "Banter Irish Bar & Kitchen"),
    # Jersey City, NJ
    "white eagle hall": (40.72410, -74.05105, "Jersey City", "337 Newark Ave, Jersey City, NJ 07302", "White Eagle Hall"),
    "art house productions": (40.72035, -74.04178, "Jersey City", "345 Marin Blvd, Jersey City, NJ 07302", "Art House Productions"),
    "liberty science center": (40.70826, -74.05445, "Jersey City", "222 Jersey City Blvd, Jersey City, NJ 07305", "Liberty Science Center"),
    "mana contemporary": (40.73612, -74.06954, "Jersey City", "888 Newark Ave, Jersey City, NJ 07306", "Mana Contemporary"),
    "landmark loew's jersey theatre": (40.73270, -74.06441, "Jersey City", "54 Journal Square Plaza, Jersey City, NJ 07306", "Landmark Loew's Jersey Theatre"),
    "loew's jersey theatre": (40.73270, -74.06441, "Jersey City", "54 Journal Square Plaza, Jersey City, NJ 07306", "Landmark Loew's Jersey Theatre"),
    "pet shop": (40.72197, -74.04623, "Jersey City", "193 Newark Ave, Jersey City, NJ 07302", "Pet Shop Bar"),
    "pet shop bar": (40.72197, -74.04623, "Jersey City", "193 Newark Ave, Jersey City, NJ 07302", "Pet Shop Bar"),
    "jersey city theater center": (40.72125, -74.04493, "Jersey City", "165 Newark Ave, Jersey City, NJ 07302", "Jersey City Theater Center"),
    "departed soles brewing company": (40.72116, -74.03981, "Jersey City", "150 Bay St, Jersey City, NJ 07302", "Departed Soles Brewing Company"),
    "zeppelin hall": (40.71451, -74.04721, "Jersey City", "88 Liberty View Dr, Jersey City, NJ 07302", "Zeppelin Hall"),
    "grassroots community space": (40.71950, -74.04698, "Jersey City", "54 Coles St, Jersey City, NJ 07302", "Grassroots Community Space"),
    "boots & bones": (40.72047, -74.04474, "Jersey City", "116 Newark Ave, Jersey City, NJ 07302", "Boots & Bones"),
    "liberty state park": (40.70360, -74.05180, "Jersey City", "200 Morris Pesin Dr, Jersey City, NJ 07305", "Liberty State Park"),
    "smush gallery": (40.72722, -74.06361, "Jersey City", "340 Summit Ave, Jersey City, NJ 07306", "SMUSH Gallery"),
    "the hutton": (40.74532, -74.04889, "Jersey City", "225 Hutton St, Jersey City, NJ 07307", "The Hutton"),
    "902 brewing co": (40.71360, -74.06040, "Jersey City", "101 Pacific Ave, Jersey City, NJ 07304", "902 Brewing Co."),
    "902 brewing co.": (40.71360, -74.06040, "Jersey City", "101 Pacific Ave, Jersey City, NJ 07304", "902 Brewing Co."),
    "hyatt regency jersey city": (40.71602, -74.03227, "Jersey City", "2 Exchange Pl, Jersey City, NJ 07302", "Hyatt Regency Jersey City"),
    "the ashford": (40.72031, -74.04579, "Jersey City", "145 Newark Ave, Jersey City, NJ 07302", "The Ashford"),
    "six26": (40.71915, -74.04427, "Jersey City", "128 Christopher Columbus Dr, Jersey City, NJ 07302", "Six26"),
    "ikos": (40.71550, -74.03520, "Jersey City", "100 Greene St, Jersey City, NJ 07302", "IKOS"),
    "saint peter's university": (40.72692, -74.07139, "Jersey City", "2641 John F. Kennedy Blvd, Jersey City, NJ 07306", "Saint Peter's University (Yanitelli Center)"),
    "monty hall": (40.71984, -74.04195, "Jersey City", "43 Montgomery St, Jersey City, NJ 07302", "WFMU's Monty Hall"),
    "wfmu's monty hall": (40.71984, -74.04195, "Jersey City", "43 Montgomery St, Jersey City, NJ 07302", "WFMU's Monty Hall"),
    "south house": (40.72042, -74.04591, "Jersey City", "149 Newark Ave, Jersey City, NJ 07302", "South House"),
    "143 social": (40.72035, -74.04574, "Jersey City", "143 Newark Ave, Jersey City, NJ 07302", "143 Social"),
    "word jersey city": (40.72770, -74.04396, "Jersey City", "29 McWilliams Pl, Jersey City, NJ 07302", "WORD Jersey City"),
    "porta jersey city": (40.72020, -74.04540, "Jersey City", "135 Newark Ave, Jersey City, NJ 07302", "Porta Jersey City"),
    "the laugh tour comedy club": (40.72740, -74.03550, "Jersey City", "555 Washington Blvd, Jersey City, NJ 07310", "The Laugh Tour Comedy Club at Dorrian's"),
    "the laugh tour comedy club at dorrian's": (40.72740, -74.03550, "Jersey City", "555 Washington Blvd, Jersey City, NJ 07310", "The Laugh Tour Comedy Club at Dorrian's"),
    "dorrian's red hand": (40.72740, -74.03550, "Jersey City", "555 Washington Blvd, Jersey City, NJ 07310", "Dorrian's Red Hand"),
    "battello": (40.72630, -74.03320, "Jersey City", "502 Washington Blvd, Jersey City, NJ 07310", "Battello"),
    "brooklyn poets": (40.69435, -73.99352, "Brooklyn Heights", "144 Montague St, Brooklyn, NY 11201", "Brooklyn Poets"),
    "atelier jolie": (40.72665, -73.99212, "NoHo", "57 Great Jones St, New York, NY 10012", "Atelier Jolie"),
    "laughing buddha comedy": (40.75018, -73.99493, "Midtown", "410 8th Ave, New York, NY 10001", "Laughing Buddha Comedy (The Buddha Room)"),
    "laughing buddha comedy (the buddha room)": (40.75018, -73.99493, "Midtown", "410 8th Ave, New York, NY 10001", "Laughing Buddha Comedy (The Buddha Room)"),
    "the buddha room": (40.75018, -73.99493, "Midtown", "410 8th Ave, New York, NY 10001", "Laughing Buddha Comedy (The Buddha Room)"),
    "monte's trattoria": (40.72940, -74.00051, "Greenwich Village", "97 MacDougal St, New York, NY 10012", "Monte's Trattoria"),
    "instituto cervantes": (40.75498, -73.97082, "Midtown East", "211 E 49th St, New York, NY 10017", "Instituto Cervantes New York"),
    "instituto cervantes new york": (40.75498, -73.97082, "Midtown East", "211 E 49th St, New York, NY 10017", "Instituto Cervantes New York"),
    "bronx river art center": (40.84070, -73.87774, "West Farms", "1087 E Tremont Ave, Bronx, NY 10460", "Bronx River Art Center"),
    "lehman college art gallery": (40.87320, -73.89440, "Bedford Park", "250 Bedford Park Blvd W, Bronx, NY 10468", "Lehman College Art Gallery"),
    "bronx council on the arts": (40.84145, -73.84520, "Westchester Square", "2700 E Tremont Ave, Bronx, NY 10461", "Bronx Council on the Arts"),
    # Checked January 2027: the city's address points, OpenStreetMap, and the venue's own page or the press for the address
    "animal": (40.71745, -73.94802, "Williamsburg", "307 Meeker Ave, Brooklyn, NY 11211", "Animal"),
    "animal nyc": (40.71745, -73.94802, "Williamsburg", "307 Meeker Ave, Brooklyn, NY 11211", "Animal"),
    "the hebrew tabernacle": (40.85364, -73.93766, "Washington Heights", "551 Fort Washington Ave, New York, NY 10033", "The Hebrew Tabernacle"),
    "hebrew tabernacle": (40.85364, -73.93766, "Washington Heights", "551 Fort Washington Ave, New York, NY 10033", "The Hebrew Tabernacle"),
    "hebrew tabernacle synagogue": (40.85364, -73.93766, "Washington Heights", "551 Fort Washington Ave, New York, NY 10033", "The Hebrew Tabernacle"),
    "low cinema": (40.70118, -73.89854, "Ridgewood", "70-11 60th St, Ridgewood, NY 11385", "Low Cinema"),
    "arcadia bar & kitchen": (40.76441, -73.92311, "Astoria", "31-01 31st St, Astoria, NY 11106", "Arcadia Bar & Kitchen"),
    "arcadia bar  kitchen": (40.76441, -73.92311, "Astoria", "31-01 31st St, Astoria, NY 11106", "Arcadia Bar & Kitchen"),
    'dewitt clinton park': (40.76822, -73.99426, "Hell's Kitchen", 'W 52nd St & 11th Ave, New York, NY 10019', 'DeWitt Clinton Park'),
    'de witt clinton park': (40.76822, -73.99426, "Hell's Kitchen", 'W 52nd St & 11th Ave, New York, NY 10019', 'DeWitt Clinton Park'),
    "northside senior center": (40.71677, -73.95721, "Williamsburg", "179 N 6th St, Brooklyn, NY 11211", "Northside Senior Center"),
    "learn spanish new york": (40.73725, -73.99586, "Union Square", "51 W 14th St, New York, NY 10011", "Learn Spanish New York"),
    "baci studio": (40.70355, -73.98815, "DUMBO", "55 Anchorage Pl, Brooklyn, NY 11201", "Baci Studio"),
    "gowanus dredgers canoe club boathouse": (40.67708, -73.99005, "Gowanus", "165 2nd St, Brooklyn, NY 11231", "Gowanus Dredgers Boathouse"),
    "gowanus dredgers canoe club": (40.67708, -73.99005, "Gowanus", "165 2nd St, Brooklyn, NY 11231", "Gowanus Dredgers Boathouse"),
    "gowanus dredgers boathouse": (40.67708, -73.99005, "Gowanus", "165 2nd St, Brooklyn, NY 11231", "Gowanus Dredgers Boathouse"),
    "the theatre at st. jean's": (40.77314, -73.96086, 'Upper East Side', '150 E 76th St, New York, NY 10021', "The Theatre at St. Jean's"),
    'the theatre at st jeans': (40.77314, -73.96086, 'Upper East Side', '150 E 76th St, New York, NY 10021', "The Theatre at St. Jean's"),
    "theatre at st. jean's": (40.77314, -73.96086, 'Upper East Side', '150 E 76th St, New York, NY 10021', "The Theatre at St. Jean's"),
    "the david n. dinkins manhattan municipal building": (40.71304, -74.00346, "Civic Center", "1 Centre St, New York, NY 10007", "David N. Dinkins Manhattan Municipal Building"),
    "the david n dinkins manhattan municipal building": (40.71304, -74.00346, "Civic Center", "1 Centre St, New York, NY 10007", "David N. Dinkins Manhattan Municipal Building"),
    "sprout society": (40.70834, -73.92193, "Bushwick", "26 Scott Ave, Brooklyn, NY 11237", "Sprout Society"),
    "damballa": (40.69811, -73.93688, "Bushwick", "895 Broadway, Brooklyn, NY 11206", "Damballa"),
    "brooklyn clay industries": (40.69865, -73.9754, "Brooklyn Navy Yard", "63 Flushing Ave, Brooklyn, NY 11205", "Brooklyn Clay Industries"),
    "brooklyn creative reuse": (40.65601, -74.00741, "Sunset Park", "254 36th St, Brooklyn, NY 11232", "Brooklyn Creative Reuse"),
    "new york sign museum": (40.67618, -73.90327, "Ocean Hill", "2465 Atlantic Ave, Brooklyn, NY 11207", "New York Sign Museum"),
    "new york irish center": (40.74213, -73.95308, "Long Island City", "10-40 Jackson Ave, Long Island City, NY 11101", "New York Irish Center"),
    "ny irish center": (40.74213, -73.95308, "Long Island City", "10-40 Jackson Ave, Long Island City, NY 11101", "New York Irish Center"),
    "bungalow bar": (40.58914, -73.81714, "Rockaway Beach", "377 Beach 92nd St, Rockaway Beach, NY 11693", "Bungalow Bar"),
    "roof terrace bk": (40.70934, -73.93326, "East Williamsburg", "359 Meserole St, Brooklyn, NY 11206", "Roof Terrace BK"),
    "time out market dumbo": (40.70359, -73.99188, "DUMBO", "55 Water St, Brooklyn, NY 11201", "Time Out Market Dumbo"),
    "time out market union square": (40.73367, -73.98877, "East Village", "124 E 14th St, New York, NY 10003", "Time Out Market Union Square"),
    "westside theatre": (40.75952, -73.99256, "Hell's Kitchen", "407 W 43rd St, New York, NY 10036", "Westside Theatre Upstairs"),
    "westside theatre upstairs": (40.75952, -73.99256, "Hell's Kitchen", "407 W 43rd St, New York, NY 10036", "Westside Theatre Upstairs"),
    "westside theatre upstairs - ny": (40.75952, -73.99256, "Hell's Kitchen", "407 W 43rd St, New York, NY 10036", "Westside Theatre Upstairs"),
    "westside theatre upstairs  ny": (40.75952, -73.99256, "Hell's Kitchen", "407 W 43rd St, New York, NY 10036", "Westside Theatre Upstairs"),
    "the matriarch": (40.76000, -73.99690, "Hell's Kitchen", "512 W 42nd St, New York, NY 10036", "The Matriarch"),
    "matriarch": (40.76000, -73.99690, "Hell's Kitchen", "512 W 42nd St, New York, NY 10036", "The Matriarch"),
    "tba - 511 w 41st st": (40.76000, -73.99690, "Hell's Kitchen", "512 W 42nd St, New York, NY 10036", "The Matriarch"),
    "roebling rink": (40.70397, -73.99387, "DUMBO", "Emily Warren Roebling Plaza, Brooklyn, NY 11201", "Roebling Rink"),
    "roebling rink at brooklyn bridge park": (40.70397, -73.99387, "DUMBO", "Emily Warren Roebling Plaza, Brooklyn, NY 11201", "Roebling Rink"),
    "moca - museum of chinese in america": (40.71944, -73.99907, "Chinatown", "215 Centre St, New York, NY 10013", "Museum of Chinese in America"),
    "museum of chinese in america": (40.71944, -73.99907, "Chinatown", "215 Centre St, New York, NY 10013", "Museum of Chinese in America"),
    "museum of chinese in america (moca)": (40.71944, -73.99907, "Chinatown", "215 Centre St, New York, NY 10013", "Museum of Chinese in America"),
    "moca  museum of chinese in america": (40.71944, -73.99907, "Chinatown", "215 Centre St, New York, NY 10013", "Museum of Chinese in America"),
    "harlem run": (40.80498, -73.94478, "Harlem", "18 Mt Morris Park W, New York, NY 10027", "Harlem Run"),
    "club room soho grand": (40.72206, -74.00452, "SoHo", "310 W Broadway, New York, NY 10013", "Club Room NYC (Soho Grand)"),
    "club room nyc": (40.72206, -74.00452, "SoHo", "310 W Broadway, New York, NY 10013", "Club Room NYC (Soho Grand)"),
    "buunni coffee - pinehurst": (40.85516, -73.93759, "Washington Heights", "213 Pinehurst Ave, New York, NY 10033", "Buunni Coffee - Pinehurst"),
    "h.h. biddle house": (40.50554, -74.25421, "Tottenville", "70 Satterlee St, Staten Island, NY 10307", "H.H. Biddle House"),
    "hh biddle house": (40.50554, -74.25421, "Tottenville", "70 Satterlee St, Staten Island, NY 10307", "H.H. Biddle House"),
    "coqodaq": (40.74012, -73.98865, "Flatiron", "12 E 22nd St, New York, NY 10010", "COQODAQ"),
    "genesis house": (40.74145, -74.00831, "Meatpacking District", "40 10th Ave, New York, NY 10014", "Genesis House"),
    "bowne & co.": (40.70738, -74.00341, "Seaport", "211 Water St, New York, NY 10038", "Bowne & Co."),
    "bowne  co": (40.70738, -74.00341, "Seaport", "211 Water St, New York, NY 10038", "Bowne & Co."),
    "ballet tech studios": (40.73858, -73.98956, "Flatiron", "890 Broadway, New York, NY 10003", "Ballet Tech Studios"),
    "lulla": (40.74409, -73.99292, "Chelsea", "113 W 24th St, New York, NY 10011", "Lulla"),
    "fama new york": (40.86743, -73.91716, "Inwood", "3964 10th Ave, New York, NY 10034", "FAMA New York"),
    "fama nyc": (40.86743, -73.91716, "Inwood", "3964 10th Ave, New York, NY 10034", "FAMA New York"),
    "solomon r. guggenheim museum": (40.7829, -73.9589, "Upper East Side", "1071 5th Ave, New York, NY", "Solomon R. Guggenheim Museum"),
    "solomon r guggenheim museum": (40.7829, -73.9589, "Upper East Side", "1071 5th Ave, New York, NY", "Solomon R. Guggenheim Museum"),
    "mr. purple rooftop": (40.72176, -73.98794, "Lower East Side", "180 Orchard St, New York, NY 10002", "Mr. Purple"),
    "mr purple rooftop": (40.72176, -73.98794, "Lower East Side", "180 Orchard St, New York, NY 10002", "Mr. Purple"),
}

# Substring needle rules for matching venues in event or source titles
VENUE_RULES = [
    ("bowery ballroom", (40.7204, -73.9934, "Lower East Side", "6 Delancey St, New York, NY", "Bowery Ballroom")),
    ("mercury lounge", (40.7224, -73.9868, "Lower East Side", "217 E Houston St, New York, NY", "Mercury Lounge")),
    ("webster hall", (40.7317, -73.9891, "East Village", "125 E 11th St, New York, NY", "Webster Hall")),
    ("terminal 5", (40.7697, -73.9928, "Hell's Kitchen", "610 W 56th St, New York, NY", "Terminal 5")),
    ("irving plaza", (40.7349, -73.9884, "Union Square", "17 Irving Pl, New York, NY", "Irving Plaza")),
    ("racket nyc", (40.74308, -74.00572, "Chelsea", "431 W 16th St, New York, NY", "Racket NYC")),
    ("le poisson rouge", (40.72844, -74.00020, "Greenwich Village", "158 Bleecker St, New York, NY", "Le Poisson Rouge")),
    ("blue note", (40.7306, -74.0006, "Greenwich Village", "131 W 3rd St, New York, NY", "Blue Note Jazz Club")),
    ("smalls jazz", (40.7344, -74.0033, "Greenwich Village", "183 W 10th St, New York, NY", "Smalls Jazz Club")),
    ("village vanguard", (40.7360, -74.0016, "Greenwich Village", "178 7th Ave S, New York, NY", "Village Vanguard")),
    ("james earl jones", (40.7593, -73.9830, "Times Square", "138 W 48th St, New York, NY", "James Earl Jones Theatre")),
    ("cort theatre", (40.7593, -73.9830, "Times Square", "138 W 48th St, New York, NY", "James Earl Jones Theatre")),
    ("lena horne", (40.75996, -73.98699, "Times Square", "256 W 47th St, New York, NY", "Lena Horne Theatre")),
    ("hayes theater", (40.7577, -73.9873, "Times Square", "240 W 44th St, New York, NY", "Hayes Theater")),
    ("helen hayes", (40.7577, -73.9873, "Times Square", "240 W 44th St, New York, NY", "Hayes Theater")),
    ("palace theatre", (40.7589, -73.9847, "Times Square", "1564 Broadway, New York, NY", "Palace Theatre")),
    ("astoria bookshop", (40.7564, -73.9308, "Astoria", "36-19 30th St, Queens, NY", "The Astoria Bookshop")),
    ("community bookstore", (40.67266, -73.97643, "Park Slope", "143 7th Ave, Brooklyn, NY", "Community Bookstore")),
    ("yu & me books", (40.71496, -73.99944, "Chinatown", "44 Mulberry St, New York, NY", "Yu & Me Books")),
    ("yu and me books", (40.71496, -73.99944, "Chinatown", "44 Mulberry St, New York, NY", "Yu & Me Books")),
    ("center for fiction", (40.6869, -73.9789, "Fort Greene", "15 Lafayette Ave, Brooklyn, NY", "The Center for Fiction")),
    ("sip & play", (40.6681, -73.9869, "Park Slope", "471 5th Ave, Brooklyn, NY", "Sip & Play")),
    ("the craic", (40.71854, -73.95516, "Williamsburg", "488 Driggs Ave, Brooklyn, NY", "The Craic")),
    ("sunswick", (40.75633, -73.92575, "Astoria", "35-02 35th St, Queens, NY", "Sunswick 35/35")),
    ("boobie trap", (40.7002, -73.9161, "Bushwick", "308 Bleecker St, Brooklyn, NY", "The Boobie Trap")),
    ("11th st bar", (40.72805, -73.98126, "East Village", "510 E 11th St, New York, NY", "The 11th St Bar")),
    ("phoenix bar", (40.7300, -73.9812, "East Village", "447 E 13th St, New York, NY", "Phoenix Bar")),
    ("paddy reilly", (40.74166, -73.97852, "Kips Bay", "519 2nd Ave, New York, NY", "Paddy Reilly's Music Bar")),
    ("hartley's", (40.68254, -73.96131, "Clinton Hill", "14 Putnam Ave, Brooklyn, NY", "Hartley's")),
    ("an beal bocht", (40.88752, -73.90501, "Riverdale", "445 W 238th St, Bronx, NY", "An Beal Bocht Cafe")),
    ("the ear inn", (40.7258, -74.0097, "SoHo", "326 Spring St, New York, NY", "The Ear Inn")),
    ("ear inn", (40.7258, -74.0097, "SoHo", "326 Spring St, New York, NY", "The Ear Inn")),
    ("arthur's tavern", (40.73321, -74.00345, "West Village", "57 Grove St, New York, NY", "Arthur's Tavern")),
    ("mccarren park track", (40.7202, -73.9525, "Williamsburg", "Driggs Ave & Lorimer St, Brooklyn, NY", "McCarren Park Track")),
    ("grand army plaza", (40.6738, -73.9701, "Park Slope", "Grand Army Plaza, Brooklyn, NY", "Grand Army Plaza")),
    ("astoria park", (40.7785, -73.9238, "Astoria", "19th St & 23rd Ave, Queens, NY", "Astoria Park")),
    ("inwood hill park", (40.8698, -73.9262, "Inwood", "218th St & Indian Rd, New York, NY", "Inwood Hill Park")),
    ("fort tryon park", (40.8627, -73.9317, "Washington Heights", "741 Fort Washington Ave, New York, NY", "Fort Tryon Park")),
    ("rockefeller plaza", (40.75912, -73.97755, "Midtown", "45 Rockefeller Plaza, New York, NY", "Rockefeller Plaza")),
    ("little italy", (40.7185, -73.9975, "Little Italy", "Mulberry St between Canal & Houston, New York, NY", "Little Italy")),
    ("atlantic ave", (40.6895, -73.9890, "Brooklyn Heights", "Atlantic Ave, Brooklyn, NY", "Atlantic Avenue")),
    ("talea beer", (40.7188, -73.9482, "Williamsburg", "87 Richardson St, Brooklyn, NY", "Talea Beer Co")),
    ("torch & crown", (40.72593, -74.00479, "SoHo", "12 Vandam St, New York, NY", "Torch & Crown Brewing Company")),
    ("somewhere nowhere", (40.74431, -73.99274, "Chelsea", "112 W 25th St, New York, NY", "Somewhere Nowhere NYC")),
    ("the dl", (40.7188, -73.9890, "Lower East Side", "95 Delancey St, New York, NY", "The DL NYC")),
    ("harbor nyc", (40.76404, -73.99757, "Hell's Kitchen", "621 W 46th St, New York, NY", "Harbor NYC Rooftop")),
    ("230 fifth", (40.7440, -73.9882, "Flatiron", "230 5th Ave, New York, NY", "230 Fifth Rooftop")),
    ("slate nyc", (40.7410, -73.9926, "Chelsea", "54 W 21st St, New York, NY", "Slate NYC")),
    ("nebula", (40.7548, -73.9855, "Midtown", "135 W 41st St, New York, NY", "Nebula NYC")),
    ("taj lounge", (40.74105, -73.99292, "Chelsea", "48 W 21st St, New York, NY", "Taj II Lounge")),
    ("club cache", (40.7344, -73.9921, "Union Square", "35 E 13th St, New York, NY", "Club Cache")),
    ("iguana", (40.76412, -73.98323, "Midtown", "240 W 54th St, New York, NY", "Iguana NYC")),
    ("gonzalez y gonzalez", (40.72617, -73.99679, "Greenwich Village", "192 Mercer St, New York, NY", "Gonzalez y Gonzalez")),
    ("the stand", (40.73533, -73.98847, "Union Square", "116 E 16th St, New York, NY", "The Stand NYC")),
    ("gotham comedy", (40.7443, -73.9965, "Chelsea", "208 W 23rd St, New York, NY", "Gotham Comedy Club")),
    ("broadway comedy", (40.7645, -73.9856, "Midtown", "318 W 53rd St, New York, NY", "Broadway Comedy Club")),
    ("the back room", (40.71874, -73.98696, "Lower East Side", "102 Norfolk St, New York, NY", "The Back Room")),
    ("danznik", (40.7533, -73.9909, "Garment District", "240 W 37th St, New York, NY", "Danznik Studios (Midtown Swings)")),
    ("midtown swings", (40.7533, -73.9909, "Garment District", "240 W 37th St, New York, NY", "Midtown Swings (Danznik)")),
    ("ysbd", (40.74462, -73.99042, "NoMad", "37 W 26th St, New York, NY", "You Should Be Dancing / YSBD")),
    ("frim fram", (40.74462, -73.99042, "NoMad", "37 W 26th St, New York, NY", "Frim Fram Jam (YSBD)")),
    ("candela fridays", (40.74462, -73.99042, "NoMad", "37 W 26th St, New York, NY", "Candela Fridays")),
    ("salsa sabrosa", (40.7501, -73.9950, "Midtown", "410 8th Ave, New York, NY", "Salsa Sabrosa")),
    ("hungarian house", (40.77612, -73.95496, "Upper East Side", "213 E 82nd St, New York, NY", "Hungarian House of New York")),
    ("good shepherd", (40.77433, -73.98390, "Upper West Side", "152 W 66th St, New York, NY", "Good Shepherd Faith Presbyterian Church")),
    ("connolly's", (40.7573, -73.9837, "Times Square", "121 W 45th St, New York, NY", "Connolly's Pub")),
    ("kilowatt", (40.7656, -73.9840, "Midtown", "939 8th Ave, New York, NY", "Kilowatt Dance Studio")),
    ("mehanata", (40.71950, -73.98891, "Lower East Side", "113 Ludlow St, New York, NY", "Mehanata")),
    ("pangea", (40.7305, -73.9866, "East Village", "178 2nd Ave, New York, NY", "Pangea")),
    ("estonian house", (40.74520, -73.97615, "Murray Hill", "243 E 34th St, New York, NY", "New York Estonian House")),
    ("garibaldi plaza", (40.7308, -73.9973, "Greenwich Village", "Washington Square Park, New York, NY", "Washington Square Park (Garibaldi Plaza)")),
    ("washington square", (40.7308, -73.9973, "Greenwich Village", "Washington Square Park, New York, NY", "Washington Square Park")),
    ("pier 45", (40.7327, -74.0118, "West Village", "Pier 45, Hudson River Park, New York, NY", "Hudson River Park (Pier 45)")),
    ("pier 76", (40.7588, -74.0040, "Hell's Kitchen", "Pier 76, Hudson River Park, New York, NY", "Hudson River Park (Pier 76)")),
    ("hudson river park", (40.7327, -74.0118, "West Village", "Pier 45, Hudson River Park, New York, NY", "Hudson River Park")),
    ("bryant park", (40.7536, -73.9832, "Midtown", "Bryant Park, New York, NY", "Bryant Park")),
    ("bella abzug", (40.7561, -74.0006, "Hudson Yards", "542 W 36th St, New York, NY", "Bella Abzug Park (Hudson Yards)")),
    ("brookfield place", (40.7127, -74.0147, "Battery Park City", "230 Vesey St, New York, NY", "Brookfield Place")),
    ("port authority", (40.75689, -73.99149, "Midtown", "625 8th Ave, New York, NY", "Port Authority Bus Terminal")),
    ("penn station", (40.7506, -73.9935, "Midtown", "8th Ave & 31st St, New York, NY", "Penn Station")),
    ("gw bridge", (40.84887, -73.93842, "Washington Heights", "4211 Broadway, New York, NY", "George Washington Bridge Bus Terminal")),
    ("the hugh", (40.75841, -73.96994, "Midtown East", "157 E 53rd St, New York, NY", "The Hugh")),
    ("pearl studios", (40.75303, -73.99242, "Garment District", "500 8th Ave, New York, NY", "Pearl Studios")),
    ("adelante", (40.7471, -73.9877, "NoMad", "25 W 31st St, New York, NY", "Adelante Studios")),
    ("comedy cellar", (40.7301, -74.0003, "Greenwich Village", "117 MacDougal St, New York, NY", "Comedy Cellar")),
    ("greenwich village comedy", (40.72966, -74.00108, "Greenwich Village", "99 MacDougal St, New York, NY", "Greenwich Village Comedy Club")),
    ("grisly pear", (40.7298, -74.0003, "Greenwich Village", "107 MacDougal St, New York, NY", "The Grisly Pear")),
    ("stand up ny", (40.7591, -73.9862, "Times Square", "221 W 46th St, New York, NY", "Stand Up NY at Bond 45")),
    ("west side comedy", (40.7808, -73.9804, "Upper West Side", "201 W 75th St, New York, NY", "West Side Comedy Club")),
    ("stand west", (40.7425, -74.0067, "Chelsea", "407 W 15th St, New York, NY", "The Stand West")),
    ("brooklyn improv", (40.72069, -73.96008, "Williamsburg", "64 N 9th St, Brooklyn, NY", "Brooklyn Improv")),
    ("greenpoint comedy", (40.72957, -73.95834, "Greenpoint", "66 Greenpoint Ave, Brooklyn, NY", "Greenpoint Comedy Club")),
    ("bushwick comedy", (40.7020, -73.9300, "Bushwick", "259 Melrose St, Brooklyn, NY", "Bushwick Comedy Club")),
    ("the pit (", (40.7477, -73.9923, "Chelsea", "154 W 29th St, New York, NY", "The PIT")),
    ("st. marks comedy", (40.7290, -73.9891, "East Village", "12 St Marks Pl, New York, NY", "St. Marks Comedy Club")),
    ("magnet theater", (40.74869, -73.99535, "Chelsea", "254 W 29th St, New York, NY", "Magnet Theater")),
    ("asylum", (40.74060, -73.98473, "Flatiron", "123 E 24th St, New York, NY", "Asylum NYC")),
    ("caveat", (40.7206, -73.9847, "Lower East Side", "21A Clinton St, New York, NY", "Caveat NYC")),
    ("strand", (40.7333, -73.9908, "Union Square", "828 Broadway, New York, NY", "Strand Book Store")),
    ("p&t knitwear", (40.72176, -73.98794, "Lower East Side", "180 Orchard St, New York, NY", "P&T Knitwear")),
    ("housing works", (40.7243, -73.9967, "SoHo", "126 Crosby St, New York, NY", "Housing Works Bookstore Cafe")),
    ("mcnally jackson", (40.7231, -73.9954, "SoHo", "52 Prince St, New York, NY", "McNally Jackson")),
    ("bluestockings", (40.71892, -73.98585, "Lower East Side", "116 Suffolk St, New York, NY", "Bluestockings")),
    ("os nyc", (40.71592, -73.99677, "Chinatown / LES", "50 Bowery, New York, NY", "OS NYC")),
    ("uncommons", (40.7293, -73.9987, "Greenwich Village", "230 Thompson St, New York, NY", "The Uncommons")),
    ("hex & company east", (40.77038, -73.95378, "Upper East Side", "1462 1st Ave, New York, NY 10075", "Hex & Company East Side")),
    ("hex and company - east", (40.77038, -73.95378, "Upper East Side", "1462 1st Ave, New York, NY 10075", "Hex & Company East Side")),
    ("hex & company union square", (40.73285, -73.9918, "Greenwich Village", "801 Broadway, New York, NY 10003", "Hex & Company Union Square")),
    ("hex & company", (40.80651, -73.96550, "Morningside Heights", "2911 Broadway, New York, NY", "Hex & Company")),
    ("pieces bar", (40.7340, -74.0004, "West Village", "8 Christopher St, New York, NY", "Pieces Bar")),
    ("stonewall", (40.7338, -74.0027, "West Village", "53 Christopher St, New York, NY", "The Stonewall Inn")),
    ("mona's", (40.72919, -73.97848, "East Village", "224 Ave B, New York, NY", "Mona's")),
    ("monas", (40.72919, -73.97848, "East Village", "224 Ave B, New York, NY", "Mona's")),
    ("king jagiello", (40.7725, -73.9702, "Central Park", "Central Park, New York, NY", "Central Park (King Jagiello)")),
    ("summerstage", (40.7724, -73.9715, "Central Park", "Central Park, New York, NY", "Central Park SummerStage")),
    ("apollo", (40.8100, -73.9501, "Harlem", "253 W 125th St, New York, NY", "Apollo Theater")),
    ("symphony space", (40.79391, -73.97289, "Upper West Side", "2537 Broadway, New York, NY", "Symphony Space")),
    ("library for the performing arts", (40.7736, -73.9845, "Lincoln Square", "40 Lincoln Center Plaza, New York, NY", "The New York Public Library for the Performing Arts")),
    ("lincoln center", (40.7725, -73.9835, "Upper West Side", "10 Lincoln Center Plaza, New York, NY", "Lincoln Center")),
    ("beacon theatre", (40.7803, -73.9814, "Upper West Side", "2124 Broadway, New York, NY", "Beacon Theatre")),
    ("radio city", (40.7599, -73.9799, "Midtown", "1260 6th Ave, New York, NY", "Radio City Music Hall")),
    ("madison square garden", (40.7505, -73.9934, "Midtown", "4 Pennsylvania Plaza, New York, NY", "Madison Square Garden")),
    ("carnegie hall", (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall")),
    ("stern auditorium", (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Stern Auditorium)")),
    ("zankel hall", (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Zankel Hall)")),
    ("weill recital hall", (40.7651, -73.9799, "Midtown", "881 7th Ave, New York, NY", "Carnegie Hall (Weill Recital Hall)")),
    ("sony hall", (40.7592, -73.9868, "Times Square", "235 W 46th St, New York, NY", "Sony Hall")),
    ("town hall", (40.7560, -73.9845, "Times Square", "123 W 43rd St, New York, NY", "The Town Hall")),
    ("city winery", (40.74344, -74.00990, "Chelsea", "25 11th Ave, New York, NY", "City Winery NYC")),
    ("sobs", (40.7282, -74.0049, "SoHo", "204 Varick St, New York, NY", "S.O.B.'s")),
    ("s.o.b.", (40.7282, -74.0049, "SoHo", "204 Varick St, New York, NY", "S.O.B.'s")),
    ("cafe wha", (40.7301, -74.0004, "Greenwich Village", "115 MacDougal St, New York, NY", "Cafe Wha?")),
    ("pubkey", (40.73223, -73.99999, "Greenwich Village", "85 Washington Pl, New York, NY", "Pubkey")),
    ("houston hall", (40.7285, -74.0042, "West Village", "222 W Houston St, New York, NY", "Houston Hall")),
    ("bleecker street bar", (40.72590, -73.99509, "NoHo", "56-58 Bleecker St, New York, NY", "Bleecker Street Bar")),
    ("berlin", (40.72301, -73.98605, "East Village", "25 Ave A, New York, NY", "Berlin Under A")),
    ("night club 101", (40.7262, -73.9840, "East Village", "101 Ave A, New York, NY", "Night Club 101")),
    ("culture club", (40.7516, -73.9840, "Midtown", "20 W 39th St, New York, NY", "The Culture Club")),
    ("new world stages", (40.7628, -73.9877, "Hell's Kitchen", "340 W 50th St, New York, NY", "New World Stages")),
    ("lena horne", (40.75996, -73.98699, "Theater District", "256 W 47th St, New York, NY", "Lena Horne Theatre")),
    ("chelsea bell", (40.7470, -73.9970, "Chelsea", "316 8th Ave, New York, NY", "The Chelsea Bell")),
    ("overlook", (40.7516, -73.9725, "Midtown East", "225 E 44th St, New York, NY", "Overlook")),
    ("american whiskey", (40.74938, -73.99407, "Midtown", "247 W 30th St, New York, NY", "American Whiskey")),
    ("tompkins square", (40.7264, -73.9818, "East Village", "E 7th St to E 10th St, New York, NY", "Tompkins Square Park")),
    ("carl schurz", (40.7745, -73.9431, "Upper East Side", "East End Ave & E 86th St, New York, NY", "Carl Schurz Park")),
    ("metropolitan pavilion", (40.74056, -73.99575, "Chelsea", "125 W 18th St, New York, NY", "Metropolitan Pavilion")),
    ("under st. marks", (40.72729, -73.98497, "East Village", "94 St Marks Pl, New York, NY", "Under St. Marks Theatre")),
    ("st. marks theatre", (40.72729, -73.98497, "East Village", "94 St Marks Pl, New York, NY", "Under St. Marks Theatre")),
    ("red room", (40.7266, -73.9896, "East Village", "85 E 4th St, New York, NY", "The Red Room at KGB Bar")),
    ("hudson yards", (40.7538, -74.0022, "Hudson Yards", "20 Hudson Yards, New York, NY", "Hudson Yards Public Square")),
    ("fashion industries", (40.74568, -73.99636, "Chelsea", "225 W 24th St, New York, NY", "High School of Fashion Industries")),
    ("st. mary the virgin", (40.7583, -73.9837, "Theater District", "145 W 46th St, New York, NY", "Church of St. Mary the Virgin")),
    ("tishman auditorium", (40.7354, -73.9971, "Greenwich Village", "66 W 12th St, New York, NY", "The New School Tishman Auditorium")),
    ("the new school", (40.7354, -73.9971, "Greenwich Village", "66 W 12th St, New York, NY", "The New School Tishman Auditorium")),
    ("sesh comedy", (40.71652, -73.99492, "Chinatown / LES", "55 Chrystie St, New York, NY", "Sesh Comedy")),
    ("flop house (east village)", (40.7222, -73.9892, "East Village", "201 Allen St, New York, NY", "Flop House Comedy (East Village)")),
    ("club cumming", (40.72541, -73.98338, "East Village", "505 E 6th St, New York, NY", "Club Cumming")),
    ("bowery palace", (40.7257, -73.9917, "East Village", "327 Bowery, New York, NY 10003", "Bowery Palace")),
    ("pianos", (40.72101, -73.98762, "Lower East Side", "158 Ludlow St, New York, NY", "Pianos NYC")),
    ("the rooftop at pier 17", (40.7061, -74.0022, "Seaport / FiDi", "89 South St, New York, NY", "The Rooftop at Pier 17")),
    ("pier 17", (40.7061, -74.0022, "Seaport / FiDi", "89 South St, New York, NY", "The Rooftop at Pier 17")),
    ("palladium times square", (40.7578, -73.9863, "Times Square", "1515 Broadway, New York, NY", "Palladium Times Square")),
    ("rough trade", (40.75915, -73.97960, "Midtown", "30 Rockefeller Plaza, New York, NY", "Rough Trade NYC")),
    ("sid gold's", (40.74596, -73.99359, "Chelsea", "165 W 26th St, New York, NY", "Sid Gold's Request Room")),
    ("marquee", (40.75010, -74.00283, "Chelsea", "289 10th Ave, New York, NY", "Marquee New York")),
    ("flop house comedy club east village", (40.7225, -73.9892, "East Village", "201 Allen St, New York, NY", "Flop House Comedy (East Village)")),
    ("talea beer penn district", (40.7492, -73.9910, "Midtown", "160 W 32nd St, New York, NY", "Talea Beer Co (Penn District)")),
    ("dizzy’s club", (40.7685, -73.9830, "Columbus Circle", "10 Columbus Circle, New York, NY", "Dizzy's Club")),
    ("the stone", (40.73659, -73.99649, "Greenwich Village", "55 W 13th St, New York, NY", "The Stone at The New School")),
    ("the center", (40.7381, -74.0012, "Greenwich Village", "208 W 13th St, New York, NY", "The Center (LGBTQ+ Community Center)")),
    ("soho playhouse", (40.72655, -74.00436, "SoHo", "15 Vandam St, New York, NY", "SoHo Playhouse")),
    ("duane park", (40.7247, -73.9926, "Bowery / NoHo", "308 Bowery, New York, NY", "Duane Park")),
    ("the sheen center", (40.72534, -73.99337, "NoHo", "18 Bleecker St, New York, NY", "The Sheen Center for Thought & Culture")),
    ("sheen center", (40.72534, -73.99337, "NoHo", "18 Bleecker St, New York, NY", "The Sheen Center for Thought & Culture")),
    ("the cooper union", (40.7291, -73.9905, "East Village", "7 E 7th St, New York, NY", "The Cooper Union")),
    ("cooper union", (40.7291, -73.9905, "East Village", "7 E 7th St, New York, NY", "The Cooper Union")),
    ("comedy club east village", (40.7265, -73.9897, "East Village", "85 E 4th St, New York, NY", "New York Comedy Club East Village")),
    ("the high line", (40.7480, -74.0048, "Chelsea", "Gansevoort St & Washington St, New York, NY", "The High Line")),
    ("comedy club midtown", (40.7388, -73.9809, "Midtown South", "241 E 24th St, New York, NY", "New York Comedy Club Midtown")),
    ("dont tell mama", (40.7607, -73.9897, "Midtown / Hell's Kitchen", "343 W 46th St, New York, NY", "Don't Tell Mama")),
    ("paley center", (40.76060, -73.97758, "Midtown", "25 W 52nd St, New York, NY", "The Paley Center for Media")),
    ("kaufman music", (40.7749, -73.9829, "Upper West Side", "129 W 67th St, New York, NY", "Kaufman Music Center")),
    ("chamber music society", (40.77382, -73.98315, "Upper West Side", "1941 Broadway, New York, NY", "Chamber Music Society of Lincoln Center")),
    ("city ballet", (40.7719, -73.9836, "Upper West Side", "20 Lincoln Center Plaza, New York, NY", "New York City Ballet")),
    ("grand bazaar", (40.78090, -73.97819, "Upper West Side", "100 W 77th St, New York, NY", "Grand Bazaar NYC")),
    ("comedy club upper west", (40.78282, -73.98017, "Upper West Side", "236 W 78th St, New York, NY", "New York Comedy Club Upper West Side")),
    ("comic strip live", (40.7749, -73.9536, "Upper East Side", "1568 2nd Ave, New York, NY", "Comic Strip Live NYC")),
    ("miller theatre", (40.8080, -73.9634, "Morningside Heights", "2960 Broadway, New York, NY", "Miller Theatre at Columbia University")),
    ("shrine", (40.8143, -73.9443, "Harlem", "2271 Adam Clayton Powell Jr Blvd, New York, NY", "Shrine Harlem")),
    ("silvana", (40.80439, -73.95581, "Harlem", "300 W 116th St, New York, NY", "Silvana NYC")),
    ("united palace theatre", (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace")),
    ("united palace theater", (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace")),
    ("united palace", (40.8466, -73.9378, "Washington Heights", "4140 Broadway, New York, NY", "United Palace")),
    ("columbus circle", (40.7681, -73.9819, "Columbus Circle", "Columbus Circle & Broadway, New York, NY", "Columbus Circle")),
    ("governors island", (40.6908, -74.0169, "Governors Island", "Governors Island, New York, NY", "Governors Island")),
    ("downtown brooklyn partnership", (40.6932, -73.9855, "Downtown Brooklyn", "Fulton St & Flatbush Ave, Brooklyn, NY", "Downtown Brooklyn")),
    ("meatpacking district", (40.7408, -74.0080, "Meatpacking District", "Gansevoort St & 9th Ave, New York, NY", "Meatpacking District")),
    ("american folk art museum", (40.77315, -73.98139, "Lincoln Square", "2 Lincoln Square, New York, NY", "American Folk Art Museum")),

    # Brooklyn Rules
    ("flop house", (40.71221, -73.95578, "Williamsburg", "362 Grand St, Brooklyn, NY", "Flop House Comedy Club")),
    ("brooklyn monarch", (40.7107, -73.9358, "East Williamsburg", "23 Meadow St, Brooklyn, NY", "The Brooklyn Monarch")),
    ("the meadows", (40.7106, -73.9360, "East Williamsburg", "17 Meadow St, Brooklyn, NY", "The Meadows")),
    ("brooklyn paramount", (40.69031, -73.98093, "Downtown Brooklyn", "385 Flatbush Ave Ext, Brooklyn, NY", "Brooklyn Paramount")),
    ("paramount", (40.69031, -73.98093, "Downtown Brooklyn", "385 Flatbush Ave Ext, Brooklyn, NY", "Brooklyn Paramount")),
    ("under the k bridge", (40.7275, -73.9348, "Greenpoint", "Thomas St & Gardner Ave, Brooklyn, NY", "Under the K Bridge Park")),
    ("roulette", (40.68568, -73.98074, "Downtown Brooklyn", "509 Atlantic Ave, Brooklyn, NY", "Roulette Intermedium")),
    ("national sawdust", (40.71890, -73.96137, "Williamsburg", "80 N 6th St, Brooklyn, NY", "National Sawdust")),
    ("saint vitus", (40.7071, -73.9219, "Bushwick", "428 Troutman St, Brooklyn, NY", "Saint Vitus Bar")),
    ("lunatico", (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico")),
    ("lunàtico", (40.68340, -73.93468, "Bed-Stuy", "486 Halsey St, Brooklyn, NY", "Bar LunÀtico")),
    ("brooklyn steel", (40.7193, -73.9388, "East Williamsburg", "319 Frost St, Brooklyn, NY", "Brooklyn Steel")),
    ("music hall of williamsburg", (40.7194, -73.9616, "Williamsburg", "66 N 6th St, Brooklyn, NY", "Music Hall of Williamsburg")),
    ("elsewhere", (40.7093, -73.9232, "Bushwick", "599 Johnson Ave, Brooklyn, NY", "Elsewhere")),
    ("warsaw", (40.7224, -73.9489, "Greenpoint", "261 Driggs Ave, Brooklyn, NY", "Warsaw Brooklyn")),
    ("baby's all right", (40.7101, -73.9634, "Williamsburg", "146 Broadway, Brooklyn, NY", "Baby's All Right")),
    ("babys all right", (40.7101, -73.9634, "Williamsburg", "146 Broadway, Brooklyn, NY", "Baby's All Right")),
    ("sultan room", (40.70556, -73.92234, "Bushwick", "234 Starr St, Brooklyn, NY", "The Sultan Room")),
    ("good room", (40.72688, -73.95287, "Greenpoint", "98 Meserole Ave, Brooklyn, NY", "Good Room")),
    ("public records", (40.68218, -73.98639, "Gowanus", "233 Butler St, Brooklyn, NY", "Public Records")),
    ("c'mon everybody", (40.68831, -73.95682, "Bed-Stuy", "325 Franklin Ave, Brooklyn, NY", "C'mon Everybody")),
    ("house of yes", (40.7068, -73.9237, "Bushwick", "2 Wyckoff Ave, Brooklyn, NY", "House of Yes")),
    ("3 dollar bill", (40.70829, -73.93797, "East Williamsburg", "260 Meserole St, Brooklyn, NY", "3 Dollar Bill")),
    ("three dollar bill", (40.70829, -73.93797, "East Williamsburg", "260 Meserole St, Brooklyn, NY", "3 Dollar Bill")),
    ("xanadu", (40.70643, -73.92146, "Bushwick", "262 Starr St, Brooklyn, NY", "Xanadu Roller Arts")),
    ("eastville", (40.68592, -73.98162, "Boerum Hill", "487 Atlantic Ave, Brooklyn, NY", "EastVille Comedy Club")),
    ("montague diner", (40.69432, -73.99341, "Brooklyn Heights", "148 Montague St, Brooklyn, NY", "Montague Diner")),
    ("sweet catch bk", (40.65738, -73.95052, "Prospect Lefferts", "1222 Nostrand Ave, Brooklyn, NY", "Sweet Catch BK")),
    ("vacations bar", (40.70808, -73.92050, "Bushwick", "48 Cypress Ave, Brooklyn, NY", "Vacations Bar & Rooftop")),
    ("superior ingredients", (40.72230, -73.95785, "Williamsburg", "74 Wythe Ave, Brooklyn, NY", "Superior Ingredients")),
    ("bossa nova", (40.69795, -73.92793, "Bushwick", "1271 Myrtle Ave, Brooklyn, NY", "Bossa Nova Civic Club")),
    ("jupiter disco", (40.70823, -73.92359, "Bushwick", "1237 Flushing Ave, Brooklyn, NY", "Jupiter Disco")),
    ("pete's candy", (40.7183, -73.9501, "Williamsburg", "709 Lorimer St, Brooklyn, NY", "Pete's Candy Store")),
    ("skinny dennis", (40.7158, -73.9618, "Williamsburg", "152 Metropolitan Ave, Brooklyn, NY", "Skinny Dennis")),
    ("union pool", (40.7150, -73.9517, "Williamsburg", "484 Union Ave, Brooklyn, NY", "Union Pool")),
    ("wonderville", (40.69240, -73.92761, "Bushwick", "1186 Broadway, Brooklyn, NY", "Wonderville")),
    ("smashville", (40.69240, -73.92761, "Bushwick", "1186 Broadway, Brooklyn, NY", "Wonderville (Smashville)")),
    ("tiny cupboard", (40.6836, -73.9112, "Bushwick", "10 Cooper St, Brooklyn, NY", "The Tiny Cupboard")),
    ("the keep", (40.7083, -73.9196, "Bushwick", "205 Cypress Ave, Brooklyn, NY", "The Keep")),
    ("the bell house", (40.67374, -73.99168, "Gowanus", "149 7th St, Brooklyn, NY", "The Bell House")),
    ("bell house", (40.67374, -73.99168, "Gowanus", "149 7th St, Brooklyn, NY", "The Bell House")),
    ("littlefield", (40.6786, -73.9834, "Gowanus", "635 Sackett St, Brooklyn, NY", "Littlefield")),
    ("union hall", (40.6760, -73.9796, "Park Slope", "702 Union St, Brooklyn, NY", "Union Hall")),
    ("young ethel", (40.66722, -73.98828, "Park Slope", "506 5th Ave, Brooklyn, NY", "Young Ethel's")),
    ("young ethels", (40.66722, -73.98828, "Park Slope", "506 5th Ave, Brooklyn, NY", "Young Ethel's")),
    ("freddy's bar", (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom")),
    ("freddys bar", (40.6632, -73.9911, "Park Slope", "627 5th Ave, Brooklyn, NY", "Freddy's Bar & Backroom")),
    ("gold sounds", (40.7026, -73.9296, "Bushwick", "44 Wilson Ave, Brooklyn, NY", "Gold Sounds")),
    ("jalopy", (40.68134, -74.00421, "Red Hook", "315 Columbia St, Brooklyn, NY", "Jalopy Theatre")),
    ("flux factory", (40.7524, -73.9347, "Long Island City", "39-31 29th St, Queens, NY", "Flux Factory")),
    ("flux iv", (40.7524, -73.9347, "Long Island City", "39-31 29th St, Queens, NY", "Flux Factory")),
    ("syndicated", (40.7049, -73.9333, "Bushwick", "40 Bogart St, Brooklyn, NY", "Syndicated Bar Theater Kitchen")),
    ("threes brewing greenpoint", (40.7302, -73.9574, "Greenpoint", "113 Franklin St, Brooklyn, NY", "Threes Brewing Greenpoint")),
    ("threes brewing (greenpoint)", (40.7302, -73.9574, "Greenpoint", "113 Franklin St, Brooklyn, NY", "Threes Brewing Greenpoint")),
    ("hive mind books", (40.70102, -73.91748, "Bushwick", "219 Irving Ave, Brooklyn, NY", "Hive Mind Books")),
    ("book club bar", (40.72300, -73.98323, "East Village", "197 E 3rd St, New York, NY", "Book Club Bar")),
    ("mysterious bookshop", (40.7153, -74.0091, "TriBeCa", "58 Warren St, New York, NY", "The Mysterious Bookshop")),
    ("anyone comics", (40.6688, -73.9511, "Crown Heights", "1216 Union St, Brooklyn, NY", "Anyone Comics")),
    ("studio museum", (40.8086, -73.9476, "Harlem", "144 W 125th St, New York, NY", "Studio Museum in Harlem")),
    ("italian cultural institute", (40.7689, -73.9658, "Upper East Side", "686 Park Ave, New York, NY", "Italian Cultural Institute of New York")),
    ("hester street fair", (40.7138, -73.9896, "Lower East Side", "185 E Broadway, New York, NY", "Hester Street Fair")),
    ("salsa salsa", (40.68268, -73.97912, "Park Slope", "55 4th Ave, Brooklyn, NY", "Salsa Salsa Dance Studio")),
    ("265 4th ave", (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Prospect Park Board Gaming")),
    ("prospect park board", (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Prospect Park Board Gaming")),
    ("brooklyn strategist", (40.6830, -73.9961, "Cobble Hill", "333 Court St, Brooklyn, NY", "The Brooklyn Strategist")),
    ("books are magic", (40.6840, -73.9920, "Cobble Hill", "225 Smith St, Brooklyn, NY", "Books Are Magic")),
    ("greenlight", (40.68605, -73.97469, "Fort Greene", "686 Fulton St, Brooklyn, NY", "Greenlight Bookstore")),
    ("brooklyn brainery", (40.67492, -73.96701, "Prospect Heights", "190 Underhill Ave, Brooklyn, NY", "Brooklyn Brainery")),
    ("vanderbilt open streets", (40.6784, -73.9688, "Prospect Heights", "Vanderbilt Ave, Brooklyn, NY", "Vanderbilt Ave Open Streets")),
    ("abolitionist place", (40.6917, -73.9853, "Downtown Brooklyn", "225 Duffield St, Brooklyn, NY", "Abolitionist Place Park")),
    ("domino park", (40.7158, -73.9678, "Williamsburg", "15 River St, Brooklyn, NY", "Domino Park")),
    ("box house hotel", (40.73783, -73.95355, "Greenpoint", "77 Box St, Brooklyn, NY", "The Box House Hotel")),
    ("java street", (40.73143, -73.95882, "Greenpoint", "59 Java St, Brooklyn, NY", "Java Street Community Garden")),
    ("barclays", (40.6826, -73.9754, "Prospect Heights", "620 Atlantic Ave, Brooklyn, NY", "Barclays Center")),
    ("kings theatre", (40.64604, -73.95735, "Flatbush", "1027 Flatbush Ave, Brooklyn, NY", "Kings Theatre")),
    ("brooklyn bowl", (40.7219, -73.9575, "Williamsburg", "61 Wythe Ave, Brooklyn, NY", "Brooklyn Bowl")),
    ("nitehawk cinema prospect park", (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park")),
    ("nitehawk cinema-prospect park", (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park")),
    ("nitehawk cinema - prospect park", (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park")),
    ("nitehawk prospect park", (40.6616, -73.9797, "Park Slope", "188 Prospect Park W, Brooklyn, NY", "Nitehawk Cinema Prospect Park")),
    ("grisly pear midtown", (40.7646, -73.9832, "Hell's Kitchen", "243 W 54th St, New York, NY", "The Grisly Pear Midtown")),
    ("grisly pear - midtown", (40.7646, -73.9832, "Hell's Kitchen", "243 W 54th St, New York, NY", "The Grisly Pear Midtown")),
    ("city vineyard", (40.7213, -74.0124, "Tribeca", "233 West St, New York, NY", "City Vineyard")),
    ("nitehawk", (40.7163, -73.9626, "Williamsburg", "136 Metropolitan Ave, Brooklyn, NY", "Nitehawk Cinema")),
    ("pioneer works", (40.67922, -74.01213, "Red Hook", "159 Pioneer St, Brooklyn, NY", "Pioneer Works")),
    ("industry city", (40.6558, -74.0083, "Sunset Park", "220 36th St, Brooklyn, NY", "Industry City")),
    ("royal palms", (40.67854, -73.98699, "Gowanus", "514 Union St, Brooklyn, NY", "Royal Palms Shuffleboard Club")),
    ("mayday space", (40.70412, -73.91629, "Bushwick", "176 St Nicholas Ave, Brooklyn, NY", "Mayday Space")),
    ("cloud city", (40.7162, -73.9632, "Williamsburg", "85 N 1st St, Brooklyn, NY", "Cloud City")),
    ("secret pour", (40.6937, -73.9298, "Bushwick / Bed-Stuy", "1114 DeKalb Ave, Brooklyn, NY", "Secret Pour")),
    ("cobra club", (40.70671, -73.92351, "Bushwick", "6 Wyckoff Ave, Brooklyn, NY", "The Cobra Club")),
    ("lucky 13 saloon", (40.6782, -73.9836, "Gowanus", "644 Sackett St, Brooklyn, NY", "Lucky 13 Saloon")),
    ("100 sutton", (40.72658, -73.94056, "Greenpoint", "100 Sutton St, Brooklyn, NY", "100 Sutton")),
    ("brick theater", (40.71430, -73.94974, "Williamsburg", "579 Metropolitan Ave, Brooklyn, NY", "The Brick Theater")),
    ("maria hernandez park", (40.7032, -73.9239, "Bushwick", "Knickerbocker Ave & Starr St, Brooklyn, NY", "Maria Hernandez Park")),
    ("sisters", (40.6829, -73.9652, "Clinton Hill", "900 Fulton St, Brooklyn, NY", "Sisters Brooklyn")),
    ("marsha p. johnson", (40.7212, -73.9628, "Williamsburg", "90 Kent Ave, Brooklyn, NY", "Marsha P. Johnson State Park")),
    ("old stone house", (40.6727, -73.9846, "Park Slope", "336 3rd St, Brooklyn, NY", "Old Stone House")),
    ("halyards", (40.6733, -73.9899, "Gowanus", "406 3rd Ave, Brooklyn, NY", "Halyards Gowanus")),
    ("coney island usa", (40.57523, -73.97984, "Coney Island", "1208 Surf Ave, Brooklyn, NY", "Coney Island USA")),
    ("freak bar", (40.57523, -73.97984, "Coney Island", "1208 Surf Ave, Brooklyn, NY", "Coney Island USA Freak Bar")),
    ("alphaville", (40.70049, -73.92586, "Bushwick", "140 Wilson Ave, Brooklyn, NY", "Alphaville")),
    ("the broadway", (40.69090, -73.92495, "Bushwick", "1272 Broadway, Brooklyn, NY", "The Broadway")),
    ("sleepwalk", (40.70734, -73.93954, "Bushwick", "251 Bushwick Ave, Brooklyn, NY", "Sleepwalk")),
    ("red pavilion", (40.70823, -73.92359, "Bushwick", "1241 Flushing Ave, Brooklyn, NY", "The Red Pavilion")),
    ("purgatory", (40.6872, -73.9057, "Bushwick", "675 Central Ave, Brooklyn, NY", "Purgatory")),
    ("starr bar", (40.70498, -73.92291, "Bushwick", "214 Starr St, Brooklyn, NY", "Starr Bar")),
    ("eris deep", (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Deep Space")),
    ("eris main", (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Mainstage")),
    ("eris evolution", (40.7078, -73.9440, "Williamsburg", "167 Graham Ave, Brooklyn, NY", "Eris Evolution")),
    ("barbès", (40.6678, -73.9838, "Park Slope", "376 9th St, Brooklyn, NY", "Barbès")),
    ("dizzy's club", (40.7686, -73.9830, "Columbus Circle", "10 Columbus Circle, New York, NY", "Dizzy's Club")),
    ("midnight blue", (40.7376, -73.9873, "Gramercy", "106 E 19th St, New York, NY", "Midnight Blue")),
    ("st. mazie", (40.71260, -73.95583, "Williamsburg", "345 Grand St, Brooklyn, NY", "St. Mazie")),
    ("st mazie", (40.71260, -73.95583, "Williamsburg", "345 Grand St, Brooklyn, NY", "St. Mazie")),
    ("bedford ave comedy club", (40.71148, -73.9629, "Williamsburg", "353 Bedford Ave, Brooklyn, NY 11211", "Moxy Williamsburg")),
    ("old man hustle", (40.7135, -73.9616, "Williamsburg", "308 Bedford Ave, Brooklyn, NY", "Old Man Hustle BKLYN Comedy Club")),
    ("brooklyn art haus", (40.71347, -73.95495, "Williamsburg", "24 Marcy Ave, Brooklyn, NY", "Brooklyn Art Haus")),
    ("crown hill theater", (40.67116, -73.95010, "Crown Heights", "763 Nostrand Ave, Brooklyn, NY", "Crown Hill Theater")),
    ("mama tried", (40.66052, -74.00078, "Sunset Park", "787 3rd Ave, Brooklyn, NY", "Mama Tried")),
    ("brooklyn storehouse", (40.7011, -73.9715, "Brooklyn Navy Yard", "Building 293, Brooklyn Navy Yard, Brooklyn, NY", "Brooklyn Storehouse")),
    ("alamo drafthouse (lower manhattan)", (40.70786, -74.00898, "Financial District", "28 Liberty St, New York, NY 10005", "Alamo Drafthouse (Lower Manhattan)")),
    ("alamo drafthouse lower manhattan", (40.70786, -74.00898, "Financial District", "28 Liberty St, New York, NY 10005", "Alamo Drafthouse (Lower Manhattan)")),
    ("alamo drafthouse (staten island)", (40.56658, -74.10967, "Staten Island", "2636 Hylan Blvd, Staten Island, NY 10306", "Alamo Drafthouse (Staten Island)")),
    ("alamo drafthouse staten island", (40.56658, -74.10967, "Staten Island", "2636 Hylan Blvd, Staten Island, NY 10306", "Alamo Drafthouse (Staten Island)")),
    ("alamo drafthouse", (40.69107, -73.98287, "Downtown Brooklyn", "445 Albee Square W, Brooklyn, NY", "Alamo Drafthouse Cinema")),
    ("brooklyn brainery", (40.67492, -73.96701, "Prospect Heights", "190 Underhill Ave, Brooklyn, NY", "Brooklyn Brainery")),
    ("nyc resistor", (40.6834, -73.9818, "Boerum Hill", "87 3rd Ave, Brooklyn, NY", "NYC Resistor")),
    ("twenty sided", (40.71221, -73.95578, "Williamsburg", "362 Grand St, Brooklyn, NY", "Twenty Sided Store")),
    ("brooklan", (40.70523, -73.92456, "Bushwick", "339 Troutman St, Brooklyn, NY", "BrookLAN")),
    ("mccarren parkhouse", (40.72202, -73.95185, "Williamsburg / Greenpoint", "855 Lorimer St, Brooklyn, NY", "McCarren Parkhouse")),
    ("spritzenhaus", (40.72331, -73.95304, "Greenpoint", "33 Nassau Ave, Brooklyn, NY", "Spritzenhaus33")),
    ("kent ale house", (40.72234, -73.95927, "Williamsburg", "51 Kent Ave, Brooklyn, NY", "Kent Ale House")),
    ("old stone house", (40.6728, -73.9845, "Park Slope", "336 3rd St, Brooklyn, NY", "Old Stone House")),
    ("new york society for ethical culture", (40.77084, -73.98019, "Upper West Side", "2 W 64th St, New York, NY", "New York Society for Ethical Culture")),
    ("ny society for ethical culture", (40.77084, -73.98019, "Upper West Side", "2 W 64th St, New York, NY", "New York Society for Ethical Culture")),
    ("ethical culture", (40.67537, -73.98409, "Park Slope", "269 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture")),
    ("265 4th ave", (40.67549, -73.98392, "Park Slope", "265 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture")),
    ("269 4th ave", (40.67537, -73.98409, "Park Slope", "269 4th Ave, Brooklyn, NY", "Brooklyn Society for Ethical Culture")),
    ("whoopsie daisy", (40.66869, -73.95316, "Crown Heights", "225 Rogers Ave, Brooklyn, NY", "Whoopsie Daisy")),
    ("ange noir", (40.70426, -73.93419, "Bushwick", "247 Varet St, Brooklyn, NY", "Ange Noir Cafe")),
    ("city league coffee", (40.6352, -74.0235, "Bay Ridge", "6808 4th Ave, Brooklyn, NY", "City League Coffee Roasters")),

    # Queens Rules
    ("knockdown center", (40.71560, -73.91418, "Maspeth", "52-19 Flushing Ave, Queens, NY", "Knockdown Center")),
    ("kew & willow", (40.70787, -73.83074, "Kew Gardens", "81-63 Lefferts Blvd, Queens, NY", "Kew & Willow Books")),
    ("kew and willow", (40.70787, -73.83074, "Kew Gardens", "81-63 Lefferts Blvd, Queens, NY", "Kew & Willow Books")),
    ("astoria food pantry", (40.76610, -73.91358, "Astoria", "25-82 Steinway St, Queens, NY", "Astoria Food Pantry")),
    ("cobblestones pub", (40.71498, -73.83274, "Forest Hills", "117-18 Queens Blvd, Queens, NY", "Cobblestones Pub")),
    ("pete's grill", (40.74360, -73.92557, "Sunnyside", "39-14 Queens Blvd, Queens, NY", "Pete's Grill")),
    ("the queensboro", (40.7556, -73.8869, "Jackson Heights", "80-02 Northern Blvd, Queens, NY", "The Queensboro")),
    ("bratwurst und bier", (40.76103, -73.90942, "Astoria", "47-02 30th Ave, Queens, NY", "Max Bratwurst und Bier")),
    ("queens college", (40.7367, -73.8202, "Flushing", "65-30 Kissena Blvd, Queens, NY", "Tech Incubator at Queens College")),
    ("tv eye", (40.69792, -73.90533, "Ridgewood", "1647 Weirfield St, Queens, NY", "TV Eye")),
    ("trans-pecos", (40.6974, -73.9059, "Ridgewood", "915 Wyckoff Ave, Queens, NY", "Trans-Pecos")),
    ("nowadays", (40.6928, -73.9015, "Ridgewood", "56-06 Cooper Ave, Queens, NY", "Nowadays")),
    ("h0l0", (40.6942, -73.9023, "Ridgewood", "1090 Wyckoff Ave, Queens, NY", "H0L0")),
    ("bar freda", (40.70159, -73.90519, "Ridgewood", "801 Seneca Ave, Queens, NY", "Bar Freda")),
    ("windjammer", (40.70907, -73.90705, "Ridgewood", "552 Grandview Ave, Queens, NY", "The Windjammer")),
    ("gottscheer", (40.70687, -73.90550, "Ridgewood", "657 Fairview Ave, Queens, NY", "Gottscheer Hall")),
    ("topos", (40.7035, -73.9042, "Ridgewood", "788 Woodward Ave, Queens, NY", "Topos Bookstore Cafe")),
    ("qed", (40.77556, -73.91494, "Astoria", "27-16 23rd Ave, Queens, NY", "Q.E.D. Astoria")),
    ("q.e.d.", (40.77556, -73.91494, "Astoria", "27-16 23rd Ave, Queens, NY", "Q.E.D. Astoria")),
    ("grove 34", (40.7611, -73.9226, "Astoria", "31-83 34th St, Queens, NY", "Grove 34")),
    ("bohemian hall", (40.7728, -73.9157, "Astoria", "29-19 24th Ave, Queens, NY", "Bohemian Hall & Beer Garden")),
    ("singlecut", (40.7782, -73.9022, "Astoria", "19-33 37th St, Queens, NY", "SingleCut Beersmiths QNS")),
    ("albatross", (40.7705, -73.9115, "Astoria", "36-19 24th Ave, Queens, NY", "Albatross Bar")),
    ("sek'end sun", (40.7618, -73.9235, "Astoria", "32-11 Broadway, Queens, NY", "Sek'end Sun")),
    ("madam marie", (40.76038, -73.92151, "Astoria", "35-15 Broadway, Queens, NY", "Madam Marie's")),
    ("heart of gold", (40.76167, -73.91832, "Astoria", "37-14 31st Ave, Queens, NY", "Heart of Gold")),
    ("sweet afton", (40.76537, -73.91901, "Astoria", "30-09 34th St, Queens, NY", "Sweet Afton")),
    ("wolfhound", (40.7634, -73.9152, "Astoria", "38-14 30th Ave, Queens, NY", "The Wolfhound")),
    ("31st avenue open street", (40.7635, -73.9206, "Astoria", "31st Ave & 34th St, Queens, NY", "31st Avenue Open Street")),
    ("last word", (40.77532, -73.91003, "Astoria", "31-30 Ditmars Blvd, Queens, NY", "The Last Word")),
    ("the ditty", (40.77491, -73.90853, "Astoria", "35-03 Ditmars Blvd, Queens, NY", "The Ditty")),
    ("judy & punch", (40.7655, -73.9188, "Astoria", "34-08 30th Ave, Queens, NY", "Judy & Punch")),
    ("hunters point", (40.7418, -73.9587, "Long Island City", "50th Ave & Center Blvd, Queens, NY", "Hunters Point South Park")),
    ("gantry plaza", (40.7455, -73.9587, "Long Island City", "4-09 47th Rd, Queens, NY", "Gantry Plaza State Park")),
    ("moma ps1", (40.7456, -73.9472, "Long Island City", "22-25 Jackson Ave, Queens, NY", "MoMA PS1")),
    ("culture lab", (40.7476, -73.9541, "Long Island City", "5-25 46th Ave, Queens, NY", "Culture Lab LIC")),
    ("fifth hammer", (40.74643, -73.95156, "Long Island City", "10-28 46th Ave, Queens, NY", "Fifth Hammer Brewing Co.")),
    ("focal point", (40.7501, -73.9482, "Long Island City", "43-50 12th St, Queens, NY", "Focal Point Beer Co.")),
    ("rockaway brewing", (40.7471, -73.9548, "Long Island City", "46-01 5th St, Queens, NY", "Rockaway Brewing Co.")),
    ("moving image", (40.7563, -73.9239, "Astoria", "36-01 35th Ave, Queens, NY", "Museum of the Moving Image")),
    ("socrates sculpture", (40.7686, -73.9360, "Long Island City", "32-01 Vernon Blvd, Queens, NY", "Socrates Sculpture Park")),
    ("alewife", (40.74695, -73.92524, "Sunnyside", "41-11 39th St, Queens, NY", "Alewife Brewing")),
    ("sanger hall", (40.7459, -73.9154, "Sunnyside", "48-20 Skillman Ave, Queens, NY", "Sanger Hall")),
    ("the skillman", (40.7463, -73.9185, "Sunnyside", "45-20 Skillman Ave, Queens, NY", "The Skillman")),
    ("donovan's pub", (40.74516, -73.90694, "Woodside", "57-24 Roosevelt Ave, Queens, NY", "Donovan's Pub")),
    ("terraza 7", (40.7476, -73.8818, "Elmhurst / Jackson Heights", "40-19 Gleane St, Queens, NY", "Terraza 7")),
    ("terrasa 7", (40.7476, -73.8818, "Elmhurst / Jackson Heights", "40-19 Gleane St, Queens, NY", "Terraza 7")),
    ("34th avenue open street", (40.7536, -73.8888, "Jackson Heights", "34th Ave & 78th St, Queens, NY", "34th Avenue Open Street")),
    ("diversity plaza", (40.7472, -73.8914, "Jackson Heights", "37th Rd & 74th St, Queens, NY", "Diversity Plaza")),
    ("world's borough", (40.75257, -73.89350, "Jackson Heights", "34-06 73rd St, Queens, NY", "The World's Borough Bookshop")),
    ("flushing town hall", (40.76388, -73.83007, "Flushing", "137-35 Northern Blvd, Queens, NY", "Flushing Town Hall")),
    ("queens museum", (40.7458, -73.8467, "Flushing Meadows", "New York City Building, Flushing Meadows Corona Park, Queens, NY", "Queens Museum")),
    ("queens theatre", (40.7443, -73.8444, "Flushing Meadows", "14 United Nations Ave S, Flushing Meadows Corona Park, Queens, NY", "Queens Theatre")),
    ("queens botanical", (40.7510, -73.8290, "Flushing", "43-50 Main St, Queens, NY", "Queens Botanical Garden")),
    ("queens county farm", (40.7478, -73.7244, "Floral Park / Glen Oaks", "73-50 Little Neck Pkwy, Queens, NY", "Queens County Farm Museum")),
    ("queens farm", (40.7478, -73.7244, "Floral Park / Glen Oaks", "73-50 Little Neck Pkwy, Queens, NY", "Queens County Farm Museum")),
    ("louis armstrong", (40.75458, -73.86155, "Corona", "34-56 107th St, Queens, NY", "Louis Armstrong House Museum")),
    ("kupferberg", (40.73619, -73.81616, "Flushing / Kew Gardens Hills", "65-30 Kissena Blvd, Queens, NY", "Kupferberg Center for the Arts")),
    ("jamaica center for arts", (40.7037, -73.7984, "Jamaica", "161-04 Jamaica Ave, Queens, NY", "Jamaica Center for Arts & Learning (JCAL)")),
    ("jcal", (40.7037, -73.7984, "Jamaica", "161-04 Jamaica Ave, Queens, NY", "Jamaica Center for Arts & Learning (JCAL)")),
    ("forest hills stadium", (40.7202, -73.8447, "Forest Hills", "1 Tennis Pl, Queens, NY", "Forest Hills Stadium")),
    ("citi field", (40.75701, -73.84464, "Flushing", "41 Seaver Way, Queens, NY", "Citi Field")),
    ("noguchi museum", (40.76681, -73.93809, "Long Island City / Astoria", "9-01 33rd Rd, Queens, NY", "The Noguchi Museum")),
    ("queens night market", (40.7476, -73.8519, "Flushing Meadows", "47-01 111th St, Queens, NY", "Queens Night Market")),
    ("hall of science", (40.7476, -73.8519, "Flushing Meadows", "47-01 111th St, Queens, NY", "New York Hall of Science")),
    ("rockaway beach boardwalk", (40.5835, -73.8185, "Rockaway Beach", "Beach 97th St & Shore Front Pkwy, Queens, NY", "Rockaway Beach Boardwalk")),

    # Bronx & Staten Island Rules
    ("yankee stadium", (40.8296, -73.9262, "South Bronx", "1 E 161st St, Bronx, NY", "Yankee Stadium")),
    ("lehman center", (40.87461, -73.89284, "Bedford Park", "250 Bedford Park Blvd W, Bronx, NY", "Lehman Center")),
    ("bronx zoo", (40.8506, -73.8770, "Bronx Park", "2300 Southern Blvd, Bronx, NY", "Bronx Zoo")),
    ("nybg", (40.8624, -73.8778, "Bronx Park", "2900 Southern Blvd, Bronx, NY", "New York Botanical Garden")),
    ("botanical garden", (40.8624, -73.8778, "Bronx Park", "2900 Southern Blvd, Bronx, NY", "New York Botanical Garden")),
    ("wave hill", (40.89889, -73.91244, "Riverdale", "4900 Independence Ave, Bronx, NY", "Wave Hill")),
    ("st. george theatre", (40.6424, -74.0772, "St. George", "35 Hyatt St, Staten Island, NY", "St. George Theatre")),
    ("snug harbor", (40.6438, -74.1018, "Livingston", "1000 Richmond Terrace, Staten Island, NY", "Snug Harbor")),
    ("conference house", (40.5034, -74.2531, "Tottenville", "298 Satterlee St, Staten Island, NY", "Conference House Park")),
    ("diwali at times square", (40.7589, -73.9851, "Times Square", "Broadway between 46th & 48th St, New York, NY", "Times Square (46th-48th St)")),
    ("galway hooker", (40.7347, -74.0016, "West Village", "133 7th Ave S, New York, NY", "Downtown Galway Hooker")),
    ("cellar dog", (40.7336, -74.0036, "West Village", "75 Christopher St, New York, NY", "Cellar Dog")),
    ("royal palms", (40.6788, -73.9875, "Gowanus", "514 Union St, Brooklyn, NY", "Royal Palms Shuffleboard Club")),
    ("barcade brooklyn", (40.7121, -73.9511, "Williamsburg", "388 Union Ave, Brooklyn, NY", "Barcade Brooklyn")),
    ("barcade chelsea", (40.74426, -73.99450, "Chelsea", "148 W 24th St, New York, NY", "Barcade Chelsea")),
    ("jackbar", (40.71183, -73.95718, "Williamsburg", "143 Havemeyer St, Brooklyn, NY", "Jackbar")),
    ("sunshine laundromat", (40.7294, -73.9538, "Greenpoint", "860 Manhattan Ave, Brooklyn, NY", "Sunshine Laundromat & Pinball")),
    ("break bar", (40.7615, -73.9242, "Astoria", "32-04 Broadway, Queens, NY", "Break Bar & Billiards")),
    ("pig beach", (40.75508, -73.92511, "Astoria", "35-37 36th St, Queens, NY", "Pig Beach BBQ Queens")),
    ("chilo's", (40.68837, -73.95690, "Bed-Stuy", "323 Franklin Ave, Brooklyn, NY", "Chilo's")),
    ("juilliard", (40.7737, -73.9832, "Lincoln Square", "60 Lincoln Center Plaza, New York, NY", "The Juilliard School")),
    ("gramercy theatre", (40.7397, -73.9845, "Gramercy", "127 E 23rd St, New York, NY", "Gramercy Theatre")),
    ("the gramercy theatre", (40.7397, -73.9845, "Gramercy", "127 E 23rd St, New York, NY", "Gramercy Theatre")),
    ("nublu 151", (40.72566, -73.97803, "Alphabet City", "151 Ave C, New York, NY", "Nublu 151")),
    ("union square greenmarket", (40.7359, -73.9911, "Union Square", "Union Square W & E 17th St, New York, NY", "Union Square Greenmarket")),
    ("columbia university greenmarket", (40.8075, -73.9626, "Morningside Heights", "Broadway & W 116th St, New York, NY", "Columbia University Greenmarket")),
    ("brooklyn borough hall greenmarket", (40.6928, -73.9903, "Downtown Brooklyn", "Court St & Montague St, Brooklyn, NY", "Brooklyn Borough Hall Greenmarket")),
    ("borough hall greenmarket", (40.6928, -73.9903, "Downtown Brooklyn", "Court St & Montague St, Brooklyn, NY", "Brooklyn Borough Hall Greenmarket")),
    ("brooklyn flea", (40.70271, -73.98805, "DUMBO", "80 Pearl St, Brooklyn, NY", "Brooklyn Flea")),
    ("smorgasburg", (40.72153, -73.96090, "Williamsburg", "90 Kent Ave, Brooklyn, NY", "Smorgasburg Williamsburg")),
    ("smorgasburg nyc", (40.72153, -73.96090, "Williamsburg", "90 Kent Ave, Brooklyn, NY", "Smorgasburg Williamsburg")),
    ("smorgasburg williamsburg", (40.72153, -73.96090, "Williamsburg", "90 Kent Ave, Brooklyn, NY", "Smorgasburg Williamsburg")),
    ("smorgasburg prospect park", (40.6602, -73.9689, "Prospect Park", "Breeze Hill, Brooklyn, NY", "Smorgasburg Prospect Park")),
    ("north brooklyn runners", (40.7209, -73.9515, "Williamsburg", "McCarren Park Track, Brooklyn, NY", "North Brooklyn Runners")),
    ("woodside-sunnyside runners", (40.7445, -73.9065, "Woodside", "Windmuller Park, 52-40 39th Dr, Queens, NY", "Woodside-Sunnyside Runners")),
    ("woodside sunnyside runners", (40.7445, -73.9065, "Woodside", "Windmuller Park, 52-40 39th Dr, Queens, NY", "Woodside-Sunnyside Runners")),
    ("lou lodati", (40.7473, -73.9216, "Sunnyside", "41-15 Skillman Ave, Sunnyside, NY", "Lou Lodati Park")),
    ("lou lodati park", (40.7473, -73.9216, "Sunnyside", "41-15 Skillman Ave, Sunnyside, NY", "Lou Lodati Park")),
    ("queens distance runners", (40.7490, -73.8465, "Flushing Meadows", "Flushing Meadows Corona Park, Queens, NY", "Queens Distance Runners")),
    ("crown heights run club", (40.6738, -73.9701, "Crown Heights", "Grand Army Plaza, Brooklyn, NY", "Crown Heights Run Club")),
    ("hellgate road runners", (40.7785, -73.9238, "Astoria", "Astoria Park Track, Astoria, NY", "Hellgate Road Runners")),
    ("lost battalion hall", (40.7318, -73.8655, "Rego Park", "93-29 Queens Blvd, Rego Park, NY", "Lost Battalion Hall Recreation Center")),
    ("cassette", (40.7026, -73.9012, "Ridgewood", "68-38 Forest Ave, Ridgewood, NY", "Cassette")),
    ("ifc center", (40.73123, -74.00167, "Greenwich Village", "323 6th Ave, New York, NY", "IFC Center")),
    ("chelsea recreation center", (40.74831, -74.00222, "Chelsea", "430 W 25th St, New York, NY", "Chelsea Recreation Center")),
    ("city girls who walk", (40.7690, -73.9740, "Central Park", "Central Park South, New York, NY", "City Girls Who Walk NYC")),
    ("chinatown runners", (40.7145, -73.9996, "Chinatown", "Columbus Park, New York, NY", "Chinatown Runners")),
    ("williamsbridge oval", (40.8778, -73.8777, "Norwood", "3225 Reservoir Oval E, Bronx, NY", "Williamsbridge Oval")),
    ("bowne park", (40.7694, -73.8093, "Flushing", "29th Ave & 155th St, Flushing, NY", "Bowne Park")),
    ("thomas jefferson park", (40.7925, -73.9378, "East Harlem", "2180 1st Ave, New York, NY", "Thomas Jefferson Park")),
    ("harlem swing dance", (40.8123, -73.9398, "Harlem", "34 W 134th St, New York, NY", "Harlem Swing Dance Society")),
    ("this week in swing", (40.7495, -73.9905, "Midtown", "New York, NY", "This Week in Swing NYC")),
    ("ubs arena", (40.7230, -73.7262, "Elmont", "2400 Hempstead Turnpike, Elmont, NY", "UBS Arena")),
    ("the capitol theatre", (41.0014, -73.6644, "Port Chester", "149 Westchester Ave, Port Chester, NY", "The Capitol Theatre")),
    ("capitol theatre", (41.0014, -73.6644, "Port Chester", "149 Westchester Ave, Port Chester, NY", "The Capitol Theatre")),
    ("starland ballroom", (40.4461, -74.3414, "Sayreville", "570 Jernee Mill Rd, Sayreville, NJ", "Starland Ballroom")),
    ("tarrytown music hall", (41.0768, -73.8584, "Tarrytown", "13 Main St, Tarrytown, NY", "Tarrytown Music Hall")),
    ("garcia's at the cap", (41.0014, -73.6644, "Port Chester", "149 Westchester Ave, Port Chester, NY", "Garcia's at The Capitol Theatre")),
    ("daryl's house", (41.5173, -73.5786, "Pawling", "130 NY-22, Pawling, NY", "Daryl's House")),
    ("bethel woods", (41.7001, -74.8812, "Bethel", "200 Hurd Rd, Bethel, NY", "Bethel Woods Center for the Arts")),
    ("pacha nyc", (40.7106, -73.9262, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY 11237", "Pacha New York")),
    ("pacha", (40.7106, -73.9262, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY 11237", "Pacha New York")),
    ("the arches", (40.71304, -74.00346, "Civic Center", "1 Centre St, New York, NY", "The Arches")),
    ("st. patrick's cathedral", (40.7585, -73.9760, "Midtown", "5th Ave & E 50th St, New York, NY", "St. Patrick's Cathedral")),
    ("loreley beer garden", (40.72125, -73.99286, "Lower East Side", "7 Rivington St, New York, NY", "Loreley Beer Garden")),
    ("rolf's german restaurant", (40.7376, -73.9837, "Gramercy", "281 3rd Ave, New York, NY", "Rolf's German Restaurant")),
    ("brooklyn storehouse", (40.69857, -73.97115, "Brooklyn Navy Yard", "141 Flushing Ave, Brooklyn, NY", "Brooklyn Storehouse")),
    ("avant gardner", (40.7104, -73.9262, "East Williamsburg", "140 Stewart Ave, Brooklyn, NY", "Avant Gardner")),
]

# Coordinate bounding box for valid NYC Metro area & Tri-State events
MIN_LAT, MAX_LAT = 40.35, 41.85
MIN_LNG, MAX_LNG = -75.05, -73.50


_BOROUGH_WORDS = (
    ("brooklyn", ("brooklyn", "williamsburg", "bushwick", "greenpoint", "park slope", "dumbo", "crown heights",
                  "bed-stuy", "bedford-stuyvesant", "gowanus", "red hook", "flatbush", "bay ridge", "sunset park",
                  "coney island", "fort greene", "clinton hill", "prospect heights", "carroll gardens", "cobble hill")),
    ("queens", ("queens", "astoria", "flushing", "long island city", "jackson heights", "ridgewood", "forest hills",
                "elmhurst", "sunnyside", "woodside", "corona", "bayside", "jamaica", "rockaway", "kew gardens")),
    ("bronx", ("bronx", "riverdale", "fordham", "mott haven", "city island", "pelham")),
    ("staten_island", ("staten island", "st. george", "tompkinsville", "stapleton")),
    ("manhattan", ("manhattan", "harlem", "east village", "west village", "greenwich village", "soho", "tribeca",
                   "chelsea", "midtown", "lower east side", "upper west side", "upper east side", "times square",
                   "hell's kitchen", "financial district", "inwood", "washington heights")),
)


_NEEDLE_RES = None
_MANY_PLACES_RE = re.compile(r"^\s*meetup group:|\bbid\b|city parks foundation|\bgbh parties\b", re.I)
_STREET_NAME_RE = re.compile(r"\d{1,5}(?:-\d+)?\s+(?:[\w.']+\s+){0,3}(?:st|street|ave|avenue|blvd|boulevard|rd|road|pl|place|broadway)\.?$", re.I)


def _needle_pin(name, source=""):
    """The VENUE_RULES entry for a venue name: needles match whole words only ("the stand" is not
    "The Standard Biergarten", "os nyc" is not "Active Studios NYC"), and the longest matching
    needle wins ("united palace" over "palace theatre", "nitehawk prospect park" over "nitehawk")."""
    global _NEEDLE_RES
    if _NEEDLE_RES is None:
        _NEEDLE_RES = [(re.compile(r"(?<![\w])" + re.escape(n) + r"(?![\w])"), n, pin) for n, pin in VENUE_RULES]
    # The venue's own name first, then with the source's: a feed named for its venue ("Nitehawk Prospect
    # Park") places an event that only says "Theater 1". A Meetup group's feed is named for its URL slug,
    # which describes the group, not where it meets ("brooklyn-bulldog-poker-club-near-barclays-center").
    # Neither does a feed that covers many places ("City Parks Foundation (SummerStage, ...)" lists Brookville Park;
    # "GBH Parties (TV Eye, DROM)" lists a party at Dimes).
    targets = (name, f"{name} {source}") if source and not _MANY_PLACES_RE.search(source) else (name,)
    street = _STREET_NAME_RE.match(name)  # "2465 atlantic ave" is one address, not the needle's stretch of the avenue
    for target in targets:
        best = None
        for rx, needle, pin in _NEEDLE_RES:
            if street and not re.search(r"\d", needle):
                continue
            if (best is None or len(needle) > len(best[0])) and rx.search(target):
                best = (needle, pin)
        if best:
            return best
    return None


def _named_borough(text):
    t = f" {text} "
    for borough, words in _BOROUGH_WORDS:
        if any(re.search(r"\b" + re.escape(w) + r"\b", t) for w in words):
            return borough
    return None


def _load_venue_pins(verified=False):
    """Name-only venues pinned by scripts/geocode_venues.py (NYC GeoSearch / OpenStreetMap, name-checked), or the ones
    scripts/verify_venues.py checked against public registers."""
    import json
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "venue_pins.json"), encoding="utf-8") as f:
            pins = json.load(f).get("pins") or {}
    except (OSError, ValueError):
        return {}
    out = {}
    for key, p in pins.items():
        if (p.get("source") == "verified") != verified:
            continue
        try:
            address = re.sub(r"^(\d[\d-]*),\s+", r"\1 ", p.get("address") or "")  # OpenStreetMap: "34, West 37th Street"
            out[key] = (float(p["lat"]), float(p["lng"]), p.get("neighborhood") or "", address, p.get("name") or key)
        except (KeyError, TypeError, ValueError):
            continue
    return out


VENUE_PINS = _load_venue_pins()
# {name before any "(...)": pin}. These place a listing on the map; they don't name venues or make venue pages.
VERIFIED_PINS = _load_venue_pins(verified=True)

# One place listed under two names in the tables above (or in venue_pins.json) used to get two venue pages: an exact
# match took one name and a needle or another spelling took the other. {other name: the name the place keeps}. Every
# pin under the other name becomes the kept name's pin, so all spellings land on one page, and _redirects sends the
# old page's address to the kept one (both checked in tests/test_duplicate_venues.py).
# Only the same place under another spelling belongs here: a venue's separately named rooms (Carnegie Hall's
# Stern Auditorium, The PIT Loft), other branches and neighbors in the same building stay apart.
SAME_VENUE = {
    "Union Hall": "Union Hall Brooklyn",
    "Littlefield": "Littlefield Brooklyn",
    "Elsewhere": "Elsewhere Brooklyn",
    "TV Eye": "TV Eye Ridgewood",
    "Eden NYC": "Eden",
    "Kings Theatre": "Kings Theatre Flatbush",
    "P&T Knitwear Books & Podcasts": "P&T Knitwear",
    "Mehanata Bar": "Mehanata",
    "The Mercury Lounge": "Mercury Lounge",
    "The Apollo Theater": "Apollo Theater",
    "McNally Jackson": "McNally Jackson Books",
    "Public Records": "Public Records Gowanus",
    "Pioneer Works": "Pioneer Works Red Hook",
    "Good Room": "Good Room Greenpoint",
    "Snug Harbor": "Snug Harbor Cultural Center",
    "The Uncommons": "The Uncommons Board Game Cafe",
    "Bluestockings": "Bluestockings Cooperative",
    "Talea Beer Co (Williamsburg)": "Talea Beer Co",
    "Prospect Park Board Gaming": "Prospect Park Board Gaming Club",
    "OS NYC": "OS NYC (Gaming & Smash)",
    "Midtown Swings (Danznik)": "Danznik Studios (Midtown Swings)",
    "Wonderville (Smashville)": "Wonderville",
    "Brooklyn Pacha": "Pacha New York",
    "The Woodshop": "The Wood Shop",
    "The House On Locust": "The House",
    "High Bar NYC": "High Bar New York",
    "Central Park (King Jagiello)": "King Jagiello Monument (Central Park)",
}


def _join_same_venues():
    kept = {}
    for pin in [*VENUE_COORDINATES.values(), *(p for _n, p in VENUE_RULES), *VENUE_PINS.values()]:
        kept.setdefault(pin[4], pin)

    def one(pin):
        return kept[SAME_VENUE[pin[4]]] if pin[4] in SAME_VENUE else pin

    for table in (VENUE_COORDINATES, VENUE_PINS):
        for key, pin in table.items():
            table[key] = one(pin)
    VENUE_RULES[:] = [(needle, one(pin)) for needle, pin in VENUE_RULES]


_join_same_venues()


def known_pin(name):
    """(lat, lng) of a venue in the hand-entered tables, however a feed writes its name, else None."""
    low = (name or "").strip().lower()
    if not low:
        return None
    hit = _curated(low) or next((pin for needle, pin in VENUE_RULES if re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", low)), None)
    return tuple(hit[:2]) if hit else None


def _curated(v_lower, address=""):
    """`address` is the listing's own: "The Strand" at 450 Columbus Avenue is not the Strand on Broadway."""
    hit = _curated_exact(v_lower)
    if not hit and v_lower.startswith("the ") and not nyc_geo.extract_address(f"{v_lower} {address or ''}"):
        hit = _curated_exact(v_lower[4:])
    return hit


def _curated_exact(v_lower):
    norm_v = re.sub(r"[^\w\s]", "", v_lower).strip()
    hit = VENUE_COORDINATES.get(v_lower) or VENUE_COORDINATES.get(norm_v) or VENUE_PINS.get(v_lower)
    if hit or "(" not in v_lower:
        return hit
    name = v_lower.split("(")[0].strip()  # "DROM (New York)", "The Keep (Bushwick)"
    return VENUE_COORDINATES.get(name) or VENUE_COORDINATES.get(re.sub(r"[^\w\s]", "", name).strip())


# Addresses a feed still gives for a venue that isn't there: it moved, or the feed matched another place's name.
# (start of the venue's name, house number)
STALE_ADDRESSES = (("pacha", "618"), ("saint vitus", "1120"), ("signal", "260"), ("city winery", "155"),
                   ("radio city music hall", "438"), ("joe's pub", "672"), ("brooklyn pacha", "618"),
                   ("queens museum", "33"), ("queens museum", "11101"),
                   ("westside theatre", "252"), ("salt marsh nature center", "3301"), ("matriarch", "511"), ("the matriarch", "511"))
OWN_ADDRESS_KM = 0.3


def _house_number(text):
    m = nyc_geo._ADDR_RE.search(text or "")
    return m.group(1).replace("-", "") if m else None


def stale_address(venue_low, address):
    """True for an address in STALE_ADDRESSES: the venue's own pin is right and the listing's isn't."""
    house = _house_number(address)
    return bool(house) and any(venue_low.startswith(name) and house == number for name, number in STALE_ADDRESSES)


def at_another_branch(event, curated):
    """True when the listing gives a street address of its own, away from the pin we keep for that name: "Hex & Company
    (Union Square)", 801 Broadway, is not the Hex & Company uptown, nor every "New York Public Library" the one on 5th Ave."""
    address = event.get("address") or ""
    house = _house_number(address)
    if not curated or not house or house == _house_number(curated[3]) or not nyc_geo.extract_address(address):
        return False
    try:
        lat, lng = float(event.get("lat")), float(event.get("lng"))
    except (TypeError, ValueError):
        return False
    return nyc_geo.borough_at(lat, lng) is not None and not nyc_geo.is_placeholder(lat, lng) \
        and _km(lat, lng, curated[0], curated[1]) > OWN_ADDRESS_KM


def _verified(v_lower):
    name = re.sub(r"\s+", " ", v_lower.split("(")[0]).strip(" ,-–|")
    return VERIFIED_PINS.get(name) or VERIFIED_PINS.get(name.replace("’", "'"))


def _zip_borough(text):
    """Borough of the first NYC ZIP code in text, else None."""
    m = re.search(r"\b(1\d{4})\b", text or "")
    if not m:
        return None
    z = int(m.group(1))
    if 10001 <= z <= 10282:
        return "manhattan"
    if 10301 <= z <= 10314:
        return "staten_island"
    if 10451 <= z <= 10475:
        return "bronx"
    if 11201 <= z <= 11256:
        return "brooklyn"
    if z in (11004, 11005) or 11101 <= z <= 11120 or 11351 <= z <= 11499 or 11690 <= z <= 11697:
        return "queens"  # 115xx is Nassau County
    return None


_TICKET_TOWN_RE = re.compile(r"ticketmaster\.com/(?:[^/]*?-)?((?:[a-z]+-){1,2})(new-york|new-jersey|connecticut)-\d\d-\d\d-\d{4}/")

_TOWN_FIRST_WORDS = frozenset("port red atlantic east west north south new white jersey asbury glen great mount fort union long".split())


def ticket_town(url):
    """"Huntington, NY" from a Ticketmaster link that names a town outside the city, else ""."""
    m = _TICKET_TOWN_RE.search((url or "").lower())
    if not m:
        return ""
    state = {"new-york": "NY", "new-jersey": "NJ", "connecticut": "CT"}[m.group(2)]
    words = m.group(1).strip("-").split("-")
    last, both = words[-1], " ".join(words)   # "tour-huntington" has a word of the title, "port-chester" is all town
    if last == "city" and words[0] == "island" or not all(nyc_geo.outside_nyc_text(f"{t}, {state.lower()}") for t in (last, both)):
        return ""   # Long Island City, Staten Island, Brooklyn
    return f"{(both if words[0] in _TOWN_FIRST_WORDS else last).title()}, {state}"


def resolve_event_geo(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Resolve latitude, longitude, neighborhood, and venue name for an event.

    Prioritizes:
    1. Exact curated venue match (hand-checked pins; feeds often send a district centroid)
    2. The event's own coordinates (from the feed, or geocoded from its street address),
       unless they are a "New York, NY" placeholder
    3. Needle match on the venue's *name* (not its address), skipped for venues outside the
       city or when the venue text names a different borough than the needle's pin
    """
    venue_raw = (event.get("venue") or "").strip()
    source_raw = (event.get("_source_venue") or "").strip()

    # Discard non-physical venues
    v_lower = venue_raw.lower()
    if not v_lower or v_lower in ("zoom", "online", "virtual", "online event", "tba", "various") \
            or re.match(r"(online|virtual|zoom)\b", v_lower):
        return None

    if stale_address(v_lower, event.get("address")):
        event = dict(event, address="", lat=None, lng=None, latitude=None, longitude=None)

    # 1. Exact curated match, unless the event's own ZIP is in another borough: one "Alamo Drafthouse"
    # pin (Downtown Brooklyn) must not take "Alamo Drafthouse (Lower Manhattan)", 28 Liberty St 10005.
    curated = _curated(v_lower, event.get("address"))
    checked = None if curated else _verified(v_lower)
    if checked:
        ours = _needle_pin(v_lower.split("(")[0].strip() or v_lower)
        if ours and _km(ours[1][0], ours[1][1], checked[0], checked[1]) <= OWN_ADDRESS_KM:
            curated, checked = ours[1], None  # the same place, under the name we give it
    curated = curated or checked
    if curated:
        zb = _zip_borough(f"{v_lower} {event.get('address') or ''}")
        if zb and nyc_geo.borough_at(curated[0], curated[1]) not in (None, zb):
            curated = None
    if curated and "(" in v_lower:  # "Flop House Comedy (East Village)" is not the Williamsburg room
        said = _named_borough(v_lower[v_lower.index("("):])
        if said and not nyc_geo.near_borough(curated[0], curated[1], said):
            curated = None
    if at_another_branch(event, curated):
        curated = None
    if curated:
        lat, lng, neigh, addr, cname = curated
        if checked:
            cname, addr = venue_raw, event.get("address") or addr
        return {"lat": lat, "lng": lng, "venue": cname, "neighborhood": event.get("neighborhood") or neigh,
                "address": addr}

    # 2. The event's own coordinates
    lat = event.get("lat") or event.get("latitude")
    lng = event.get("lng") or event.get("lon") or event.get("longitude")
    if lat is not None and lng is not None and not nyc_geo.is_placeholder(lat, lng):
        try:
            flat, flng = float(lat), float(lng)
            if MIN_LAT <= flat <= MAX_LAT and MIN_LNG <= flng <= MAX_LNG:
                return {
                    "lat": round(flat, 5),
                    "lng": round(flng, 5),
                    "venue": venue_raw or source_raw,
                    "neighborhood": event.get("neighborhood") or "",
                    "address": event.get("address") or "",
                }
        except (ValueError, TypeError):
            pass

    # 3. Needle rules on the venue name (the part before any "(address)")
    text = f"{v_lower} {(event.get('address') or '').lower()}"
    if nyc_geo.outside_nyc_text(text):
        return None
    name_part = v_lower.split("(")[0].strip() or v_lower
    named = _named_borough(text)
    # The venue's own name, then a park by that name, and only then the feed's name
    hit = _needle_pin(name_part)
    park = None if hit else nyc_geo.park_pin(name_part, text)
    if not hit and not park:
        hit = _needle_pin(name_part, source_raw.lower())
    if hit:
        needle, (lat, lng, neigh, addr, cname) = hit
        if named and nyc_geo.borough_at(lat, lng) not in (None, named):
            return None  # e.g. "Flushing Town Hall" must not take The Town Hall's Midtown pin
        return {"lat": lat, "lng": lng, "venue": cname, "neighborhood": neigh, "address": addr}

    # 4. A park named in the venue (official NYC Parks properties)
    if park:
        return {"lat": park[0], "lng": park[1], "venue": venue_raw, "neighborhood": "", "address": ""}

    return None


def _pin_of(event):
    """(canonical name, pin) when a curated pin or name needle would place this event, else None.
    Same order resolve_event_geo uses, without falling back to the event's own coordinates."""
    v_lower = (event.get("venue") or "").strip().lower().replace("’", "'")   # feeds write "Lou’s", the tables "Lou's"
    if not v_lower:
        return None
    hit = _curated(v_lower, event.get("address"))
    if not hit:
        text = f"{v_lower} {(event.get('address') or '').lower()}"
        if nyc_geo.outside_nyc_text(text):
            return None
        named = _named_borough(text)
        hit = (_needle_pin(v_lower.split('(')[0].strip() or v_lower, (event.get('_source_venue') or '').lower()) or (None, None))[1]
        if hit and named and nyc_geo.borough_at(hit[0], hit[1]) not in (None, named):
            return None
        checked = _verified(v_lower)
        if hit and checked and _km(hit[0], hit[1], checked[0], checked[1]) > OWN_ADDRESS_KM:
            return None  # "Snug Harbor Cultural Center and Botanical Garden" is not the New York Botanical Garden
    return (hit[4], hit) if hit else None


def _km(lat1, lng1, lat2, lng2):
    import math
    dy = (lat1 - lat2) * 111.0
    dx = (lng1 - lng2) * 111.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return (dx * dx + dy * dy) ** 0.5


_ORDINAL_WORDS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6",
                  "seventh": "7", "eighth": "8", "ninth": "9", "tenth": "10", "eleventh": "11", "twelfth": "12",
                  "saint": "st", "st.": "st"}


def _addr_parts(addr):
    """(house numbers it could mean, first street word) for comparing two addresses. "31-83" is
    a Queens number (3183) or a range starting at 31; both readings are kept."""
    m = nyc_geo._ADDR_RE.search(addr or "")
    if not m:
        return None
    street = " ".join(_ORDINAL_WORDS.get(w, w) for w in m.group(2).lower().split())
    key = nyc_geo._street_key(re.sub(r"^st\s+", "saint ", street))
    a, _, b = m.group(1).partition("-")
    return {int(a + b), int(a)}, (key[0] if key else "")


def _same_address(want, got):
    return want[1] == got[1] and any(abs(x - y) <= 40 for x in want[0] for y in got[0])


def _pin_disagreement(event, pin, min_km):
    """Why this listing's own location contradicts the pin, or None."""
    lat, lng, _neigh, pin_addr, _name = pin
    try:
        flat, flng = float(event.get("lat")), float(event.get("lng"))
    except (TypeError, ValueError):
        flat = flng = None
    if flat is not None and nyc_geo.in_nyc(flat, flng) and not nyc_geo.is_placeholder(flat, flng):
        km = _km(lat, lng, flat, flng)
        if km > min_km:
            return f"feed pin {km:.1f} km away ({flat:.4f}, {flng:.4f})"
    want = _addr_parts(pin_addr)
    got = _addr_parts(nyc_geo.extract_address(event.get("address") or "") or "")
    if want and got and not _same_address(want, got):
        return f"feed address {event.get('address')!r} vs pin {pin_addr!r}"
    named = _named_borough(f"{(event.get('address') or '').lower()} {(event.get('neighborhood') or '').lower()}")
    at = nyc_geo.borough_at(lat, lng)
    if named and at and named != at:
        return f"feed says {named.replace('_', ' ')}, pin is in {at.replace('_', ' ')}"
    return None


_FEED_FAMILIES = {"meetup", "luma", "allevents", "danceus", "eventbrite", "resident", "seatgeek", "ticketmaster", "dice.fm"}


def _source_family(source):
    """"Meetup: NYC Hikes" and "Meetup group …" are one feed for counting agreement."""
    base = re.split(r"[:(]", source or "", maxsplit=1)[0].strip()
    first = (base.split() or [""])[0]
    return first if first.lower() in _FEED_FAMILIES else (base or source)


def audit_venue_pins(results, min_km=1.2, min_sources=2):
    """Curated venue pins that the feeds' own coordinates or street addresses contradict.

    `results` is the scrape's list of {"venue": source, "events": [...]}. A pin is reported when
    listings from at least `min_sources` different feeds (all Meetup groups count as one) disagree with it, which is how the
    stale UCB pin (Hell's Kitchen, while every feed said 242 E 14th St) would have surfaced.
    Returns [{"venue", "pin", "address", "sources", "listings", "examples"}], most sources first."""
    found = {}
    for res in results:
        source = res.get("venue") or ""
        for e in res.get("events") or []:
            hit = _pin_of(e)
            if not hit:
                continue
            why = _pin_disagreement(e, hit[1], min_km)
            if not why:
                continue
            row = found.setdefault(hit[0], {"venue": hit[0], "pin": (hit[1][0], hit[1][1]), "address": hit[1][3],
                                            "sources": set(), "listings": 0, "examples": []})
            row["sources"].add(_source_family(source))
            row["listings"] += 1
            if len(row["examples"]) < 3:
                row["examples"].append({"source": source, "name": e.get("name"), "why": why})
    out = [dict(r, sources=sorted(r["sources"])) for r in found.values() if len(r["sources"]) >= min_sources]
    return sorted(out, key=lambda r: (-len(r["sources"]), -r["listings"], r["venue"]))
