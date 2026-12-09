// Towns centre on their downtown (where most listings are), not their geographic middle.
//
// Fixed centre points for place names, so events_near "near: 'Mission'" centres on the Mission
// rather than on the average of every listing whose address merely contains "mission" (Mission Bay,
// Mission College...). Names not listed here fall back to that average (see centerFor in worker.js).
//
// Keys are lower case, ASCII, no punctuation ("fishermans wharf"). Coordinates are the middle of the
// neighbourhood or town, or the landmark itself. Bare "richmond" is left out on purpose: it could be
// SF's Richmond District or Richmond, CA; "inner/outer richmond" and "richmond ca" are listed.

const P = (lat, lng, name) => ({ lat, lng, name });

const SF_PLACES = {
  // San Francisco neighbourhoods
  "mission": P(37.7599, -122.4148, "the Mission"),
  "mission district": P(37.7599, -122.4148, "the Mission"),
  "castro": P(37.7609, -122.4350, "the Castro"),
  "noe valley": P(37.7502, -122.4337, "Noe Valley"),
  "soma": P(37.7785, -122.4056, "SoMa"),
  "south of market": P(37.7785, -122.4056, "SoMa"),
  "mission bay": P(37.7706, -122.3915, "Mission Bay"),
  "south beach": P(37.7816, -122.3895, "South Beach"),
  "financial district": P(37.7946, -122.3999, "the Financial District"),
  "fidi": P(37.7946, -122.3999, "the Financial District"),
  "union square": P(37.7880, -122.4075, "Union Square"),
  "downtown": P(37.7880, -122.4075, "downtown San Francisco"),
  "downtown sf": P(37.7880, -122.4075, "downtown San Francisco"),
  "downtown san francisco": P(37.7880, -122.4075, "downtown San Francisco"),
  "tenderloin": P(37.7847, -122.4145, "the Tenderloin"),
  "civic center": P(37.7793, -122.4176, "Civic Center"),
  "hayes valley": P(37.7759, -122.4245, "Hayes Valley"),
  "haight": P(37.7692, -122.4481, "Haight-Ashbury"),
  "haight ashbury": P(37.7692, -122.4481, "Haight-Ashbury"),
  "lower haight": P(37.7717, -122.4310, "the Lower Haight"),
  "north beach": P(37.8061, -122.4103, "North Beach"),
  "chinatown": P(37.7941, -122.4078, "Chinatown"),
  "fishermans wharf": P(37.8080, -122.4177, "Fisherman's Wharf"),
  "embarcadero": P(37.7955, -122.3937, "the Embarcadero"),
  "marina": P(37.8037, -122.4368, "the Marina"),
  "marina district": P(37.8037, -122.4368, "the Marina"),
  "cow hollow": P(37.7975, -122.4360, "Cow Hollow"),
  "pacific heights": P(37.7925, -122.4382, "Pacific Heights"),
  "fillmore": P(37.7841, -122.4330, "the Fillmore"),
  "western addition": P(37.7810, -122.4330, "the Western Addition"),
  "japantown": P(37.7854, -122.4294, "Japantown"),
  "nob hill": P(37.7930, -122.4161, "Nob Hill"),
  "russian hill": P(37.8011, -122.4194, "Russian Hill"),
  "presidio": P(37.7989, -122.4662, "the Presidio"),
  "richmond district": P(37.7790, -122.4800, "the Richmond District"),
  "inner richmond": P(37.7800, -122.4650, "the Inner Richmond"),
  "outer richmond": P(37.7776, -122.4950, "the Outer Richmond"),
  "sunset": P(37.7530, -122.4940, "the Sunset"),
  "sunset district": P(37.7530, -122.4940, "the Sunset"),
  "inner sunset": P(37.7602, -122.4680, "the Inner Sunset"),
  "outer sunset": P(37.7553, -122.4950, "the Outer Sunset"),
  "potrero hill": P(37.7605, -122.4009, "Potrero Hill"),
  "dogpatch": P(37.7577, -122.3880, "Dogpatch"),
  "bernal heights": P(37.7389, -122.4152, "Bernal Heights"),
  "glen park": P(37.7337, -122.4339, "Glen Park"),
  "excelsior": P(37.7244, -122.4272, "the Excelsior"),
  "bayview": P(37.7286, -122.3887, "Bayview"),
  // San Francisco landmarks
  "golden gate park": P(37.7705, -122.4680, "Golden Gate Park (Music Concourse)"),
  "dolores park": P(37.7596, -122.4269, "Dolores Park"),
  "alamo square": P(37.7764, -122.4346, "Alamo Square"),
  "twin peaks": P(37.7544, -122.4477, "Twin Peaks"),
  "ocean beach": P(37.7594, -122.5107, "Ocean Beach"),
  "stern grove": P(37.7357, -122.4774, "Stern Grove"),
  "ferry building": P(37.7955, -122.3937, "the Ferry Building"),
  "chase center": P(37.7680, -122.3877, "Chase Center"),
  "oracle park": P(37.7786, -122.3893, "Oracle Park"),
  "moscone center": P(37.7840, -122.4010, "Moscone Center"),
  "golden gate bridge": P(37.8199, -122.4783, "the Golden Gate Bridge"),
  "san francisco": P(37.7749, -122.4194, "San Francisco"),
  "sf": P(37.7749, -122.4194, "San Francisco"),
  // East Bay
  "oakland": P(37.8044, -122.2712, "downtown Oakland"),
  "downtown oakland": P(37.8044, -122.2712, "downtown Oakland"),
  "uptown oakland": P(37.8090, -122.2690, "Uptown Oakland"),
  "lake merritt": P(37.8024, -122.2581, "Lake Merritt"),
  "grand lake": P(37.8115, -122.2475, "Grand Lake"),
  "temescal": P(37.8335, -122.2630, "Temescal"),
  "rockridge": P(37.8440, -122.2516, "Rockridge"),
  "jack london square": P(37.7955, -122.2786, "Jack London Square"),
  "fruitvale": P(37.7748, -122.2240, "Fruitvale"),
  "west oakland": P(37.8125, -122.2950, "West Oakland"),
  "berkeley": P(37.8716, -122.2727, "Berkeley"),
  "downtown berkeley": P(37.8700, -122.2680, "downtown Berkeley"),
  "uc berkeley": P(37.8719, -122.2585, "UC Berkeley"),
  "elmwood": P(37.8580, -122.2530, "Elmwood"),
  "emeryville": P(37.8313, -122.2852, "Emeryville"),
  "alameda": P(37.7652, -122.2416, "Alameda"),
  "albany": P(37.8869, -122.2978, "Albany"),
  "el cerrito": P(37.9161, -122.3108, "El Cerrito"),
  "richmond ca": P(37.9358, -122.3477, "Richmond, CA"),
  "walnut creek": P(37.9101, -122.0652, "Walnut Creek"),
  "concord": P(37.9780, -122.0311, "Concord"),
  "hayward": P(37.6688, -122.0808, "Hayward"),
  "san leandro": P(37.7249, -122.1561, "San Leandro"),
  "fremont": P(37.5485, -121.9886, "Fremont"),
  "pleasanton": P(37.6624, -121.8747, "Pleasanton"),
  "livermore": P(37.6819, -121.7680, "Livermore"),
  // Peninsula
  "daly city": P(37.6879, -122.4702, "Daly City"),
  "pacifica": P(37.6138, -122.4869, "Pacifica"),
  "south san francisco": P(37.6547, -122.4077, "South San Francisco"),
  "burlingame": P(37.5779, -122.3481, "Burlingame"),
  "san mateo": P(37.5630, -122.3255, "San Mateo"),
  "belmont": P(37.5202, -122.2758, "Belmont"),
  "san carlos": P(37.5072, -122.2605, "San Carlos"),
  "redwood city": P(37.4852, -122.2364, "Redwood City"),
  "menlo park": P(37.4530, -122.1817, "Menlo Park"),
  "palo alto": P(37.4457, -122.1617, "downtown Palo Alto"),
  "downtown palo alto": P(37.4457, -122.1617, "downtown Palo Alto"),
  "stanford": P(37.4275, -122.1697, "Stanford"),
  "half moon bay": P(37.4636, -122.4286, "Half Moon Bay"),
  // South Bay
  "san jose": P(37.3337, -121.8907, "downtown San Jose"),
  "downtown san jose": P(37.3337, -121.8907, "downtown San Jose"),
  "santana row": P(37.3209, -121.9478, "Santana Row"),
  "santa clara": P(37.3541, -121.9552, "Santa Clara"),
  "sunnyvale": P(37.3770, -122.0300, "downtown Sunnyvale"),
  "mountain view": P(37.3937, -122.0790, "downtown Mountain View"),
  "los altos": P(37.3852, -122.1141, "Los Altos"),
  "cupertino": P(37.3230, -122.0322, "Cupertino"),
  "campbell": P(37.2872, -121.9500, "Campbell"),
  "los gatos": P(37.2358, -121.9624, "Los Gatos"),
  "milpitas": P(37.4323, -121.8996, "Milpitas"),
  "morgan hill": P(37.1305, -121.6544, "Morgan Hill"),
  "gilroy": P(37.0058, -121.5683, "Gilroy"),
  "santa cruz": P(36.9741, -122.0308, "Santa Cruz"),
  // North Bay
  "sausalito": P(37.8591, -122.4853, "Sausalito"),
  "tiburon": P(37.8735, -122.4566, "Tiburon"),
  "mill valley": P(37.9060, -122.5450, "Mill Valley"),
  "muir woods": P(37.8970, -122.5811, "Muir Woods"),
  "corte madera": P(37.9255, -122.5275, "Corte Madera"),
  "larkspur": P(37.9341, -122.5353, "Larkspur"),
  "san rafael": P(37.9735, -122.5311, "San Rafael"),
  "novato": P(38.1074, -122.5697, "Novato"),
  "petaluma": P(38.2324, -122.6367, "Petaluma"),
  "santa rosa": P(38.4405, -122.7141, "Santa Rosa"),
  "sonoma": P(38.2919, -122.4580, "Sonoma"),
  "napa": P(38.2975, -122.2869, "Napa"),
};

