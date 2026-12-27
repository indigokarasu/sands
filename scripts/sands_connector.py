#!/usr/bin/env python3
"""Sands as a connector: read calendar events from any agent, with or without Chronicle.

One record per event. It only reads: nothing here can create, move or delete an event.
Standard library only.

From a shell (or any agent that can run a command):

    python3 scripts/sands_connector.py search '{"query": "dentist"}' --options '{"events": "/path/to/events.json"}'

From Chronicle, name this file as a connector. The methods are its connector interface,
version 1: https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md

Options, one of:
    events   a file of Google Calendar events: a JSON list, an API answer with "items", or one
             event per line. An event may carry "calendar", the name to show for its calendar.
    google   {"credentials": "/path/to/authorized_user.json", "calendars": {"personal": "primary"}}
             reads the calendars live. The file holds client_id, client_secret and refresh_token,
             as Google's own sign-in tools write it; the calendar.readonly scope is enough.
and:
    skip_calendars          calendars to leave out of everything, by the name they have here
    days_back, days_ahead   how much of the calendar to read (540 and 180)
    home                    places that are not a trip, such as ["Exampleton"]
    propose                 which facts it may suggest for memory: "travel" and "personal"
                            unless set; add "medical" for appointments
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://www.googleapis.com/calendar/v3/calendars/%s/events"
TOKEN = "https://oauth2.googleapis.com/token"
NOT_NEWS = re.compile(r"\b(busy|blocked?|hold|focus|pay ?day|tax(es)?|reminder|ooo|out of office|transit)\b", re.I)
MEDICAL = re.compile(r"\b(doctor|dr\.?|appointment|patient|therapy|therapist|dentist|dental|clinic|hospital|physician|"
                     r"optometrist|sleep study|video visit|lab work)\b", re.I)
TRAVEL = re.compile(r"\b(flight|fly|hotel|trip|stay|vacation|airbnb|travel|check-?in)\b", re.I)
PERSONAL = re.compile(r"\b(birthday|anniversary|celebration|wedding|concert|show|graduation|recital|reunion|funeral)\b", re.I)
KINDS = ("travel", "personal", "medical")


def http(url, data=None, headers=None):
    """One request, JSON back. An error says the status and nothing about the request."""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise OSError("Google answered %d" % e.code) from None


class File:
    """events from a file"""

    def __init__(self, path, skip=()):
        self.path, self.skip = Path(path).expanduser(), set(skip)

    def _all(self):
        text = self.path.read_text(encoding="utf-8")
        try:
            got = json.loads(text)
            got = got.get("items", [got]) if isinstance(got, dict) else got
        except ValueError:
            got = [json.loads(x) for x in text.splitlines() if x.strip()]
        out = {}
        for e in got:
            if e.get("id") and e.get("status") != "cancelled" and e.get("start") and e.get("calendar") not in self.skip:
                out["%s:%s" % (e.get("calendar") or "calendar", e["id"])] = e
        return sorted(out.items())

    def check(self):
        rows = self._all()
        return {"records": len(rows), "as_of": max((str(e.get("updated") or "") for _k, e in rows), default="")}

    def page(self, cursor, limit, first, last):
        rows = [(k, e) for k, e in self._all() if first <= day_of(e) <= last and (not cursor or k > cursor)]
        return rows[:limit], rows[limit - 1][0] if len(rows) > limit else None

    def one(self, rid):
        return dict(self._all()).get(rid)

    def find(self, query, limit, first, last):
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1]
        scored = []
        for k, e in self._all():
            hay, title = json.dumps(e, ensure_ascii=False).lower(), str(e.get("summary") or "").lower()
            n = sum((w in hay) + 2 * (w in title) for w in words)
            if n and first <= day_of(e) <= last:
                scored.append((-n, k, e))
        return [(k, e) for _n, k, e in sorted(scored, key=lambda x: x[:2])[:limit]]


class Google:
    """events from Google Calendar, read live"""

    def __init__(self, options, skip=()):
        self.credentials = Path(options["credentials"]).expanduser()
        cals = options.get("calendars") or {"personal": "primary"}
        cals = cals if isinstance(cals, dict) else {str(c): str(c) for c in cals}
        self.calendars = {k: v for k, v in cals.items() if k not in set(skip)}
        self.token = (None, 0)

    def _get(self, url, **params):
        if self.token[1] < time.time() + 60:
            c = json.loads(self.credentials.read_text(encoding="utf-8"))
            body = {k: c[k] for k in ("client_id", "client_secret", "refresh_token")}
            t = http(TOKEN, urllib.parse.urlencode({**body, "grant_type": "refresh_token"}).encode())
            self.token = (t["access_token"], time.time() + int(t.get("expires_in", 3600)))
        q = "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v}) if params else ""
        return http(url + q, headers={"Authorization": "Bearer " + self.token[0]})

    def _list(self, name, first, last, **params):
        end = (date.fromisoformat(last) + timedelta(days=1)).isoformat()
        r = self._get(API % urllib.parse.quote(self.calendars[name], safe=""), singleEvents="true",
                      timeMin=first + "T00:00:00Z", timeMax=end + "T00:00:00Z", **params)
        got = [("%s:%s" % (name, e["id"]), {**e, "calendar": name}) for e in r.get("items", [])
               if e.get("status") != "cancelled" and e.get("start")]
        return got, r.get("nextPageToken")

    def check(self):
        """Signs in, and looks for the last change of the past month."""
        today, since = date.today(), datetime.now(timezone.utc) - timedelta(days=28)
        seen = [str(e.get("updated") or "") for name in self.calendars for _k, e in self._list(
            name, (today - timedelta(days=365)).isoformat(), (today + timedelta(days=365)).isoformat(),
            maxResults=2500, updatedMin=since.strftime("%Y-%m-%dT%H:%M:%SZ"))[0]]
        return {"as_of": max(seen)} if seen else {}

    def page(self, cursor, limit, first, last):
        """Page by page through one calendar, then the next. The cursor keeps the first page's window."""
        names = sorted(self.calendars)
        at = json.loads(cursor) if cursor else {"calendar": names[0], "first": first, "last": last, "page": None}
        rows, nxt = self._list(at["calendar"], at["first"], at["last"], maxResults=min(limit, 2500), pageToken=at["page"])
        rest = [n for n in names if n > at["calendar"]]
        if nxt:
            return rows, json.dumps({**at, "page": nxt})
        return rows, json.dumps({**at, "calendar": rest[0], "page": None}) if rest else None

    def one(self, rid):
        name, _, eid = rid.partition(":")
        if name not in self.calendars or not eid:
            return None
        try:
            e = self._get((API % urllib.parse.quote(self.calendars[name], safe="")) + "/" + urllib.parse.quote(eid, safe=""))
        except OSError as err:
            if str(err).endswith((" 404", " 410", " 400")):
                return None
            raise
        return None if e.get("status") == "cancelled" else {**e, "calendar": name}

    def find(self, query, limit, first, last):
        out = []
        for name in sorted(self.calendars):
            out += self._list(name, first, last, maxResults=limit, q=query)[0]
        near = date.today().isoformat()
        return sorted(out, key=lambda x: abs((date.fromisoformat(day_of(x[1])) - date.fromisoformat(near)).days))[:limit]


