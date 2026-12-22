"""The year-round visitor's guide on /things-to-do/: neighborhoods, museums, shows, cheap
tickets and passes, food, getting around, seasons, day trips and tips, with a table of contents.

The content is written for visitors and new residents. It names long-running places and programs
only, and anything with a price or a schedule says to check before going, since those change.
The renderer is shared with boston_events (visitor_guide.py there, with Boston content).

GUIDE: [section], where a section is {"id", "title", "intro", "parts": [part]} and a part is
{"title" (optional), "intro" (optional), "items": [(name, url or "", line)], "tips": [text],
 "table": (headers, rows)}. URLs starting with "../" are pages on this site.
"""
from html import escape

LAST_REVIEWED = "November 2026"


def _link(name, url):
    if not url:
        return escape(name)
    if url.startswith(".."):
        return f'<a href="{escape(url)}">{escape(name)}</a>'
    return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(name)}</a>'


def _part_html(part):
    out = []
    if part.get("title"):
        out.append(f'<h3>{escape(part["title"])}</h3>')
    if part.get("intro"):
        out.append(f'<p class="vg-intro">{escape(part["intro"])}</p>')
    if part.get("items"):
        lis = "".join(
            f'<li><strong>{_link(n, u)}</strong>' + (f'<span class="vg-line">{escape(line)}</span>' if line else "") + "</li>"
            for n, u, line in part["items"])
        out.append(f'<ul class="vg-list">{lis}</ul>')
    if part.get("table"):
        heads, rows = part["table"]
        th = "".join(f"<th>{escape(h)}</th>" for h in heads)
        # Table cells are written in this file (trusted), so they may carry a link.
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        out.append(f'<div class="vg-table-wrap"><table class="vg-table"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>')
    if part.get("tips"):
        out.append('<ul class="vg-tips">' + "".join(f"<li>{escape(t)}</li>" for t in part["tips"]) + "</ul>")
    return "".join(out)


def toc_html(guide, extra=()):
    """extra: (id, title) entries added after the guide's own sections (e.g. this week's picks)."""
    entries = [(s["id"], s["title"]) for s in guide] + list(extra)
    lis = "".join(f'<li><a href="#{escape(i)}">{escape(t)}</a></li>' for i, t in entries)
    return f'<nav class="vg-toc" aria-label="Contents"><h2>In this guide</h2><ol>{lis}</ol></nav>'


def sections_html(guide):
    return "".join(
        f'<section class="vg-section" id="{escape(s["id"])}"><h2>{escape(s["title"])}</h2>'
        + (f'<p class="vg-intro">{escape(s["intro"])}</p>' if s.get("intro") else "")
        + "".join(_part_html(p) for p in s["parts"]) + "</section>"
        for s in guide)


CSS = """
  .vg-toc { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; margin: 18px 0 26px; }
  .vg-toc h2 { font-size: 15px; margin: 0 0 8px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .vg-toc ol { margin: 0; padding-left: 20px; columns: 2 220px; column-gap: 28px; }
  .vg-toc li { margin: 3px 0; break-inside: avoid; }
  .vg-toc a { text-decoration: none; }
  .vg-toc a:hover { text-decoration: underline; }
  .vg-section { margin: 34px 0 0; scroll-margin-top: 80px; }
  .vg-section h2 { font-size: 24px; margin: 0 0 6px; }
  .vg-section h3 { font-size: 17px; margin: 22px 0 6px; }
  .vg-intro { color: var(--muted); margin: 0 0 10px; }
  .vg-list { list-style: none; margin: 0 0 12px; padding: 0; background: var(--card); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
  .vg-list li { padding: 10px 14px; border-top: 1px solid var(--border); }
  .vg-list li:first-child { border-top: 0; }
  .vg-list strong, .vg-list strong a { color: var(--fg); }
  .vg-list strong a { text-decoration: underline; text-decoration-color: var(--border); text-underline-offset: 3px; }
  .vg-line { display: block; color: var(--muted); font-size: 14.5px; margin-top: 2px; }
  .vg-tips { margin: 8px 0 12px; padding-left: 20px; }
  .vg-tips li { margin: 5px 0; }
  .vg-table-wrap { overflow-x: auto; margin: 0 0 12px; border: 1px solid var(--border); border-radius: 12px; }
  .vg-table { width: 100%; border-collapse: collapse; font-size: 14.5px; background: var(--card); }
  .vg-table th { text-align: left; font-size: 12.5px; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); padding: 10px 12px; border-bottom: 1px solid var(--border); }
  .vg-table td { padding: 10px 12px; border-top: 1px solid var(--border); vertical-align: top; }
  .vg-table td:first-child { font-weight: 650; white-space: nowrap; }
  .vg-reviewed { color: var(--muted); font-size: 13px; margin-top: 26px; }
  @media (max-width: 640px) { .vg-table td:first-child { white-space: normal; } .vg-toc ol { columns: 1; } }
"""