export const PLACES = { sf: SF_PLACES };

// Names that mean two different places: events_near asks for the specific one instead of guessing.
export const AMBIGUOUS = {
  sf: { richmond: "'Richmond' could be San Francisco's Richmond District or Richmond, CA in the East Bay. Use 'inner richmond', 'outer richmond' or 'richmond ca'." },
};

/** "The Mission, SF" / "Fisherman's Wharf" / "haight-ashbury" -> the lookup key. */
export function placeKey(text) {
  return (text || "").toString().toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "")
    .replace(/['’]/g, "").replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").trim()
    .replace(/^the /, "");
}

/** The fixed centre for a place name in a city, or null. Tries the name as given, then without a
 * trailing city/state ("mission sf", "palo alto ca", "mission san francisco"). */
export function placeFor(city, text) {
  const table = PLACES[city];
  if (!table) return null;
  const k = placeKey(text);
  const unclear = (AMBIGUOUS[city] || {})[k];
  if (unclear) return { ambiguous: unclear };
  if (table[k]) return table[k];
  const bare = k.replace(/ (?:district|neighborhood|neighbourhood|area)$/, "")
    .replace(/ (?:san francisco|sf|ca|california|bay area)$/, "").replace(/ (?:san francisco|sf|ca|california)$/, "");
  return table[bare] || null;
}