def day_of(e) -> str:
    s = e["start"]
    return str(s.get("date") or s.get("dateTime") or "")[:10]


def last_day(e) -> str:
    """The last day of an event. Google's end date of an all-day event is the day after."""
    end = e.get("end") or {}
    if end.get("date"):
        return max(day_of(e), (date.fromisoformat(end["date"]) - timedelta(days=1)).isoformat())
    return str(end.get("dateTime") or "")[:10] or day_of(e)


def spoken(first, last) -> str:
    return first if last == first else "%s to %s" % (first, last)


class Sands:
    def __init__(self, options):
        if bool(options.get("events")) == bool(options.get("google")):
            raise ValueError("give either events, a file, or google, a sign-in")
        skip = options.get("skip_calendars") or []
        self.store = File(options["events"], skip) if options.get("events") else Google(options["google"], skip)
        self.back, self.ahead = int(options.get("days_back", 540)), int(options.get("days_ahead", 180))
        self.home = [str(h).lower() for h in options.get("home") or []]
        self.kinds = list(options.get("propose") or KINDS[:2])
        if set(self.kinds) - set(KINDS):
            raise ValueError("propose takes %s" % ", ".join(KINDS))

    def _window(self):
        today = datetime.now(timezone.utc).date()
        return (today - timedelta(days=self.back)).isoformat(), (today + timedelta(days=self.ahead)).isoformat()

    @staticmethod
    def _record(rid, e):
        start = e["start"].get("dateTime") or e["start"].get("date")
        end = (e.get("end") or {}).get("dateTime") or last_day(e)
        lines = ["when: %s%s" % (start, " to %s" % end if end != start else "")]
        people = [p.get("displayName") or p.get("email") for p in e.get("attendees") or [] if not p.get("self") and not p.get("resource")]
        for k, v in (("where", e.get("location")), ("with", ", ".join(filter(None, people[:20]))), ("calendar", e.get("calendar"))):
            if v:
                lines.append("%s: %s" % (k, " ".join(str(v).split())))
        note = re.sub(r"<[^>]+>", " ", str(e.get("description") or "")).strip()
        if note:
            lines.append(note[:4000])
        out = {"id": rid, "type": "event", "title": " ".join(str(e.get("summary") or "(no title)").split()),
               "text": "\n".join(lines), "when": start, "source_ref": e.get("calendar")}
        if e.get("recurringEventId"):
            out["group"] = e["recurringEventId"]
        if e.get("updated"):
            out["updated"] = e["updated"]
        if str(e.get("htmlLink") or "").startswith("https://"):
            out["link"] = e["htmlLink"]
        return out

    def describe(self):
        return {"interface": 1, "name": "sands", "version": "1.0", "title": "Calendar",
                "about": "Calendar events, past and planned, with time, place and people.", "record_types": ["event"],
                "supports": ["describe", "health", "get", "search", "changes", "propose"]}

    def health(self):
        return {"ok": True, **{k: v for k, v in self.store.check().items() if v != ""}}

    def get(self, id):
        e = self.store.one(str(id))
        return self._record(str(id), e) if e else None

    def search(self, query, limit=20, type=None):
        if type not in (None, "", "event") or not re.search(r"\w", str(query)):
            return []
        return [self._record(k, e) for k, e in self.store.find(str(query), int(limit), *self._window())]

    def changes(self, since=None, limit=100):
        """Every event of the window: it moves with the calendar, so what left it leaves the list."""
        rows, nxt = self.store.page(since, int(limit), *self._window())
        return {"records": [self._record(k, e) for k, e in rows], "next": nxt, "more": bool(nxt), "full": True}

    # -- facts worth remembering

    def _fact(self, rid, e):
        """What this event says about the user, or None. The rules are in references/chronicle_sync.md."""
        title, where = " ".join(str(e.get("summary") or "").split()), " ".join(str(e.get("location") or "").split())
        first, last = day_of(e), last_day(e)
        declined = any(p.get("self") and p.get("responseStatus") == "declined" for p in e.get("attendees") or [])
        if not title or declined or e.get("recurringEventId") or NOT_NEWS.search(title):
            return None
        away = bool(where) and not any(h in where.lower() for h in self.home)
        place = " at " + where if where else ""
        if MEDICAL.search(title):                       # before travel: "appointment: visit at ..." is not a trip
            kind, attribute, value = "medical", "had_appointment", "%s on %s%s" % (title, spoken(first, last), place)
        elif away and (TRAVEL.search(title) or (last > first and "date" in e["start"])):
            kind, attribute, value = "travel", "traveling_to", "Trip to %s, %s: %s" % (where, spoken(first, last), title)
        elif PERSONAL.search(title):
            kind, attribute, value = "personal", "attended_event", "%s on %s%s" % (title, spoken(first, last), place)
        else:
            return None
        if kind not in self.kinds:
            return None
        return {"subject": "user", "attribute": attribute, "value": value, "record_id": rid, "confidence": 0.6,
                "quote": title, "valid_from": first, "valid_until": last if last > first else None}

    def propose(self, since=None, limit=100):
        rows, nxt = self.store.page(since, int(limit), *self._window())
        return {"facts": [f for f in (self._fact(k, e) for k, e in rows) if f], "next": nxt, "more": bool(nxt)}


def connector(options):
    return Sands(options)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read calendar events as JSON. It never changes one.")
    ap.add_argument("method", choices=["describe", "health", "get", "search", "changes", "propose"])
    ap.add_argument("arguments", nargs="?", default="{}", help='a JSON object, such as {"query": "..."}, {"id": "..."} or {"since": "..."}')
    ap.add_argument("--options", default=os.environ.get("SANDS_CONNECTOR_OPTIONS", "{}"),
                    help='a JSON object, such as {"events": "/path/to/events.json"}; default $SANDS_CONNECTOR_OPTIONS')
    a = ap.parse_args(argv)
    try:
        out = getattr(connector(json.loads(a.options)), a.method)(**json.loads(a.arguments))
    except (OSError, ValueError, TypeError, KeyError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
