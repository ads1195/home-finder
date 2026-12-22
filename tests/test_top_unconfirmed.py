"""Top matches accepts in-budget homes whose open-plan space is unconfirmed (v23.3). Synthetic rows only."""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("PROPDASH_DATA", tempfile.mkdtemp(prefix="pdtest-"))

from app import db, engine


def add(lid, score, band, op, passes=1, down=0):
    now = time.time()
    db.x("INSERT INTO listings(id,title,address,price,bedrooms,first_seen,last_seen,active,hidden,down) VALUES(?,?,?,?,?,?,?,1,0,?)",
         (lid, "Test home", "Test street", 1, 4, now, now, down))
    ev = {"open_plan": {"state": op} if op else None, "unconfirmed_must": [], "drive": {}, "checklist": {}}
    db.x("INSERT INTO evaluation(listing_id,data,score,band,passes,updated) VALUES(?,?,?,?,?,?)",
         (lid, json.dumps(ev), score, band, passes, now))


class TopMatchesUnconfirmed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        add(1, 66, "in_budget", "confirmed")
        add(2, 62, "in_budget", "unconfirmed")      # moves into Top matches
        add(3, 59, "in_budget", "unconfirmed")      # under the bar: stays out
        add(4, 65, "in_budget", "absent", passes=0) # clearly no open-plan: excluded
        add(5, 64, "in_budget", "unconfirmed", down=1)  # downvoted: excluded
        add(6, 70, "just_over", "unconfirmed")      # just over budget: unchanged rule
        add(7, 69, "just_over", "confirmed")
        for i in range(20, 32):                     # many strong confirmed homes: cap of 10 still applies
            add(i, 80 + i / 10, "in_budget", "confirmed")

    def test_lists(self):
        cur = engine.curated()
        self.assertEqual(len(cur["matches"]), 10)
        self.assertNotIn(4, cur["matches"])
        self.assertNotIn(5, cur["matches"])
        self.assertEqual(cur["just_over"], [7])
        self.assertFalse(set(cur["matches"]) & set(cur["worth"]))
        self.assertIn(3, cur["worth"])

    def test_unconfirmed_enters_when_room(self):
        cfg = db.config()
        cfg["criteria"].setdefault("top_matches", {})["max_count"] = 20
        cur = engine.curated(cfg)
        self.assertIn(2, cur["matches"])
        self.assertIn(1, cur["matches"])
        self.assertNotIn(2, cur["worth"])
        self.assertNotIn(3, cur["matches"])
        self.assertNotIn(6, cur["just_over"])

    def test_notification_text(self):
        l = {"bedrooms": 4, "price": 1, "address": "Test street", "id": 2}
        ev = {"drive": {}, "unconfirmed_must": [], "checklist": {}, "score": 62, "open_plan": {"state": "unconfirmed"}}
        self.assertIn("Check the living space", engine.message_for(l, ev, "match")["body"])
        self.assertIn("open-plan unconfirmed", engine.message_for(l, ev, "worth")["body"])


if __name__ == "__main__":
    unittest.main()
