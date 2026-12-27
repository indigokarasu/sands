"""The briefing templates, the travel check, the conflict scan and the persistence scripts, on
made-up events. No network: a stand-in for the sign-in helper answers with the events below."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ME, FAMILY, AGENT = "pat@pat-testley.test", "family-cal@group.calendar.google.com", "agent@pat-testley.test"

HELPER = '''
import json, os
DATA = json.load(open(os.environ["FAKE_CALENDAR"]))
class Call:
    def __init__(self, value): self.value = value
    def execute(self): return self.value
class Service:
    def calendarList(self): return self
    def events(self): return self
    def list(self, calendarId=None, timeMin="", timeMax="", **_):
        if calendarId is None:
            return Call({"items": [{"id": c, "accessRole": "owner", "summary": c.split("@")[0]} for c in DATA["events"]]})
        day = lambda e: e["start"].get("dateTime", e["start"].get("date", ""))[:10]
        return Call({"items": [e for e in DATA["events"].get(calendarId, []) if timeMin[:10] <= day(e) < timeMax[:10]]})
def get_service(api, version, scopes, account=None):
    print("signed in as", account)
    if account in DATA["dead"]:
        raise RuntimeError("invalid_grant")
    return Service()
def get_calendar_service(account=None):
    return get_service("calendar", "v3", [], account)
'''


def event(id, day, start, end, title, where="", **more):
    return {"id": id, "summary": title, "location": where, "start": {"dateTime": "%sT%s:00+00:00" % (day, start)},
            "end": {"dateTime": "%sT%s:00+00:00" % (day, end)}, **more}


class Scripts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.data = self.home / "commons/data/ocas-sands"
        self.data.mkdir(parents=True)
        (self.home / "scripts").mkdir()
        for name in ("google_auth.py", "google_auth_mcp.py"):
            (self.home / "scripts" / name).write_text(HELPER)
        (self.data / "config.json").write_text(json.dumps({"primary_calendar_ids": [ME, FAMILY], "default_timezone": "UTC"}))
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp.name, "HERMES_HOME": tmp.name, "OCAS_TIMEZONE": "UTC",
                    "OCAS_OPERATOR_EMAIL": ME, "OCAS_FAMILY_CALENDAR_ID": FAMILY, "FAKE_CALENDAR": str(self.home / "cal.json")}
        self.calendar({})

    def calendar(self, events, dead=()):
        (self.home / "cal.json").write_text(json.dumps({"events": {ME: [], FAMILY: [], **events}, "dead": list(dead)}))

    def run_script(self, path, *args, stdin=None, **env):
        return subprocess.run([sys.executable, str(ROOT / path), *args], capture_output=True, text=True, input=stdin,
                              env={**self.env, **env}, timeout=60)

    def test_help_does_not_sign_in(self):
        for path in ("templates/sands_briefing_morning.py", "templates/sands_briefing_evening.py",
                     "scripts/conflict_scan_template.py", "scripts/travel_check.py", "scripts/persist_brief.py"):
            r = self.run_script(path, "--help")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("usage", r.stdout.lower())
            self.assertNotIn("signed in", r.stdout)

    def test_a_placeholder_stops_a_brief_before_it_signs_in(self):
        for path in ("templates/sands_briefing_morning.py", "templates/sands_briefing_evening.py"):
            for value in ("", "<family-calendar-id>@group.calendar.google.com"):
                r = self.run_script(path, "--dry-run", OCAS_FAMILY_CALENDAR_ID=value)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("ABORT", r.stderr)
                self.assertNotIn("signed in", r.stdout)

    def test_briefs_count_conflicts_on_one_calendar_only(self):
        now = datetime.now(timezone.utc).date()
        for path, day in (("templates/sands_briefing_morning.py", now), ("templates/sands_briefing_evening.py", now + timedelta(days=1))):
            day = day.isoformat()
            mine = [event("a", day, "09:00", "10:00", "Painting"), event("z", day, "12:00", "12:00", "No end time")]
            self.calendar({ME: mine, FAMILY: [event("b", day, "09:00", "10:00", "Robin's class")]})
            r = self.run_script(path, "--dry-run")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Conflicts: 0", r.stdout)       # two people, one hour: not a conflict
            self.assertIn("Zero-dur: 1", r.stdout)        # and no end time is a warning, not a busy day
            self.assertIn("Free hours: 8.0", r.stdout)
            self.calendar({ME: mine + [event("c", day, "09:30", "10:30", "Laundry")]})
            self.assertIn("Conflicts: 1", self.run_script(path, "--dry-run").stdout)

    def test_a_second_account_is_used_only_when_it_is_set(self):
        self.calendar({}, dead=[ME])
        r = self.run_script("templates/sands_briefing_morning.py", "--dry-run")
        self.assertEqual(r.returncode, 1)
        self.assertIn("sign in again", r.stdout)
        r = self.run_script("templates/sands_briefing_morning.py", "--dry-run", OCAS_AGENT_EMAIL=AGENT)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(FALLBACK)", r.stdout)

    def test_travel_check_reports_and_sends_nothing_without_a_key(self):
        self.calendar({ME: [event("a", "2031-03-04", "09:00", "10:00", "Team lunch", "1 Example St, Exampleton")]})
        r = self.run_script("scripts/travel_check.py", "--target", "2031-03-04")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout[r.stdout.index("{"):])
        self.assertEqual(out["degraded"], "google_places_api_key_not_set")
        self.assertEqual([e["summary"] for e in out["events"]], ["Team lunch"])

    def test_travel_legs(self):
        os.environ["HERMES_HOME"] = str(self.home)
        self.addCleanup(os.environ.pop, "HERMES_HOME", None)
        spec = importlib.util.spec_from_file_location("travel_check", ROOT / "scripts/travel_check.py")
        t = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t)
        asked = []
        t.route_minutes = lambda key, a, b, mode, when: asked.append((a, b)) or (12.0, 5000)
        at = lambda h: datetime(2031, 3, 4, h, tzinfo=timezone.utc)
        ev = lambda title, where, h: {"summary": title, "location": where, "start": at(h), "end": at(h + 1), "is_travel": False,
                                      "is_virtual": t.is_virtual_location(where), "is_unlocated": t.is_null_location(where)}
        day = [ev("Call", "Zoom Meeting", 8), ev("One", "1 Example St", 9), ev("Unplaced", "null", 11), ev("Two", "2 Example St", 13)]
        pairs = t.build_pairs(day)                        # the event between the two hides nothing
        self.assertEqual([(p["from"]["summary"], p["to"]["summary"], p["gap_min"]) for p in pairs], [("One", "Two", 180.0)])
        leg = t.first_leg(day, timezone.utc, date(2031, 3, 4))
        self.assertEqual((leg["to"], leg["action"], asked), ("One", "not_evaluated_origin_unresolved", []))
        (self.home / "memories").mkdir()
        notes = self.home / "memories/USER.md"
        notes.write_text("### Snapshot (2031-03-03)\n**Location:** Exampleton\n")
        self.assertEqual(t.first_leg(day, timezone.utc, date(2031, 3, 4))["origin"], "Exampleton")
        notes.write_text("### Snapshot (2031-02-01)\n**Location:** Exampleton\n")    # too old to be an origin
        self.assertIsNone(t.first_leg(day, timezone.utc, date(2031, 3, 4))["origin"])
        os.environ["SANDS_DEPARTURE_ORIGIN"] = "3 Example St"
        self.addCleanup(os.environ.pop, "SANDS_DEPARTURE_ORIGIN", None)
        self.assertEqual(t.first_leg(day, timezone.utc, date(2031, 3, 4))["computed_minutes"], 12.0)
        self.assertEqual(asked[-1], ("3 Example St", "1 Example St"))

    def test_conflict_scan_never_offers_to_move_an_event_with_someone_else(self):
        day = datetime.now(timezone.utc).date().isoformat()
        friend = {"attendees": [{"email": "robin@gmail.com"}, {"email": ME, "self": True}]}
        self.calendar({ME: [event("a", day, "09:00", "10:00", "Morning run", **friend), event("b", day, "09:00", "10:00", "Painting")]})
        found = self.home / "scan.json"
        r = self.run_script("scripts/conflict_scan_template.py", SANDS_SCAN_OUTPUT=str(found))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(found.read_text())["overlaps"][0]
        self.assertEqual({got[k]["title"]: got[k]["flexibility"] for k in ("event_a", "event_b")},
                         {"Morning run": "FIXED", "Painting": "FLEXIBLE"})

    def test_persist_brief_writes_all_four_once(self):
        brief = self.home / "brief.json"
        brief.write_text(json.dumps({"target_date": "2031-03-04", "total_events": 1, "summary_note": "One event."}))
        args = ("scripts/persist_brief.py", "--mode", "morning", "--payload-file", str(brief))
        r = self.run_script(*args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.data / "2031-03-04_morning_brief.json").exists())
        self.assertEqual(len((self.home / "commons/journals/ocas-sands/action.jsonl").read_text().splitlines()), 1)
        self.assertIn("last_morning_brief", json.loads((self.data / "config.json").read_text()))
        self.assertIn("already recorded", self.run_script(*args).stderr)
        self.assertEqual(self.run_script(*args, "--verify-only").returncode, 0)
        brief.write_text(json.dumps({"target_date": "../../elsewhere"}))
        self.assertIn("ABORT", self.run_script(*args).stderr)

    def test_append_takes_any_title_on_standard_input(self):
        log = self.data / "evidence.jsonl"
        log.write_text("")
        r = self.run_script("scripts/append_jsonl.py", str(log), "-", stdin=json.dumps({"title": "🏺 Robin's \"class\""}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(log.read_text())["title"], "🏺 Robin's \"class\"")


if __name__ == "__main__":
    unittest.main()
