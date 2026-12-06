import unittest
from datetime import datetime, timedelta
from unittest import mock

import nyc_geo
import scrapers as S


class NeighborhoodAt(unittest.TestCase):
    def test_known_places(self):
        self.assertEqual(nyc_geo.neighborhood_at(40.673887, -73.934899), "Crown Heights")   # St. John's Rec Center
        self.assertEqual(nyc_geo.neighborhood_at(40.6676, -73.9233), "Crown Heights")       # Lincoln Terrace Park
        self.assertEqual(nyc_geo.neighborhood_at(40.6609, -73.9528), "Prospect Lefferts Gardens-Wingate")
        self.assertEqual(nyc_geo.neighborhood_at(40.7265, -73.9818), "East Village")        # Tompkins Square
        self.assertEqual(nyc_geo.neighborhood_at(40.7794, -73.9223), "Astoria")             # Astoria Park

    def test_outside_nyc_and_bad_input(self):
        self.assertIsNone(nyc_geo.neighborhood_at(40.744, -74.032))   # Hoboken
        self.assertIsNone(nyc_geo.neighborhood_at(None, None))


class ParksEventsGetNeighborhoods(unittest.TestCase):
    def test_feed_coordinates_name_the_neighborhood(self):
        day = (datetime.now(S.EASTERN) + timedelta(days=2)).date().isoformat()
        xml = f"""<?xml version="1.0"?><rss xmlns:event="http://www.nycgovparks.org/eventsrss_ns/"><channel>
<item><title>Zumba</title><link>http://www.nycgovparks.org/events/{day}/zumba</link><description>x</description>
<event:startdate>{day}</event:startdate><event:starttime>10:00 am</event:starttime><event:parknames>St. John's Park</event:parknames>
<event:coordinates>40.673887, -73.934899</event:coordinates></item>
<item><title>Walk</title><link>http://www.nycgovparks.org/events/{day}/walk</link><description>x</description>
<event:startdate>{day}</event:startdate><event:starttime>9:00 am</event:starttime><event:parknames>Somewhere</event:parknames></item>
</channel></rss>"""
        resp = mock.Mock(content=xml.encode(), status_code=200)
        resp.raise_for_status = lambda: None
        with mock.patch.object(S._SESSION, "get", return_value=resp):
            events = {e["name"]: e for e in S.scrape_nyc_parks("https://www.nycgovparks.org/xml/events_300_rss.xml", "ua")}
        self.assertEqual(events["Zumba"]["neighborhood"], "Crown Heights")
        self.assertAlmostEqual(events["Zumba"]["lat"], 40.673887)
        self.assertNotIn("neighborhood", events["Walk"])

    def test_park_pin_when_no_coordinates(self):
        e = S._parks_place({"name": "x", "neighborhood": "Brooklyn"}, park="Brower Park")
        self.assertEqual(e["neighborhood"], "Crown Heights")


if __name__ == "__main__":
    unittest.main()
