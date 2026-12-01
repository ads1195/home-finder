"""Unit tests for collection robustness: OnTheMarket card parsing and listing dedupe."""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.sources.onthemarket import _listing_url, OnTheMarket
from app.engine import street_key, house_token, cross_listing_match, extra_same_source_sightings


class ListingUrl(unittest.TestCase):
    def test_hyphenated_key(self):
        self.assertEqual(_listing_url({"details-url": "/details/1/"}), "https://www.onthemarket.com/details/1/")

    def test_camel_and_property_link(self):
        self.assertEqual(_listing_url({"detailsUrl": "/details/2/"}), "https://www.onthemarket.com/details/2/")
        self.assertEqual(_listing_url({"property-link": "https://www.onthemarket.com/details/3/"}),
                         "https://www.onthemarket.com/details/3/")

    def test_missing_returns_none(self):
        self.assertIsNone(_listing_url({"id": 3209, "ad?": True, "link-url": "/advertise"}))
        self.assertIsNone(_listing_url({}))


class SummarySkipsAds(unittest.TestCase):
    def setUp(self):
        self.src = OnTheMarket.__new__(OnTheMarket)

    def test_ad_card_is_skipped(self):
        ad = {"id": 3209, "ad?": True, "title": "Featured agent", "link-url": "/advertise", "images": []}
        self.assertIsNone(self.src._summary(ad))

    def test_card_without_url_or_id_is_skipped(self):
        self.assertIsNone(self.src._summary({"address": "12 Example Lane"}))
        self.assertIsNone(self.src._summary({"id": 1}))

    def test_normal_card(self):
        rec = self.src._summary({
            "id": 99, "details-url": "/details/99/", "address": "12 Example Lane",
            "price": "£400,000", "bedrooms": 4, "location": {"lat": 53.8, "lon": -1.4},
        })
        self.assertIsNotNone(rec)
        self.assertEqual(str(rec["source_id"]), "99")
        self.assertTrue(rec["url"].endswith("/details/99/"))

    def test_one_bad_card_does_not_raise(self):
        # ads and incomplete cards must not throw (search() also wraps unexpected errors)
        self.src._summary({"ad?": True})
        self.src._summary({"id": 1, "address": "x"})
        self.src._summary({})


class Dedupe(unittest.TestCase):
    def test_tokens(self):
        self.assertEqual(house_token("Plot 12, Green Lane, Anytown"), "plot:12")
        self.assertEqual(house_token("14A Example Crescent, Anytown"), "no:14a")
        self.assertIsNone(house_token("Example Crescent, Anytown"))
        self.assertEqual(street_key("14A Example Crescent, Anytown"), "example crescent")
        self.assertEqual(street_key("Pontefract Road,\nSomewhere"), "pontefract road")

    def _new(self, **kw):
        base = {"source": "rightmove", "source_id": "100", "address": "Example Crescent, Anytown",
                "bedrooms": 4, "price": 400000, "postcode": "AB1 2CD"}
        base.update(kw)
        return base

    def _cur(self, **kw):
        base = {"id": 1, "address": "Example Crescent, Anytown", "bedrooms": 4, "price": 385000,
                "street_key": "example crescent", "postcode": "AB1 2CD", "lat": 53.8, "lon": -1.4}
        base.update(kw)
        return base

    def test_same_portal_different_id_not_merged(self):
        n = self._new(source_id="200", price=400000, address="Example Crescent, Anytown")
        c = self._cur(price=385000)
        # 3.75% price gap, same street, would previously merge and hide the new home
        self.assertFalse(cross_listing_match(n, c, dist_m=80, same_source_other_id=True))

    def test_unnumbered_plots_on_same_road_not_merged(self):
        n = self._new(source="onthemarket", source_id="otm-1", address="Builder Road, Anytown", price=440000)
        c = self._cur(address="Builder Road, Anytown", street_key="builder road", price=435000)
        self.assertFalse(cross_listing_match(n, c, dist_m=80, same_source_other_id=False))

    def test_tight_geo_still_merges_cross_source(self):
        n = self._new(source="onthemarket", source_id="otm-1", address="12 Example Crescent, Anytown", price=400000)
        c = self._cur(address="12 Example Crescent, Anytown", street_key="example crescent", price=400000)
        self.assertTrue(cross_listing_match(n, c, dist_m=8, same_source_other_id=False))

    def test_matching_house_numbers_can_merge(self):
        n = self._new(source="onthemarket", source_id="otm-1", address="12 Example Crescent, Anytown", price=400000)
        c = self._cur(address="12 Example Crescent, Anytown", street_key="example crescent", price=399950)
        self.assertTrue(cross_listing_match(n, c, dist_m=50, same_source_other_id=False))

    def test_different_house_numbers_not_merged(self):
        n = self._new(source="onthemarket", source_id="otm-1", address="14 Example Crescent, Anytown", price=400000)
        c = self._cur(address="12 Example Crescent, Anytown", street_key="example crescent", price=400000)
        self.assertFalse(cross_listing_match(n, c, dist_m=50, same_source_other_id=False))



class SplitOvermerged(unittest.TestCase):
    def test_keeps_earliest_id_per_source(self):
        sights = [
            {"source": "rightmove", "source_id": "aaa", "first_seen": 100, "id": 1, "price": 385000},
            {"source": "onthemarket", "source_id": "otm", "first_seen": 110, "id": 2, "price": 385000},
            {"source": "rightmove", "source_id": "bbb", "first_seen": 200, "id": 3, "price": 400000},
        ]
        extras = extra_same_source_sightings(sights)
        self.assertEqual([s["source_id"] for s in extras], ["bbb"])

    def test_no_split_when_each_source_has_one_id(self):
        sights = [
            {"source": "rightmove", "source_id": "aaa", "first_seen": 100, "id": 1},
            {"source": "onthemarket", "source_id": "otm", "first_seen": 110, "id": 2},
        ]
        self.assertEqual(extra_same_source_sightings(sights), [])

    def test_two_extra_ids(self):
        sights = [
            {"source": "rightmove", "source_id": "a", "first_seen": 1, "id": 1},
            {"source": "rightmove", "source_id": "b", "first_seen": 2, "id": 2},
            {"source": "rightmove", "source_id": "c", "first_seen": 3, "id": 3},
        ]
        extras = extra_same_source_sightings(sights)
        self.assertEqual([s["source_id"] for s in extras], ["b", "c"])


if __name__ == "__main__":
    unittest.main()
