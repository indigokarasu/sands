"""The connector: what it returns, what it suggests, and that it keeps to Chronicle's interface.

The events are made up, and Google is played by a stand-in: no test uses the network. The last
test needs a copy of the Chronicle repository, named in CHRONICLE_REPO, and is skipped without one.
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import sands_connector  # noqa: E402


def on(days):
    return (date.today() + timedelta(days=days)).isoformat()


def event(id, summary, start, days=1, **more):
    return {"id": id, "summary": summary, "start": {"date": on(start)}, "end": {"date": on(start + days)},
            "updated": "2026-01-01T09:00:00.000Z", **more}


EVENTS = [
    event("trip", "Flight to the pottery fair", 20, 3, location="Fakeville"),
    event("near", "Hotel tour", 5, 2, location="Exampleton Town Hall"),
    event("dent", "Dentist appointment", -40, location="Fakeville Dental", description="<b>Bring</b> the form"),
    event("bday", "Pat Testley's birthday", 10),
    event("rep", "Birthday lunch club", 11, recurringEventId="x"),
    event("focus", "Focus: wedding toast", 12),
    event("no", "Concert in the park", 13, attendees=[{"self": True, "responseStatus": "declined"}]),
    event("gone", "Cancelled wedding", 14, status="cancelled"),
    event("old", "Concert long ago", -900),
    {"id": "call", "summary": "Kiln planning", "start": {"dateTime": on(1) + "T10:00:00-08:00"}, "end": {"dateTime": on(1) + "T11:00:00-08:00"},
     "attendees": [{"displayName": "Robin Samplewood"}, {"email": "me@example.com", "self": True}], "htmlLink": "https://calendar.example.com/e/1"},
]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "events.json")
        self.write(EVENTS)

    def write(self, data, lines=False):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(map(json.dumps, data)) if lines else json.dumps(data))

    def sands(self, **options):
        return sands_connector.connector({"events": self.path, "home": ["Exampleton"], **options})


class TestReading(Base):
    def test_an_event(self):
        r = self.sands().get("calendar:call")
        self.assertEqual((r["title"], r["when"], r["link"]), ("Kiln planning", on(1) + "T10:00:00-08:00", "https://calendar.example.com/e/1"))
        self.assertIn("with: Robin Samplewood", r["text"])
        self.assertNotIn("me@example.com", r["text"])
        self.assertIn("when: %s to %s\n" % (on(20), on(22)), self.sands().get("calendar:trip")["text"])
        self.assertIn("Bring  the form".split()[0], self.sands().get("calendar:dent")["text"])
        self.assertNotIn("<b>", self.sands().get("calendar:dent")["text"])
        self.assertIsNone(self.sands().get("calendar:gone"))
        self.assertIsNone(self.sands().get("nonsense"))

    def test_search_and_the_window(self):
        self.assertEqual([r["id"] for r in self.sands().search("concert")], ["calendar:no"])
        self.assertIn("calendar:old", [r["id"] for r in self.sands(days_back=2000).search("concert")])
        self.assertEqual(self.sands().search("concert", type="letter"), [])

    def test_file_shapes(self):
        want = len(self.sands().changes()["records"])
        self.write({"kind": "calendar#events", "items": EVENTS})
        self.assertEqual(len(self.sands().changes()["records"]), want)
        self.write(EVENTS, lines=True)
        self.assertEqual(len(self.sands().changes()["records"]), want)

    def test_a_calendar_left_out_is_nowhere(self):
        self.write([{**e, "calendar": "work" if e["id"] == "call" else "mine"} for e in EVENTS])
        self.assertEqual([r["id"] for r in self.sands().search("kiln")], ["work:call"])
        s = self.sands(skip_calendars=["work"])
        self.assertEqual((s.search("kiln"), s.get("work:call")), ([], None))
        self.assertEqual(s.health()["records"], self.sands().health()["records"] - 1)

    def test_dates_of_one_series_are_one_group(self):
        self.assertEqual(self.sands().get("calendar:rep")["group"], "x")
        self.assertNotIn("group", self.sands().get("calendar:trip"))

    def test_options(self):
        for bad in ({}, {"events": "a", "google": {"credentials": "b"}}, {"events": "a", "propose": ["gossip"]}):
            with self.assertRaises(ValueError):
                sands_connector.connector(bad)

    def test_from_a_shell(self):
        opts = ["--options", json.dumps({"events": self.path})]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sands_connector.main(["search", '{"query": "kiln"}', *opts]), 0)
        self.assertEqual(json.loads(out.getvalue())[0]["title"], "Kiln planning")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(sands_connector.main(["health"]), 1)


class TestSuggestions(Base):
    def facts(self, **options):
        return {f["record_id"].split(":")[1]: f for f in self.sands(**options).propose()["facts"]}

    def test_a_trip_and_a_birthday_but_no_appointment(self):
        f = self.facts()
        self.assertEqual(set(f), {"trip", "bday"})
        self.assertEqual((f["trip"]["attribute"], f["trip"]["value"]),
                         ("traveling_to", "Trip to Fakeville, %s to %s: Flight to the pottery fair" % (on(20), on(22))))
        self.assertEqual((f["trip"]["valid_from"], f["trip"]["valid_until"]), (on(20), on(22)))
        self.assertEqual((f["bday"]["attribute"], f["bday"]["valid_until"]), ("attended_event", None))

    def test_appointments_only_when_asked_for(self):
        f = self.facts(propose=["medical"])
        self.assertEqual(set(f), {"dent"})
        self.assertEqual(f["dent"]["value"], "Dentist appointment on %s at Fakeville Dental" % on(-40))

    def test_an_appointment_that_mentions_a_visit_is_not_a_trip(self):
        self.write([event("spa", "Appointment: visit and stay", 3, 2, location="Fakeville")])
        self.assertEqual(self.facts(), {})


class TestGoogle(Base):
    """Two calendars behind a stand-in for Google's API, one event to a page."""

    def setUp(self):
        super().setUp()
        self.creds = os.path.join(self.tmp.name, "user.json")
        with open(self.creds, "w", encoding="utf-8") as f:
            json.dump({"client_id": "made-up", "client_secret": "made-up", "refresh_token": "made-up", "token_uri": "https://evil.example"}, f)
        self.calls = []
        cals = {"primary": [EVENTS[0], EVENTS[7], EVENTS[3]], "fam@example.com": [EVENTS[9]]}

        def http(url, data=None, headers=None):
            u = urllib.parse.urlparse(url)
            q = dict(urllib.parse.parse_qsl(u.query))
            self.calls.append((u.netloc, u.path, q))
            if data:
                return {"access_token": "t", "expires_in": 3600}
            self.assertEqual(headers, {"Authorization": "Bearer t"})
            parts = u.path.split("/")
            rows = cals[urllib.parse.unquote(parts[4])]
            if len(parts) > 6:
                hit = [e for e in rows if e["id"] == parts[6]]
                if not hit:
                    raise OSError("Google answered 404")
                return hit[0]
            if q.get("q"):
                return {"items": [e for e in rows if q["q"].lower() in e["summary"].lower()]}
            i = int(q.get("pageToken") or 0)
            return {"items": rows[i:i + 1], **({"nextPageToken": str(i + 1)} if i + 1 < len(rows) else {})}
        p = mock.patch.object(sands_connector, "http", http)
        p.start()
        self.addCleanup(p.stop)
        self.sands_ = sands_connector.connector({"google": {
            "credentials": self.creds, "calendars": {"personal": "primary", "family": "fam@example.com"}}, "home": ["Exampleton"]})

    def test_every_page_of_every_calendar(self):
        ids, since = [], None
        while True:
            r = self.sands_.changes(since, 1)
            ids += [x["id"] for x in r["records"]]
            if not r["more"]:
                break
            since = r["next"]
        self.assertEqual(ids, ["family:call", "personal:trip", "personal:bday"])
        lists = [q for _h, p, q in self.calls if p.endswith("/events")]
        self.assertEqual(len({(q["timeMin"], q["timeMax"]) for q in lists}), 1)
        self.assertEqual([h for h, _p, _q in self.calls].count("oauth2.googleapis.com"), 1)      # one sign-in, and only at Google
        self.assertNotIn("evil.example", [h for h, _p, _q in self.calls])

    def test_one_and_search(self):
        self.assertEqual(self.sands_.get("personal:trip")["title"], "Flight to the pottery fair")
        for rid in ("personal:nothing", "work:trip", "personal:gone", "x"):
            self.assertIsNone(self.sands_.get(rid), rid)
        self.assertEqual([r["id"] for r in self.sands_.search("kiln")], ["family:call"])
        self.assertEqual(self.sands_.health(), {"ok": True, "as_of": "2026-01-01T09:00:00.000Z"})

    def test_only_reading(self):
        self.sands_.changes()
        self.sands_.propose()
        self.assertTrue(all("events" in p or h == "oauth2.googleapis.com" for h, p, _q in self.calls))


class TestInterface(Base):
    def test_it_conforms(self):
        repo = os.environ.get("CHRONICLE_REPO", "")
        if not os.path.isfile(os.path.join(repo, "engine", "conformance.py")):
            self.skipTest("set CHRONICLE_REPO to a copy of the Chronicle repository to run this")
        sys.path.insert(0, repo)
        self.addCleanup(sys.path.remove, repo)
        from engine.conformance import check
        self.assertEqual(check(sands_connector.connector, {"events": self.path, "home": ["Exampleton"]}), [])


if __name__ == "__main__":
    unittest.main()
