"""The connector: what it returns, what it suggests, and that it keeps to Chronicle's interface.

The events are made up, and Google is played by a stand-in: no test uses the network. The Mac's
store is an empty copy of its table layout with made-up events in it. The last
tests need a copy of the Chronicle repository, named in CHRONICLE_REPO, and are skipped without one.
"""
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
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
        self.assertRegex(self.sands().get("calendar:trip")["text"], r"^when: \w+day %s to \w+day %s, all day\n" % (on(20), on(22)))
        self.assertIn("Bring  the form".split()[0], self.sands().get("calendar:dent")["text"])
        self.assertNotIn("<b>", self.sands().get("calendar:dent")["text"])
        self.assertIsNone(self.sands().get("calendar:gone"))
        self.assertIsNone(self.sands().get("nonsense"))

    def test_search_and_the_window(self):
        self.assertEqual([r["id"] for r in self.sands(days_back=540).search("concert")], ["calendar:no"])
        self.assertEqual([r["id"] for r in self.sands().search("concert")], ["calendar:no", "calendar:old"])     # a file is read to its beginning
        self.assertEqual([r["id"] for r in self.sands(days_back="all").search("concert")], ["calendar:no", "calendar:old"])
        self.assertEqual(len(self.sands(days_back=10 ** 9, days_ahead=10 ** 9).changes()["records"]), 9)
        self.assertNotIn("calendar:trip", [r["id"] for r in self.sands(days_ahead=15).changes()["records"]])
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
        for bad in ({}, {"events": "a", "google": {"credentials": "b"}}, {"events": "a", "propose": ["gossip"]},
                    {"events": "a", "skip_calendar": ["private"]}, {"google": {"credentials": "b", "calendar": {}}}, {"google": "a"},
                    {"db": {"path": "a", "tables": "b"}}, {"db": {"path": "a", "columns": {"titel": "b"}}}, {"events": "a", "time_zone": "Mars/Base"},
                    {"events": "a", "days_back": "some"}, {"events": "a", "days_ahead": -1}, {"google": {"credentials": "b"}, "days_ahead": "all"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                sands_connector.connector(bad)

    def test_health(self):
        h = self.sands().health()
        self.assertEqual((h["ok"], h["records"], h["coverage"]), (True, 9, {"from": on(-900)}))
        self.assertEqual(self.sands(days_back=540).health()["coverage"], {"from": on(-40), "left_out": 1})
        self.assertIn("match no calendar", self.sands(skip_calendars=["privat"]).health()["detail"])
        self.assertEqual(sands_connector.connector({"events": self.path + "x"}).health(), {"ok": False, "detail": "the calendar could not be read"})

    def test_a_new_file_is_read_again(self):
        s = self.sands()
        self.assertEqual(len(s.search("kiln")), 1)
        self.write([e for e in EVENTS if e["id"] != "call"])
        self.assertEqual(s.search("kiln"), [])

    def test_from_a_shell(self):
        opts = ["--options", json.dumps({"events": self.path})]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sands_connector.main(["search", '{"query": "kiln"}', *opts]), 0)
        self.assertEqual(json.loads(out.getvalue())[0]["title"], "Kiln planning")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(sands_connector.main(["health"]), 1)


def timed(start, end, zone=None, end_zone=None, **more):
    return {"id": "x", "summary": "Pottery", "start": {"dateTime": start, **({"timeZone": zone} if zone else {})},
            "end": {"dateTime": end, **({"timeZone": end_zone or zone} if zone else {})}, **more}


class TestTimes(Base):
    """2027-01-05 is a Tuesday. In New York the clocks go forward on 2027-03-14."""

    def said(self, e, **options):
        self.write([e])
        r = self.sands(days_ahead="all", **options).get("calendar:x")
        self.when = r["when"]
        return r["text"].split("\n")[0]

    def test_a_time_in_words(self):
        e = timed("2027-01-05T09:00:00-05:00", "2027-01-05T10:30:00-05:00", "America/New_York")
        self.assertEqual(self.said(e), "when: Tuesday 2027-01-05, 9:00 AM to 10:30 AM")
        self.assertEqual(self.when, "2027-01-05T09:00:00-05:00")          # as it was before
        self.assertEqual(self.said(timed("2027-01-05T00:00:00-05:00", "2027-01-05T12:00:00-05:00")), "when: Tuesday 2027-01-05, 12:00 AM to 12:00 PM")
        self.assertEqual(self.said(timed("2027-01-05T22:00:00-05:00", "2027-01-06T01:00:00-05:00")),
                         "when: Tuesday 2027-01-05, 10:00 PM to Wednesday 2027-01-06, 1:00 AM")
        self.assertEqual(self.said(timed("2027-01-05T09:00:00-05:00", "2027-01-05T09:00:00-05:00")), "when: Tuesday 2027-01-05, 9:00 AM")

    def test_whole_days(self):
        e = {"id": "x", "summary": "Fair", "start": {"date": "2027-01-04"}, "end": {"date": "2027-01-07"}}
        self.assertEqual(self.said(e), "when: Monday 2027-01-04 to Wednesday 2027-01-06, all day")
        self.assertEqual(self.said({**e, "end": {"date": "2027-01-05"}}), "when: Monday 2027-01-04, all day")
        self.assertEqual(self.said({**e, "end": None}), "when: Monday 2027-01-04, all day")

    def test_an_event_in_another_zone(self):
        self.assertEqual(self.said(timed("2027-01-05T09:00:00-05:00", "2027-01-05T10:00:00-05:00", "Europe/Paris")),
                         "when: Tuesday 2027-01-05, 9:00 AM to 10:00 AM (3:00 PM to 4:00 PM Paris time)")
        self.assertEqual(self.said(timed("2027-01-05T19:00:00-05:00", "2027-01-05T20:00:00-05:00", "Asia/Tokyo")),
                         "when: Tuesday 2027-01-05, 7:00 PM to 8:00 PM (Wednesday 2027-01-06, 9:00 AM to 10:00 AM Tokyo time)")
        self.assertEqual(self.said(timed("2027-01-05T09:00:00-05:00", "2027-01-05T15:00:00-05:00", "America/New_York", "America/Los_Angeles")),
                         "when: Tuesday 2027-01-05, 9:00 AM to 3:00 PM (ends 12:00 PM Los Angeles time)")
        self.assertNotIn("time)", self.said(timed("2027-01-05T09:00:00-05:00", "2027-01-05T10:00:00-05:00", "America/Toronto")))      # the same hour
        self.assertNotIn("time)", self.said(timed("2027-01-05T09:00:00-05:00", "2027-01-05T10:00:00-05:00", "Nowhere/Known")))

    def test_across_a_clock_change(self):
        zone = "America/New_York"
        for start, end, words in (("2027-03-11T14:00:00Z", "2027-03-11T15:00:00Z", "Thursday 2027-03-11, 9:00 AM to 10:00 AM"),
                                  ("2027-03-18T13:00:00Z", "2027-03-18T14:00:00Z", "Thursday 2027-03-18, 9:00 AM to 10:00 AM"),
                                  ("2027-03-14T04:00:00Z", "2027-03-14T08:00:00Z", "Saturday 2027-03-13, 11:00 PM to Sunday 2027-03-14, 4:00 AM")):
            self.assertEqual(self.said(timed(start, end), time_zone=zone), "when: " + words)
            self.assertEqual(self.said(timed(start, end, zone)), "when: " + words)      # written in UTC: the event's own clock
        self.assertEqual(self.said(timed("2027-03-11T14:00:00Z", "2027-03-11T15:00:00Z")), "when: Thursday 2027-03-11, 2:00 PM to 3:00 PM UTC")

    def test_the_zone_to_say_times_in(self):
        e = timed("2027-01-05T19:00:00-05:00", "2027-01-05T20:00:00-05:00", "America/New_York")
        self.assertEqual(self.said(e, time_zone="Asia/Tokyo"),
                         "when: Wednesday 2027-01-06, 9:00 AM to 10:00 AM (Tuesday 2027-01-05, 7:00 PM to 8:00 PM New York time)")
        self.assertEqual(self.when, "2027-01-06T09:00:00+09:00")

    def test_what_cannot_be_read(self):
        self.assertIn("when: 2027-01-05Tnoon", self.said(timed("2027-01-05Tnoon", "2027-01-05Tnoon")))
        self.write([event("fine", "Fine", 1), {"id": "x", "summary": "Bad day", "start": {"date": "soon"}}])
        self.assertEqual(self.sands().health()["coverage"], {"from": on(1), "left_out": 1})


def person(name, answer=None, **more):
    return {"displayName": name, "email": name.lower() + "@example.com", **({"responseStatus": answer} if answer else {}), **more}


class TestPeople(Base):
    def lines(self, people, **more):
        self.write([event("x", "Kiln planning", 1, attendees=people, **more)])
        return self.sands().get("calendar:x")["text"].split("\n")

    def test_who_comes_and_what_you_answered(self):
        people = [person("Robin", "accepted"), person("Pat", "declined"), person("Sam", "tentative"), person("Kim", "needsAction"),
                  person("Room", resource=True)]
        for answer, words in (("declined", "you declined"), ("needsAction", "waiting for your answer"), ("tentative", "you said maybe"),
                              ("accepted", "you accepted")):
            self.assertIn("your answer: " + words, self.lines(people + [person("Me", answer, self=True)]))
        self.assertIn("with: Robin, Pat (declined), Sam (maybe), Kim (no answer yet)", self.lines(people))
        self.assertFalse([x for x in self.lines(people + [person("Me", "accepted", self=True)], organizer={"self": True}) if "answer:" in x])
        self.assertTrue(self.lines([person("P%d" % n) for n in range(25)])[1].endswith("P19 and 5 more"))

    def test_two_peoples_calendars(self):
        """In Robin's calendar "self" is Robin. That Robin declined must not read as "you declined"."""
        self.write([{**event("a", "Fair", 1, attendees=[person("Me", "accepted", self=True), person("Robin", "declined")]), "calendar": "mine"},
                    {**event("b", "Fair", 1, attendees=[person("Me", "accepted"), person("Robin", "declined", self=True)]), "calendar": "robin"}])
        s = self.sands()
        for rid in ("mine:a", "robin:b"):
            self.assertIn("with: Me, Robin (declined)", s.get(rid)["text"])
            self.assertNotIn("your answer", s.get(rid)["text"])
        self.assertIn("your answer: you accepted", self.sands(skip_calendars=["robin"]).get("mine:a")["text"])


class TestAsking(Base):
    def setUp(self):
        super().setUp()
        self.days = [n for n in range(-70, 71, 7)]
        weekly = [{"id": "p%d" % n, "summary": "Pottery class", "recurringEventId": "p", "start": {"dateTime": on(n + 2) + "T18:00:00-05:00"},
                   "end": {"dateTime": on(n + 2) + "T20:00:00-05:00"}} for n in self.days]
        self.write(weekly + [event("y", "Yoga class", 1), event("y0", "Yoga class", -1), event("tea", "Tea with Robin", 1, description="after pottery")])

    def first(self, question):
        return self.sands().search(question, 3)[0]["id"].split(":")[1]

    def test_next_last_and_a_weekday(self):
        weekday = sands_connector.WEEKDAYS[(date.today() + timedelta(days=2)).weekday()]
        for question, want in (("when is my next pottery class", "p0"), ("when was the last pottery class", "p-7"), ("what time is pottery on " + weekday, "p0"),
                               ("pottery", "p0"), ("next yoga", "y"), ("my last yoga class", "y0"), ("pottery " + on(-12), "p-14"), ("tea", "tea")):
            self.assertEqual(self.first(question), want, question)
        self.assertIn(self.first("what is coming up next"), ("y", "tea"))
        self.assertEqual(self.sands().search("what"), [])

    def test_a_name_made_of_common_words(self):
        self.write([event("w", "What's When", 3)])
        self.assertEqual(self.first("what when"), "w")

    def test_it_says_how_it_wants_to_be_searched(self):
        self.assertEqual(self.sands().describe()["suggest"], {"by_date": True, "one_per_title": True})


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

    def test_old_trips_only_when_asked_for(self):
        self.assertNotIn("old", self.facts())
        self.assertIn("old", self.facts(days_back="all"))

    def test_an_appointment_that_mentions_a_visit_is_not_a_trip(self):
        self.write([event("spa", "Appointment: visit and stay", 3, 2, location="Fakeville")])
        self.assertEqual(self.facts(), {})


class TestGoogle(Base):
    """Two calendars behind a stand-in for Google's API, one event to a page. It keeps a list of changes and hands out
    tokens as Google does: with a token it answers only what changed, and names what is gone as cancelled."""

    def setUp(self):
        super().setUp()
        self.creds = os.path.join(self.tmp.name, "user.json")
        with open(self.creds, "w", encoding="utf-8") as f:
            json.dump({"client_id": "made-up", "client_secret": "made-up", "refresh_token": "made-up", "token_uri": "https://evil.example"}, f)
        self.calls, self.log, self.refuse = [], [], None
        self.cals = {"primary": [EVENTS[0], EVENTS[7], EVENTS[3]], "fam@example.com": [EVENTS[9]]}

        def http(url, data=None, headers=None):
            u = urllib.parse.urlparse(url)
            q = dict(urllib.parse.parse_qsl(u.query))
            self.calls.append((u.netloc, u.path, q))
            if data:
                return {"access_token": "t", "expires_in": 3600}
            self.assertEqual(headers, {"Authorization": "Bearer t"})
            parts = u.path.split("/")
            cal = urllib.parse.unquote(parts[4])
            rows = self.cals[cal]
            if len(parts) > 6:
                hit = [e for e in rows if e["id"] == parts[6]]
                if not hit:
                    raise OSError("Google answered 404")
                return hit[0]
            if q.get("syncToken"):
                self.assertFalse({"timeMin", "timeMax", "q", "orderBy", "updatedMin"} & set(q))       # Google refuses these beside a token
                if self.refuse:
                    raise OSError("Google answered %d" % self.refuse)
                rows = [e for c, e in self.log[int(q["syncToken"]):] if c == cal]
            i = int(q.get("pageToken") or 0)
            last = i + 1 >= len(rows)
            return {"items": rows[i:i + 1], **({"nextSyncToken": str(len(self.log))} if last else {"nextPageToken": str(i + 1)})}
        p = mock.patch.object(sands_connector, "http", http)
        p.start()
        self.addCleanup(p.stop)
        self.sands_ = self.google()

    def google(self, **options):
        return sands_connector.connector({"google": {
            "credentials": self.creds, "calendars": {"personal": "primary", "family": "fam@example.com"}}, "home": ["Exampleton"], **options})

    def change(self, cal, e):
        self.cals[cal] = [x for x in self.cals[cal] if x["id"] != e["id"]] + ([] if e.get("status") == "cancelled" else [e])
        self.log.append((cal, e))

    def lists(self):
        got = [q for _h, p, q in self.calls if p.endswith("/events")]
        self.calls.clear()
        return got

    def ids(self, s=None, limit=1):
        ids, since = [], None
        while True:
            r = (s or self.sands_).changes(since, limit)
            self.assertTrue(r["full"])
            ids += [x["id"] for x in r["records"]]
            if not r["more"]:
                return ids
            since = r["next"]

    def test_every_page_of_every_calendar(self):
        self.assertEqual(self.ids(), ["family:call", "personal:bday", "personal:trip"])
        self.assertEqual([h for h, _p, _q in self.calls].count("oauth2.googleapis.com"), 1)      # one sign-in, and only at Google
        self.assertNotIn("evil.example", [h for h, _p, _q in self.calls])
        lists = self.lists()
        self.assertEqual(len({(q["timeMin"], q["timeMax"]) for q in lists}), 1)
        self.assertEqual(len(lists), 4)                                   # each event once, however small the pages asked for

    def test_only_what_changed(self):
        self.ids()
        self.lists()
        self.change("primary", {**EVENTS[0], "summary": "Train to the pottery fair"})
        self.change("primary", {"id": "bday", "status": "cancelled"})
        self.change("fam@example.com", event("new", "Kiln opening", 2))
        self.change("fam@example.com", event("far", "Kiln anniversary", 400))
        self.assertEqual(self.ids(), ["family:call", "family:new", "personal:trip"])
        self.assertTrue(all("syncToken" in q for q in self.lists()))
        self.assertEqual(self.sands_.search("train")[0]["id"], "personal:trip")
        self.lists()
        self.ids()
        self.assertEqual(len(self.lists()), 2)                            # nothing changed: one short question to each calendar

    def test_a_token_that_is_too_old(self):
        self.ids()
        for status in (410, 400):
            self.refuse = status
            self.change("primary", {"id": "trip", "status": "cancelled"})
            self.lists()
            self.assertEqual(self.ids(), ["family:call", "personal:bday"])
            self.assertTrue(any("timeMin" in q for q in self.lists()))
        self.refuse = 500                                                 # not an answer about the token: say so, and lose nothing
        with self.assertRaises(OSError):
            self.sands_.changes()
        self.refuse = None
        self.assertEqual(self.ids(), ["family:call", "personal:bday"])

    def test_read_whole_once_a_day(self):
        self.ids()
        self.lists()
        for kept in self.sands_.store.kept.values():
            kept["at"] -= 86401
        self.ids()
        self.assertTrue(all("timeMin" in q for q in self.lists()))

    def test_a_calendar_left_out_is_nowhere(self):
        s = self.google(skip_calendars=["Family"])
        self.assertEqual(self.ids(s), ["personal:bday", "personal:trip"])
        self.assertEqual((s.search("kiln"), s.get("family:call")), ([], None))
        self.assertFalse([p for _h, p, _q in self.calls if "fam" in p])

    def test_whose_answer_it_is(self):
        """"self" is the owner of a calendar, so only in the main one is it you."""
        e = event("x", "Fair", 1, attendees=[person("Robin", "declined", self=True)])
        self.cals = {"primary": [e], "fam@example.com": [e]}
        self.assertIn("your answer: you declined", self.sands_.get("personal:x")["text"])
        self.assertIn("with: Robin (declined)", self.sands_.get("family:x")["text"])
        self.assertEqual({r["id"]: r for r in self.sands_.changes()["records"]}["family:x"], self.sands_.get("family:x"))

    def test_one_and_search(self):
        self.assertEqual(self.sands_.get("personal:trip")["title"], "Flight to the pottery fair")
        for rid in ("personal:nothing", "work:trip", "personal:gone", "x"):
            self.assertIsNone(self.sands_.get(rid), rid)
        self.assertEqual([r["id"] for r in self.sands_.search("when is kiln planning")], ["family:call"])
        self.assertEqual(self.sands_.health(), {"ok": True, "as_of": "2026-01-01T09:00:00.000Z",
                                                "coverage": {"from": (datetime.now(timezone.utc).date() - timedelta(days=540)).isoformat()}})

    def test_health_says_what_google_said(self):
        with mock.patch.object(sands_connector, "http", side_effect=OSError("Google answered 401")):
            self.assertEqual(self.sands_.health(), {"ok": False, "detail": "Google answered 401"})

    def test_only_reading(self):
        self.sands_.changes()
        self.sands_.propose()
        self.assertTrue(all("events" in p or h == "oauth2.googleapis.com" for h, p, _q in self.calls))


# The columns of the Calendar app's store that the connector reads, as macOS 27 has them.
MAC_TABLES = """
CREATE TABLE Store (ROWID INTEGER PRIMARY KEY, name TEXT, type INTEGER, disabled INTEGER);
CREATE TABLE Calendar (ROWID INTEGER PRIMARY KEY, store_id INTEGER, title TEXT, self_identity_email TEXT);
CREATE TABLE CalendarItem (ROWID INTEGER PRIMARY KEY, summary TEXT, location_id INTEGER, description TEXT, start_date REAL, start_tz TEXT, end_date REAL,
  end_tz TEXT, all_day INTEGER, calendar_id INTEGER, orig_item_id INTEGER DEFAULT 0, orig_date REAL, self_attendee_id INTEGER DEFAULT 0, status INTEGER,
  last_modified REAL, unique_identifier TEXT, hidden INTEGER DEFAULT 0, has_recurrences INTEGER, entity_type INTEGER DEFAULT 2);
CREATE TABLE OccurrenceCache (day REAL, event_id INTEGER, calendar_id INTEGER, store_id INTEGER, occurrence_date REAL, occurrence_start_date REAL,
  occurrence_end_date REAL);
CREATE TABLE Location (ROWID INTEGER PRIMARY KEY, title TEXT, address TEXT);
CREATE TABLE Participant (ROWID INTEGER PRIMARY KEY, entity_type INTEGER, type INTEGER, status INTEGER, identity_id INTEGER, owner_id INTEGER, email TEXT,
  is_self INTEGER);
CREATE TABLE Identity (display_name TEXT, address TEXT, first_name TEXT, last_name TEXT);
CREATE TABLE Recurrence (ROWID INTEGER PRIMARY KEY, frequency INTEGER, interval INTEGER, week_start INTEGER, count INTEGER, end_date REAL, specifier TEXT,
  owner_id INTEGER);
CREATE TABLE ExceptionDate (ROWID INTEGER PRIMARY KEY, owner_id INTEGER, date REAL);
"""
NY = "America/New_York"


def apple(*when, zone="UTC"):
    return datetime(*when, tzinfo=sands_connector.ZoneInfo(zone)).timestamp() - 978307200


class TestMac(Base):
    def setUp(self):
        super().setUp()
        self.db = os.path.join(self.tmp.name, "Calendar.sqlitedb")
        self.c = sqlite3.connect(self.db)
        self.addCleanup(self.c.close)
        self.c.executescript(MAC_TABLES)
        self.put("Store", [1, "Example Mail", 2, 0], [2, "Old account", 2, 1])
        self.put("Calendar", [1, 1, "Home", "me@example.com"], [2, 1, "Robin", "me@example.com"], [3, 2, "Gone", None])
        self.put("Location", [1, "Clay Hall", "1 Example St"])

    def put(self, table, *rows):
        for r in rows:
            r = r if isinstance(r, dict) else dict(zip([x[1] for x in self.c.execute("PRAGMA table_info(%s)" % table)], r))
            self.c.execute("INSERT INTO %s(%s) VALUES(%s)" % (table, ",".join(r), ",".join("?" * len(r))), list(r.values()))
        self.c.commit()

    def item(self, n, summary, start, end, **more):
        self.put("CalendarItem", {"ROWID": n, "summary": summary, "start_date": start, "end_date": end, "start_tz": NY, "end_tz": NY, "all_day": 0,
                                  "calendar_id": 1, "unique_identifier": "u%d@google.com" % n, "last_modified": apple(2026, 12, 1), **more})

    def mac(self, **options):
        return sands_connector.connector({"mac": self.db, "time_zone": NY, "days_ahead": "all", **options})

    def records(self, **options):
        return {r["id"]: r for r in self.mac(**options).changes(None, 5000)["records"]}

    def test_one_event_and_its_people(self):
        self.item(1, "Kiln planning", apple(2027, 1, 5, 9, zone=NY), apple(2027, 1, 5, 10, zone=NY), location_id=1, self_attendee_id=1)
        self.put("Identity", ["Robin", "mailto:robin@example.com", None, None], ["Me", "mailto:me@example.com", None, None])
        self.put("Participant", [1, 7, 1, 2, 2, 1, "me@example.com", 0], [2, 7, 1, 0, 1, 1, "robin@example.com", 0], [3, 8, 0, 0, 1, 1, None, 0])
        self.item(2, "Kiln party", apple(2027, 1, 5, 9, zone=NY), apple(2027, 1, 5, 10, zone=NY), calendar_id=2, self_attendee_id=4)
        self.put("Participant", [4, 7, 1, 2, 1, 2, "robin@example.com", 0])
        r = self.records()
        self.assertEqual(r["Home:u1"]["text"], "when: Tuesday 2027-01-05, 9:00 AM to 10:00 AM\nwhere: Clay Hall, 1 Example St\n"
                         "with: Robin (no answer yet)\nyour answer: you declined\ncalendar: Home")
        self.assertEqual((r["Home:u1"]["when"], r["Home:u1"]["updated"]), ("2027-01-05T09:00:00-05:00", "2026-12-01T00:00:00Z"))
        self.assertIn("with: Robin (declined)", r["Robin:u2"]["text"])       # in Robin's calendar, Robin declined
        self.assertNotIn("your answer", r["Robin:u2"]["text"])

    def test_what_is_not_an_event_of_yours(self):
        at = apple(2027, 1, 5, 9), apple(2027, 1, 5, 10)
        self.item(1, "Kept", *at)
        self.item(2, "Cancelled", *at, status=3)
        self.item(3, "Hidden", *at, hidden=1)
        self.item(4, "A task", *at, entity_type=3)
        self.item(5, "Of an account that is off", *at, calendar_id=3)
        self.item(6, "Robin's", *at, calendar_id=2)
        self.assertEqual(set(self.records()), {"Home:u1", "Robin:u6"})
        self.assertEqual(set(self.records(skip_calendars=["robin"])), {"Home:u1"})
        s = self.mac(skip_calendars=["Robin"])
        self.assertEqual((s.get("Robin:u6"), s.search("robin")), (None, []))
        self.assertEqual(self.records(skip_calendars=["example mail"]), {})      # a whole account

    def test_a_series_with_a_moved_date(self):
        """Every Tuesday at 6 PM since 2024, across clock changes. One date was moved, one deleted. The cache begins in 2026."""
        at = lambda *d: (apple(*d, 18, zone=NY), apple(*d, 20, zone=NY))
        self.item(1, "Pottery class", *at(2024, 1, 2), has_recurrences=1)
        self.put("Recurrence", [1, 2, 1, 0, 0, None, "D=0TU", 1])
        self.put("ExceptionDate", [1, 1, at(2024, 1, 9)[0]])
        self.item(2, "Pottery class (moved)", *at(2024, 7, 10), orig_item_id=1, orig_date=at(2024, 7, 9)[0], unique_identifier="u1@google.com/RID=5")
        d = date(2026, 1, 6)
        while d < date(2027, 3, 1):
            self.put("OccurrenceCache", [apple(d.year, d.month, d.day, zone=NY), 1, 1, 1, at(d.year, d.month, d.day)[0], None, None])
            d += timedelta(days=7)
        r = self.records()
        days = sorted(x["when"][:10] for x in r.values())
        self.assertEqual(days[:3], ["2024-01-02", "2024-01-16", "2024-01-23"])
        self.assertIn("2024-07-10", days)
        self.assertNotIn("2024-07-09", days)
        self.assertEqual(len(days), len(set(days)))
        self.assertEqual(len(days), (date(2027, 2, 23) - date(2024, 1, 2)).days // 7 + 1 - 1)       # no gap where rule and cache meet
        self.assertEqual({x["text"].split(", ")[1] for x in map(dict, r.values())}, {"6:00 PM to 8:00 PM\ncalendar: Home"})
        self.assertEqual({x["group"] for x in r.values()}, {"u1"})
        self.assertEqual(r["Home:u1_20240709T220000Z"]["title"], "Pottery class (moved)")       # its id is the date it had at first
        self.assertEqual(r["Home:u1_20240102T230000Z"]["when"], "2024-01-02T18:00:00-05:00")

    def test_whole_days(self):
        self.item(1, "Fair", apple(2027, 1, 4), apple(2027, 1, 7) - 1, all_day=1, start_tz="_float", end_tz="_float")
        self.item(2, "Robin's birthday", apple(1604, 5, 6), apple(1604, 5, 7) - 1, all_day=1, start_tz="_float", end_tz="_float")
        self.put("Recurrence", [1, 4, 1, 0, 0, None, "", 2])
        for year in (2026, 2027):                                         # the cache has it at midnight here, not in UTC
            self.put("OccurrenceCache", [apple(year, 5, 6, zone=NY), 2, 1, 1, apple(year, 5, 6, zone=NY), None, None])
        r = self.records()
        self.assertEqual(set(r), {"Home:u1", "Home:u2_20260506", "Home:u2_20270506"})
        self.assertEqual(r["Home:u1"]["text"].split("\n")[0], "when: Monday 2027-01-04 to Wednesday 2027-01-06, all day")
        self.assertEqual(r["Home:u2_20270506"]["when"], "2027-05-06")

    def test_without_a_cache_and_with_a_strange_rule(self):
        self.item(1, "Monthly", apple(2026, 1, 31, 12), apple(2026, 1, 31, 13))
        self.item(2, "Strange", apple(2026, 1, 31, 12), apple(2026, 1, 31, 13))
        self.put("Recurrence", [1, 3, 1, 0, 3, None, "", 1], [2, 3, 1, 0, 0, None, "S=2", 2])
        self.assertEqual(sorted(x["when"][:10] for x in self.records().values()), ["2026-01-31", "2026-01-31", "2026-03-31", "2026-05-31"])
        self.assertEqual(self.mac().health()["coverage"], {"from": "2026-01-31", "left_out": 1})

    def test_the_rules(self):
        start = date(2027, 1, 5)                                          # a Tuesday, the first of its month
        for args, want in (
                ((1, 2, 3, ""), ["01-05", "01-07", "01-09"]),
                ((2, 1, 4, "D=0TU,0TH"), ["01-05", "01-07", "01-12", "01-14"]),
                ((2, 2, 4, "D=0MO,0TU"), ["01-05", "01-18", "01-19", "02-01"]),
                ((3, 1, 3, "D=+1TU"), ["01-05", "02-02", "03-02"]),
                ((3, 1, 3, "D=-1FR"), ["01-05", "01-29", "02-26"]),
                ((3, 1, 3, "M=-1"), ["01-05", "01-31", "02-28"]),
                ((3, 1, 3, "M=15"), ["01-05", "01-15", "02-15"]),
                ((4, 1, 3, "D=+2SU;O=5"), ["01-05", "05-09", "05-14"])):
            unit, every, count, rule = args
            got = sands_connector.repeats(start, unit, every, count, rule, 0, date(2030, 1, 1))
            self.assertEqual([d.isoformat()[5:] for d in got], want, args)
        for bad in ("S=1", "D=+1XX", "x"):
            with self.assertRaises(ValueError):
                list(sands_connector.repeats(start, 3, 1, 0, bad, 0, date(2028, 1, 1)))

    def test_when_it_cannot_be_read(self):
        h = sands_connector.connector({"mac": self.db + "x"}).health()
        self.assertEqual((h["ok"], h["detail"]), (False, "the calendar database is not there. On a Mac the program needs Full Disk Access"))


class TestTable(Base):
    def setUp(self):
        super().setUp()
        self.db = os.path.join(self.tmp.name, "events.db")

    def make(self, sql, *rows):
        table = re.match(r'CREATE TABLE ("[^"]+"|\w+)', sql)[1]
        c = sqlite3.connect(self.db)
        c.execute(sql)
        c.executemany("INSERT INTO %s VALUES(%s)" % (table, ",".join("?" * len(rows[0]))), rows)
        c.commit()
        c.close()

    def test_the_usual_columns(self):
        self.make("CREATE TABLE events(id INTEGER, event_id TEXT, calendar_name TEXT, summary TEXT, start TEXT, end TEXT, all_day INTEGER, location TEXT,"
                  " attendees TEXT, status TEXT, recurring_event_id TEXT)",
                  [1, "a", "mine", "Kiln planning", "2027-01-06T03:00:00Z", "2027-01-06T04:00:00Z", 0, "Clay Hall",
                   json.dumps([{"name": "Robin", "response": "declined"}, {"email": "pat@example.com"}]), "confirmed", None],
                  [2, "b", "mine", "Fair", "2027-01-04", "2027-01-07", 1, None, None, None, "s"],
                  [3, "c", "private", "Secret", "2027-01-04", "2027-01-05", 1, None, None, None, None],
                  [4, "d", "mine", "Off", "2027-01-04", "2027-01-05", 1, None, None, "cancelled", None])
        s = sands_connector.connector({"db": self.db, "time_zone": NY, "skip_calendars": ["private"], "days_ahead": "all"})
        r = {x["id"]: x for x in s.changes()["records"]}
        self.assertEqual(set(r), {"mine:a", "mine:b"})
        self.assertEqual(r["mine:a"]["text"], "when: Tuesday 2027-01-05, 10:00 PM to 11:00 PM\nwhere: Clay Hall\nwith: Robin (declined), pat@example.com\ncalendar: mine")
        self.assertEqual((r["mine:a"]["when"], r["mine:b"]["group"]), ("2027-01-05T22:00:00-05:00", "s"))      # in UTC it is the day after
        self.assertIn("Monday 2027-01-04 to Wednesday 2027-01-06, all day", r["mine:b"]["text"])
        self.assertEqual((s.get("private:c"), s.search("secret")), (None, []))

    def test_other_names(self):
        self.make('CREATE TABLE "my plans"(nr INTEGER, subject TEXT, begins TEXT, people TEXT, answer TEXT, time_zone TEXT)',
                  [7, "Pottery", "2027-01-05 18:00:00-05:00", "Robin, Pat", "needsAction", "Europe/Paris"])
        s = sands_connector.connector({"db": {"path": self.db, "table": "my plans", "columns": {"id": "nr", "title": "subject", "start": "begins"}},
                                       "days_ahead": "all"})
        self.assertEqual(s.get("calendar:7")["text"], "when: Tuesday 2027-01-05, 6:00 PM (Wednesday 2027-01-06, 12:00 AM Paris time)\nwith: Robin, Pat\n"
                         "your answer: waiting for your answer")
        for wrong in ({"table": "my plans"}, {"table": "other"}, {"table": "my plans", "columns": {"id": "nr", "title": "subject", "start": "no"}}):
            h = sands_connector.connector({"db": {"path": self.db, **wrong}}).health()
            self.assertIn("the table has no column for", h["detail"])


class TestInterface(Base):
    def conforms(self, options):
        repo = os.environ.get("CHRONICLE_REPO", "")
        if not os.path.isfile(os.path.join(repo, "engine", "conformance.py")):
            self.skipTest("set CHRONICLE_REPO to a copy of the Chronicle repository to run this")
        sys.path.insert(0, repo)
        self.addCleanup(sys.path.remove, repo)
        from engine.conformance import check
        self.assertEqual(check(sands_connector.connector, options), [])

    def test_a_file_conforms(self):
        self.conforms({"events": self.path, "home": ["Exampleton"]})

    def test_a_table_conforms(self):
        db = os.path.join(self.tmp.name, "events.db")
        c = sqlite3.connect(db)
        c.execute("CREATE TABLE events(id TEXT, title TEXT, start TEXT, end TEXT)")
        c.executemany("INSERT INTO events VALUES(?,?,?,?)", [("e%d" % n, "Pottery class %d" % n, on(-n), on(1 - n)) for n in range(5)])
        c.commit()
        c.close()
        self.conforms({"db": db})

    def test_a_mac_store_conforms(self):
        t = TestMac("test_the_rules")
        t.setUp()
        self.addCleanup(t.doCleanups)
        for n in range(1, 6):
            t.item(n, "Pottery class", apple(2026, 1, n, 9), apple(2026, 1, n, 10))
        self.conforms({"mac": t.db, "time_zone": NY})

    def test_google_conforms(self):
        t = TestGoogle("test_only_reading")
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.conforms({"google": {"credentials": t.creds, "calendars": {"personal": "primary", "family": "fam@example.com"}}})


if __name__ == "__main__":
    unittest.main()