# --- Content ---

GUIDE = [
    {"id": "first-visit", "title": "If you only have a day or two",
     "intro": "New York is huge, so plan by area: pick one or two neighborhoods a day and walk them, "
              "and use the subway to jump between them.",
     "parts": [
         {"title": "Day one: Lower Manhattan & Brooklyn",
          "items": [
              ("Statue of Liberty & Ellis Island", "https://www.nps.gov/stli/",
               "Ferries leave from Battery Park. Book ahead, especially for pedestal or crown tickets, and allow half a day."),
              ("Or the free Staten Island Ferry", "https://www.siferry.com/",
               "A 25-minute ride past the Statue and the harbor, free, around the clock."),
              ("9/11 Memorial", "https://www.911memorial.org/", "The twin reflecting pools are free to visit; the museum below needs a ticket."),
              ("Walk the Brooklyn Bridge", "", "From City Hall to DUMBO in 30 to 40 minutes. Go early or near sunset to beat the crowds."),
              ("DUMBO & Brooklyn Bridge Park", "", "Pizza, the Manhattan Bridge framed down Washington Street, and the waterfront park."),
          ]},
         {"title": "Day two: Midtown & Central Park",
          "items": [
              ("Central Park", "https://www.centralparknyc.org/", "Enter at 59th Street and walk north past the Pond, the Mall, Bethesda Fountain and the Bow Bridge."),
              ("The Met or MoMA", "", "The Met is on the park at 82nd Street; MoMA is in Midtown on 53rd. Pick one per day."),
              ("Grand Central & the New York Public Library", "", "Both free: the main concourse's ceiling and the Rose Main Reading Room."),
              ("A Broadway show", "../theater/", "See Cheap tickets below for TKTS, lotteries and rush."),
          ]},
         {"title": "Or a day on the West Side",
          "items": [
              ("The High Line", "https://www.thehighline.org/", "A park on an old elevated rail line from Gansevoort Street to Hudson Yards."),
              ("Chelsea Market & Little Island", "", "Lunch in the food hall, then the park on tulip-shaped piers in the Hudson."),
              ("Greenwich Village", "", "Washington Square Park, jazz clubs and the West Village's crooked streets."),
          ]},
     ]},

    {"id": "getting-around", "title": "Getting around",
     "intro": "The subway runs 24 hours and is the fastest way around. You never need a car.",
     "parts": [
         {"items": [
             ("Subway & buses (OMNY)", "https://omny.info/",
              "Tap a contactless credit card, phone or watch at any turnstile or bus. After 12 paid rides in seven days, "
              "the rest of the week is free on the same card (the fare cap). MetroCards are being retired."),
             ("From JFK", "https://www.jfkairport.com/to-from-airport", "The AirTrain to Jamaica or Howard Beach, then the subway or the LIRR into the city."),
             ("From LaGuardia", "https://www.laguardiaairport.com/to-from-airport",
              "The Q70 LaGuardia Link bus to the subway at Jackson Heights and the LIRR at Woodside; or a taxi."),
             ("From Newark", "https://www.newarkairport.com/to-from-airport", "The AirTrain to Newark Airport station, then NJ Transit or Amtrak to Penn Station."),
             ("NYC Ferry", "https://www.ferry.nyc/", "Scenic routes along the East River to Brooklyn, Queens, Rockaway and Governors Island."),
             ("Citi Bike", "https://citibikenyc.com/", "Bike share across Manhattan, Brooklyn, Queens and the Bronx; day passes in the app."),
         ],
          "tips": ["Uptown means north, downtown means south. Check which way a train is going before you go through the turnstile.",
                   "Express trains skip stops; locals stop everywhere. The board on the platform tells you which is which.",
                   "Weekend and late-night service changes are common. Check the MTA app before you head out.",
                   "Driving into Manhattan below 60th Street adds a congestion toll, on top of very expensive parking."]},
     ]},

    {"id": "neighborhoods", "title": "Neighborhood by neighborhood",
     "intro": "What to see and where to eat in each part of town. Restaurants change: check hours before you go, "
              "and book ahead for dinner at popular places.",
     "parts": [
         {"title": "Lower Manhattan & the Financial District",
          "items": [
              ("Battery Park & the harbor", "", "Ferries to the Statue, the Staten Island Ferry terminal and views of the harbor."),
              ("Wall Street & the Charging Bull", "", "The Stock Exchange, Federal Hall and the Fearless Girl."),
              ("The Oculus & One World Observatory", "https://www.oneworldobservatory.com/", "The winged transit hub, and the observation deck on the 100th floor."),
              ("Eat: Fraunces Tavern", "https://www.frauncestavern.com/", "A colonial tavern where Washington said farewell to his officers, with a museum upstairs."),
          ]},
         {"title": "SoHo, Tribeca & Nolita",
          "items": [
              ("Cast-iron SoHo", "", "Cobblestones, cast-iron facades and the city's busiest shopping streets."),
              ("Eat: Prince Street Pizza", "", "Square pepperoni slices with the crispy cups; expect a line."),
              ("Eat: Balthazar", "https://www.balthazarny.com/", "The Parisian brasserie that has defined SoHo brunch since 1997."),
          ]},
         {"title": "Greenwich Village & the West Village",
          "items": [
              ("Washington Square Park", "", "The arch, the fountain, street musicians and chess players."),
              ("Jazz clubs", "../jazz/", "The Village Vanguard (since 1935), the Blue Note and Smalls, all within a few blocks."),
              ("Comedy Cellar", "../comedy/", "The famous MacDougal Street basement club; book ahead."),
              ("Eat: Joe's Pizza", "https://www.joespizzanyc.com/", "The classic New York slice on Carmine Street since 1975."),
          ]},
         {"title": "East Village & the Lower East Side",
          "items": [
              ("Tenement Museum", "https://www.tenement.org/", "Guided tours of restored immigrant apartments on Orchard Street."),
              ("Bars and music", "../music/", "Small rock clubs like the Bowery Ballroom and Mercury Lounge, and blocks of bars."),
              ("Eat: Katz's Delicatessen", "https://katzsdelicatessen.com/", "Pastrami on rye since 1888. Hold on to your ticket."),
              ("Eat: Russ & Daughters", "https://www.russanddaughters.com/", "Bagels with lox and smoked fish from an appetizing shop open since 1914."),
              ("Eat: Veselka", "https://www.veselka.com/", "Ukrainian pierogi and borscht on Second Avenue, since 1954."),
          ]},
         {"title": "Chinatown & Little Italy",
          "items": [
              ("Mott and Doyers Streets", "", "Bakeries, herbal shops and the crooked lane of Doyers Street."),
              ("Eat: Nom Wah Tea Parlor", "https://nomwah.com/", "Dim sum on Doyers Street since 1920."),
              ("Eat: Joe's Shanghai & Xi'an Famous Foods", "", "Soup dumplings, and hand-pulled cumin lamb noodles."),
          ]},
         {"title": "Chelsea & the Meatpacking District",
          "items": [
              ("The High Line", "https://www.thehighline.org/", "Start at Gansevoort Street; the Whitney Museum is at the bottom of the stairs."),
              ("Chelsea galleries", "", "Dozens of free contemporary art galleries between 20th and 27th Streets, west of Tenth Avenue."),
              ("Little Island", "https://littleisland.org/", "A free park on piers in the Hudson, with summer shows in its amphitheater."),
              ("Eat: Chelsea Market", "https://www.chelseamarket.com/", "A food hall in the old Nabisco factory: tacos, lobster, ramen and more."),
          ]},
         {"title": "Midtown & Times Square",
          "items": [
              ("Times Square & the Theater District", "../theater/", "See it once at night. Most Broadway theaters are on the side streets from 41st to 54th."),
              ("Rockefeller Center", "", "Top of the Rock's observation deck, the skating rink and the tree in December."),
              ("Grand Central Terminal", "", "The main concourse, the Whispering Gallery and the Campbell bar."),
              ("New York Public Library", "https://www.nypl.org/", "The Stephen A. Schwarzman Building on Fifth Avenue, with Bryant Park behind it."),
              ("Koreatown", "", "32nd Street for Korean barbecue and late-night karaoke."),
              ("Eat: The Halal Guys", "", "Chicken and rice from the cart at 53rd Street and Sixth Avenue that started a franchise."),
          ],
          "tips": ["Skip the chain restaurants in Times Square. Walk west to Ninth Avenue in Hell's Kitchen for better, cheaper food."]},
         {"title": "Upper West Side",
          "items": [
              ("American Museum of Natural History", "https://www.amnh.org/", "Dinosaurs, the blue whale and the planetarium."),
              ("Lincoln Center", "https://www.lincolncenter.org/", "The Met Opera, New York Philharmonic, New York City Ballet and free summer events on the plaza."),
              ("Eat: Zabar's, Barney Greengrass & Levain", "", "The gourmet grocery, smoked fish and bagels, and six-ounce cookies."),
          ]},
         {"title": "Upper East Side & Museum Mile",
          "items": [
              ("The Met", "https://www.metmuseum.org/", "The Egyptian Temple of Dendur, the European paintings and the summer roof garden."),
              ("Guggenheim, Neue Galerie & the Frick", "", "Frank Lloyd Wright's spiral, Klimt's Woman in Gold, and old masters in a Fifth Avenue mansion."),
              ("Carl Schurz Park", "", "A quiet East River promenade by Gracie Mansion."),
          ]},
         {"title": "Harlem",
          "items": [
              ("Apollo Theater", "https://www.apollotheater.org/", "Amateur Night on Wednesdays, a tradition since 1934."),
              ("Gospel brunch & Sunday services", "", "Many churches welcome respectful visitors; Abyssinian Baptist is the best known."),
              ("Eat: Sylvia's", "https://sylviasrestaurant.com/", "Soul food on Lenox Avenue since 1962."),
          ]},
         {"title": "Williamsburg & Greenpoint",
          "items": [
              ("Bedford Avenue", "", "Vintage shops, record stores and cafes, one L stop from Manhattan."),
              ("Domino Park", "", "A waterfront park with Manhattan views by the old sugar refinery."),
              ("Smorgasburg", "https://www.smorgasburg.com/", "The open-air food market on summer weekends."),
              ("Live music", "../music/", "Brooklyn Steel, Music Hall of Williamsburg and a long list of smaller rooms."),
              ("Eat: Peter Luger", "https://peterluger.com/", "The steakhouse under the Williamsburg Bridge since 1887."),
          ]},
         {"title": "DUMBO, Brooklyn Heights & Park Slope",
          "items": [
              ("Brooklyn Bridge Park", "https://www.brooklynbridgepark.org/", "Piers with lawns, sports fields and Jane's Carousel."),
              ("Brooklyn Heights Promenade", "", "The classic view of Lower Manhattan."),
              ("Prospect Park & the Brooklyn Museum", "", "Olmsted's other great park, the Brooklyn Botanic Garden and the borough's big museum."),
              ("Eat: Juliana's", "", "Coal-oven pizza under the bridge in DUMBO."),
          ]},
         {"title": "Queens",
          "items": [
              ("Astoria", "", "Greek tavernas on Ditmars Boulevard and the Museum of the Moving Image."),
              ("Long Island City", "", "The Noguchi Museum, MoMA PS1 and Gantry Plaza's skyline view."),
              ("Flushing", "", "One of the best Chinese food neighborhoods in the country, with food courts on and off Main Street."),
              ("Flushing Meadows", "", "The Unisphere, the US Open in late summer and the Mets at Citi Field."),
          ]},
         {"title": "The Bronx",
          "items": [
              ("Yankee Stadium", "https://www.mlb.com/yankees", "The Yankees, April to early fall."),
              ("Bronx Zoo & New York Botanical Garden", "", "Next to each other in Bronx Park; both worth a full day."),
              ("Arthur Avenue", "", "The Bronx's Little Italy: delis, bakeries and red-sauce restaurants."),
          ]},
     ]},

    {"id": "museums", "title": "Museums",
     "intro": "Several have pay-what-you-wish or free hours for New Yorkers; see Cheap tickets & passes.",
     "parts": [
         {"items": [
             ("The Metropolitan Museum of Art", "https://www.metmuseum.org/", "Plan at least half a day, and one wing at a time."),
             ("Museum of Modern Art", "https://www.moma.org/", "Starry Night, Les Demoiselles d'Avignon and the sculpture garden."),
             ("American Museum of Natural History", "https://www.amnh.org/", "Best with kids, and on rainy days."),
             ("Guggenheim", "https://www.guggenheim.org/", "Walk down the spiral from the top."),
             ("Whitney Museum of American Art", "https://whitney.org/", "American art with terraces over the Hudson, at the foot of the High Line."),
             ("The Frick Collection", "https://www.frick.org/", "Old masters in Henry Clay Frick's Fifth Avenue mansion."),
             ("9/11 Memorial & Museum", "https://www.911memorial.org/", "Allow two hours for the museum."),
             ("Tenement Museum", "https://www.tenement.org/", "By guided tour only; book ahead."),
             ("Intrepid Museum", "https://www.intrepidmuseum.org/", "An aircraft carrier on the Hudson with a Concorde and the space shuttle Enterprise."),
             ("Brooklyn Museum", "https://www.brooklynmuseum.org/", "Egyptian collection and Judy Chicago's The Dinner Party."),
             ("Museum of the Moving Image", "https://movingimage.org/", "Film, TV and games in Astoria."),
         ]},
     ]},

    {"id": "shows", "title": "Shows, music, comedy & sports",
     "intro": "Our calendar lists every show; these are the places to know.",
     "parts": [
         {"title": "Theater",
          "items": [
              ("Broadway", "../theater/", "41 theaters around Times Square. Musicals sell out first; plays are easier to get into."),
              ("Off-Broadway", "", "Smaller theaters downtown and in Midtown, often with the next season's Broadway hits."),
              ("Shakespeare in the Park", "https://publictheater.org/", "Free summer Shakespeare at the Delacorte Theater in Central Park."),
          ]},
         {"title": "Music, opera & dance",
          "items": [
              ("Lincoln Center", "https://www.lincolncenter.org/", "The Met Opera, the New York Philharmonic and New York City Ballet's Nutcracker in December."),
              ("Carnegie Hall", "https://www.carnegiehall.org/", "Orchestras and soloists from around the world."),
              ("BAM", "https://www.bam.org/", "The Brooklyn Academy of Music: experimental theater, dance and film."),
              ("Big concert rooms", "../music/", "Madison Square Garden, Barclays Center, Radio City, Terminal 5 and Brooklyn Steel."),
              ("Jazz", "../jazz/", "The Village Vanguard, Blue Note, Smalls and Jazz at Lincoln Center."),
              ("Clubs & DJs", "../dance-parties/", "Brooklyn warehouses and clubs from Avant Gardner to Nowadays."),
          ]},
         {"title": "Comedy",
          "items": [
              ("Comedy clubs", "../comedy/", "The Comedy Cellar, Gotham Comedy Club, the Stand, the Comedy Store and dozens of bar shows."),
          ]},
         {"title": "Sports",
          "items": [
              ("Baseball", "", "The Yankees in the Bronx and the Mets in Queens, April to early fall."),
              ("Knicks, Rangers, Nets", "", "Madison Square Garden and Barclays Center, fall through spring."),
              ("US Open", "https://www.usopen.org/", "Tennis in Flushing Meadows, late August into September."),
              ("New York City Marathon", "https://www.nyrr.org/", "The first Sunday in November, through all five boroughs."),
          ]},
     ]},

    {"id": "deals", "title": "Cheap tickets & passes",
     "intro": "Ways to see shows and museums for less. Prices and rules change, so check each link before you count on it.",
     "parts": [
         {"title": "Shows",
          "table": (("Program", "What you get", "How"), [
              ("TKTS", "Same-day Broadway and off-Broadway tickets, up to 50% off", "Booths in Duffy Square (Broadway at 47th) and Lincoln Center, plus the TKTS app. <a href=\"https://www.tdf.org/tkts\" target=\"_blank\" rel=\"noopener\">tdf.org/tkts</a>"),
              ("Digital lotteries", "Cheap seats, often $30 to $50, drawn the day before or the day of", "Enter on <a href=\"https://lottery.broadwaydirect.com/\" target=\"_blank\" rel=\"noopener\">Broadway Direct</a>, <a href=\"https://www.luckyseat.com/\" target=\"_blank\" rel=\"noopener\">LuckySeat</a>, Telecharge and TodayTix."),
              ("Rush tickets", "Discounted day-of seats", "In person when the box office opens, or digital rush in the TodayTix app."),
              ("Broadway Week", "Two-for-one tickets", "Twice a year, in winter and late summer."),
              ("Met Opera rush", "Discounted same-day seats", "Released online on the day; check the Met Opera site."),
              ("Shakespeare in the Park", "Free", "Summer; tickets through the Public Theater's lottery and day-of line."),
          ])},
         {"title": "Museums",
          "table": (("Where", "Deal", "Notes"), [
              ("The Met", "Pay what you wish", "For New York State residents and students from New York, New Jersey and Connecticut; bring ID."),
              ("American Museum of Natural History", "Pay what you wish for general admission", "For New York State residents, with ID."),
              ("MoMA", "Free Friday evenings for New York State residents", "5:30–8:30 PM; reserve free tickets ahead."),
              ("Free museum days", "Every free night and free day this month", "Whitney Fridays, Jewish Museum Saturdays, Noguchi first Fridays and more, sorted by who gets in. <a href=\"../free-museum-days/\">Free museum days in NYC</a>"),
              ("Bronx Zoo", "Free on Wednesdays", "Reserve ahead; some rides and exhibits cost extra."),
              ("Culture Pass", "Free passes to dozens of museums", "With a New York, Brooklyn or Queens library card (free for New York State residents). <a href=\"https://www.culturepass.nyc/\" target=\"_blank\" rel=\"noopener\">culturepass.nyc</a>"),
              ("CityPASS, Go City & similar", "Bundled tickets to the big attractions", "Worth it only if you'll see several paid sights in a few days."),
          ])},
         {"title": "Always free",
          "items": [
              ("The Staten Island Ferry and the Brooklyn Bridge", "", ""),
              ("Central Park, the High Line, Little Island and Brooklyn Bridge Park", "", ""),
              ("Grand Central, the New York Public Library and the 9/11 Memorial pools", "", ""),
              ("Chelsea's galleries", "", ""),
              ("Free events", "../free/", "Concerts, museum nights, talks and festivals, updated daily."),
          ]},
     ]},

    {"id": "food", "title": "Food & drink",
     "intro": "The dishes New York is known for, and where locals send visitors.",
     "parts": [
         {"items": [
             ("Pizza", "", "A plain slice at Joe's, a square at Prince Street, coal-oven pies at Juliana's and Lombardi's."),
             ("Bagels & lox", "", "Russ & Daughters, Barney Greengrass, Ess-a-Bagel and your nearest neighborhood shop."),
             ("Pastrami & deli", "", "Katz's on the Lower East Side."),
             ("Dumplings & noodles", "", "Chinatown and Flushing; Xi'an Famous Foods for hand-pulled noodles."),
             ("Halal carts & street food", "", "Chicken over rice from a cart, a dirty-water hot dog, a pretzel."),
             ("Cheesecake & cookies", "", "Junior's in Brooklyn and Times Square; Levain's giant cookies."),
             ("Food halls & markets", "", "Chelsea Market, Smorgasburg, the Union Square Greenmarket and Essex Market."),
             ("Around the world", "../food-drink/", "Greek in Astoria, Korean on 32nd Street, Italian on Arthur Avenue, Ukrainian in the East Village."),
             ("Bodegas", "", "The corner store: a bacon, egg and cheese on a roll is the city's breakfast."),
         ],
          "tips": ["Book popular restaurants on Resy or OpenTable a week or more ahead; many hold seats at the bar for walk-ins.",
                   "Tip 18 to 22 percent at restaurants and bars. Sales tax is added to menu prices."]},
     ]},

    {"id": "seasons", "title": "Through the year",
     "intro": "What's on each season. Our calendar has the dates.",
     "parts": [
         {"items": [
             ("Spring", "", "Cherry blossoms at the Brooklyn Botanic Garden, the Tribeca Festival in June, and outdoor dining returns."),
             ("Summer", "../markets-festivals/", "SummerStage concerts in Central Park, Shakespeare in the Park, Macy's Fourth of July fireworks, Coney Island and the Rockaways, and the US Open."),
             ("Fall", "", "The Village Halloween Parade, the New York City Marathon and the Macy's Thanksgiving Day Parade."),
             ("Winter", "../holiday/", "The Rockefeller Center tree, holiday windows on Fifth Avenue, the Bryant Park Winter Village, skating and the ball drop in Times Square."),
         ]},
     ]},

    {"id": "day-trips", "title": "Day trips",
     "intro": "All reachable without a car unless noted.",
     "parts": [
         {"items": [
             ("Coney Island", "", "The boardwalk, the Cyclone and Nathan's hot dogs, at the end of four subway lines."),
             ("The Rockaways", "", "The city's surf beach, by the A train or the NYC Ferry."),
             ("Hudson Valley", "", "Dia Beacon and hiking at Cold Spring, about 90 minutes up the Hudson on Metro-North."),
             ("Storm King Art Center", "https://stormking.org/", "Giant outdoor sculpture in the Hudson Valley; by car or tour bus."),
             ("Long Island beaches", "", "Long Beach and Jones Beach by the LIRR, or the North Fork's farms and wineries by car."),
             ("Philadelphia", "", "About 90 minutes on Amtrak or NJ Transit and SEPTA."),
         ]},
     ]},

    {"id": "tips", "title": "Local tips",
     "intro": "",
     "parts": [
         {"tips": [
             "Walk on the right, and step aside before you stop to look at your phone.",
             "Above 14th Street in Manhattan the streets are a grid: streets run east-west, avenues north-south.",
             "Wear comfortable shoes. You'll walk more than you expect, and subway stairs add up.",
             "Book the big things ahead: Statue of Liberty ferries, observation decks at sunset, popular shows and restaurants.",
             "Summer is hot and humid and winter can be bitter; spring and fall are the best seasons to visit.",
             "Bars can stay open until 4am. The subway runs all night, but less often after midnight.",
         ]},
     ]},
]
