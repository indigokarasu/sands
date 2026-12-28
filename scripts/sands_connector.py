#!/usr/bin/env python3
"""Sands as a connector: read calendar events from any agent, with or without Chronicle.

One record per event, with its day and time in words. It only reads: nothing here can create,
move or delete an event. Standard library only.

From a shell (or any agent that can run a command):

    python3 scripts/sands_connector.py search '{"query": "next dentist"}' --options '{"events": "/path/to/events.json"}'

From Chronicle, name this file as a connector. The methods are its connector interface,
version 1: https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md

Options, one of:
    events   a file of Google Calendar events: a JSON list, an API answer with "items", or one
             event per line. An event may carry "calendar", the name to show for its calendar.
    google   {"credentials": "/path/to/authorized_user.json", "calendars": {"personal": "primary"}}
             reads the calendars live. The file holds client_id, client_secret and refresh_token,
             as Google's own sign-in tools write it; the calendar.readonly scope is enough.
    mac      true, or the path of a copy: the Calendar app's own store on a Mac, with the calendars
             of every account in it. No sign-in, but the program needs Full Disk Access.
    db       a SQLite database with one row per event: its path, or {"path": ..., "table": "events",
             "columns": {"title": "subject"}}. The columns are in references/chronicle_sync.md.
and:
    skip_calendars          calendars to leave out of everything, by the name they have here
    days_back, days_ahead   how much of the calendar to read, in days or "all". Everything past
                            and 180 days ahead, but 540 days back with google
    time_zone               the zone to say times in, such as "Europe/Paris". Without it: as the
                            event has them, or this computer's with mac
    home                    places that are not a trip, such as ["Exampleton"]
    propose                 which facts it may suggest for memory: "travel" and "personal"
                            unless set; add "medical" for appointments
"""
import argparse
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://www.googleapis.com/calendar/v3/calendars/%s/events"
TOKEN = "https://oauth2.googleapis.com/token"
MAC = ("~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb", "~/Library/Calendars/Calendar.sqlitedb")
STORES = ("events", "google", "mac", "db")
OPTIONS = {*STORES, "skip_calendars", "days_back", "days_ahead", "time_zone", "home", "propose"}
NOT_NEWS = re.compile(r"\b(busy|blocked?|hold|focus|pay ?day|tax(es)?|reminder|ooo|out of office|transit)\b", re.I)
MEDICAL = re.compile(r"\b(doctor|dr\.?|appointment|patient|therapy|therapist|dentist|dental|clinic|hospital|physician|"
                     r"optometrist|sleep study|video visit|lab work)\b", re.I)
TRAVEL = re.compile(r"\b(flight|fly|hotel|trip|stay|vacation|airbnb|travel|check-?in)\b", re.I)
PERSONAL = re.compile(r"\b(birthday|anniversary|celebration|wedding|concert|show|graduation|recital|reunion|funeral)\b", re.I)
KINDS = ("travel", "personal", "medical")
NEXT = re.compile(r"\b(next|upcoming|coming up|soonest)\b", re.I)
LAST = re.compile(r"\b(last|latest|most recent|previous)\b", re.I)
PLAIN = set("a about all an and any are at be been calendar can coming date day did do does event events find for from had has have "
            "how i in is it last latest list me most my next of on or our past previous recent schedule scheduled show soonest "
            "tell that the their there this time to up upcoming was we were what when where which who will with you your".split())
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ANSWERS = {"accepted": "you accepted", "declined": "you declined", "tentative": "you said maybe", "needsAction": "waiting for your answer"}
OTHERS = {"declined": " (declined)", "tentative": " (maybe)", "needsAction": " (no answer yet)"}
DAY = 86400
NOTE = 30000                         # as much of an event's description as Chronicle can find again
LONG_AGO, FAR_AHEAD = "0001-01-01", "9999-12-31"


def refuse_unknown(given, known, what) -> None:
    """A misspelt skip_calendars must not let a private calendar in."""
    if not isinstance(given, dict):
        raise ValueError("%s must be an object" % what)
    unknown = sorted(set(given) - set(known))
    if unknown:
        raise ValueError("%s: unknown option %s" % (what, ", ".join(map(str, unknown))))


def http(url, data=None, headers=None):
    """One request, JSON back. An error says the status and nothing about the request."""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise OSError("Google answered %d" % e.code) from None


# -- days and times

@lru_cache(maxsize=None)
def zone(name):
    """The time zone with that name, or None: a name nobody knows, or a computer without a list of zones."""
    try:
        return ZoneInfo(name) if name else None
    except (KeyError, ValueError, OSError):
        return None


def moment(side):
    """The start or end of an event as a point in time, or None for a whole day and for what can't be read."""
    s = re.sub(r"\.\d+", "", str((side or {}).get("dateTime") or "").strip())
    try:
        t = datetime.fromisoformat(re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", re.sub(r"[Zz]$", "+00:00", s)))
    except ValueError:
        return None
    return t if t.tzinfo or not zone(side.get("timeZone")) else t.replace(tzinfo=zone(side["timeZone"]))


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


def day_in_words(d) -> str:
    """Tuesday 2027-01-05. A day that is none stays as it is written."""
    try:
        d = d if isinstance(d, date) else date.fromisoformat(d)
        return "%s %s" % (WEEKDAYS[d.weekday()], d.strftime("%Y-%m-%d"))
    except ValueError:
        return str(d)


def clock(t) -> str:
    return "%d:%02d %s" % (t.hour % 12 or 12, t.minute, "PM" if t.hour > 11 else "AM")


def between(a, b, said=None) -> str:
    """Tuesday 2027-01-05, 9:00 AM to 10:00 AM. A day that was already `said` is not said again."""
    out = clock(a) if said == a.date() else "%s, %s" % (day_in_words(a.date()), clock(a))
    if b is None or b == a:
        return out
    return "%s to %s" % (out, clock(b) if b.date() == a.date() else "%s, %s" % (day_in_words(b.date()), clock(b)))


def elsewhere(t, name):
    """The same moment on the clock of the event's own zone, if that clock shows another time.
    UTC names no place: calendars use it when they don't know better."""
    z = zone(name) if name and not re.match(r"(Etc/|UTC$|GMT|Zulu$)", name) else None
    own = t.astimezone(z) if t and t.tzinfo and z else None
    return own if own and own.utcoffset() != t.utcoffset() else None


def time_in_words(e) -> str:
    """When an event is, as people say it: on the calendar's clock, and on the event's own where that differs."""
    start, end = e["start"], e.get("end") or {}
    a, b = moment(start), moment(end)
    if a is None and not start.get("date"):                                # a time nobody can read stays as it is written
        return spoken(str(start.get("dateTime")), str(end.get("dateTime") or start.get("dateTime")))
    if a is None:
        first, last = day_of(e), last_day(e)
        return "%s, all day" % (" to ".join(map(day_in_words, (first, last))) if last > first else day_in_words(first))
    names = [start.get("timeZone"), end.get("timeZone") or start.get("timeZone")]
    there = [elsewhere(a, names[0]), elsewhere(b, names[1])]
    utc = str(start["dateTime"]).endswith(("Z", "z"))
    if utc and there[0]:                                                  # written in UTC: only the event's own clock helps
        return between(there[0], there[1] or b)
    out = between(a, b) + (" UTC" if utc else "")
    place = ["%s time" % n.split("/")[-1].replace("_", " ") if n else "" for n in names]
    if there[0] and (b is None or there[1] and place[0] == place[1]):
        out += " (%s %s)" % (between(there[0], there[1], a.date()), place[0])
    else:
        own = ["%s %s %s" % (w, between(t, None, x.date()), p) for w, t, x, p in zip(("starts", "ends"), there, (a, b), place) if t]
        out += " (%s)" % ", ".join(own) if own else ""
    return out


def on_clock(e, z, local=False):
    """The event with its times on the clock of zone `z`, or of this computer when `local` is set."""
    if not z and not local:
        return e
    out = dict(e)
    for k in ("start", "end"):
        t = moment(e.get(k))
        if t and t.tzinfo:
            out[k] = {**e[k], "dateTime": t.astimezone(z).isoformat()}
    return out


def order(e) -> tuple:
    """(start, end) in seconds, to sort by and to tell what is over. A whole day ends when its last day does."""
    a, b = moment(e["start"]), moment(e.get("end"))
    if a is None:
        try:
            a, b = datetime.fromisoformat(day_of(e)), datetime.fromisoformat(last_day(e)) + timedelta(days=1)
        except ValueError:
            return 0.0, 0.0
    return a.timestamp(), (b or a).timestamp()


def is_calendar(p) -> bool:
    """A shared calendar that is invited itself is not a person."""
    return str(p.get("email") or "").lower().endswith("@group.calendar.google.com")


def text_of(e) -> str:
    """What can be found about an event besides its title."""
    lines = ["when: " + time_in_words(e)]
    people = [p for p in e.get("attendees") or [] if not p.get("resource") and not is_calendar(p)]
    me = [p for p in people if p.get("self") and not e.get("theirs")]
    others = [(p.get("displayName") or p.get("email"), OTHERS.get(p.get("responseStatus"), "")) for p in people if p not in me]
    others = [n + a for n, a in others if n]
    said = next((ANSWERS.get(p.get("responseStatus")) for p in me), None)
    if (e.get("organizer") or {}).get("self"):                            # whoever invites has not been asked
        said = None
    for k, v in (("where", e.get("location")),
                 ("with", ", ".join(others[:20]) + (" and %d more" % (len(others) - 20) if len(others) > 20 else "")),
                 ("your answer", said), ("calendar", e.get("calendar"))):
        if v:
            lines.append("%s: %s" % (k, " ".join(str(v).split())))
    note = html.unescape(re.sub(r"<[^>]+>", " ", str(e.get("description") or ""))).strip()
    return "\n".join(lines + ([note[:NOTE]] if note else []))


def best_first(rows, query, limit, now=None) -> list:
    """The events that match, best first; among equal matches what lies ahead, soonest first, then the past, newest
    first. For "next" and "last" the date decides among all good matches, and the other side comes after."""
    now = time.time() if now is None else now
    ahead, back = bool(NEXT.search(query)), bool(LAST.search(query))
    way = None if ahead == back else "next" if ahead else "last"
    every = [w for w in dict.fromkeys(re.findall(r"\d{4}-\d{2}-\d{2}|\w+", query.lower())) if len(w) > 1]
    words = [w for w in every if w not in PLAIN]
    if not words and not way:
        words = every
    if not words and not way:
        return []
    find = [re.compile(r"(?<!\w)%s%s" % (re.escape(w), "" if len(w) > 3 else r"(?!\w)")).search for w in words]
    found = []
    for rid, e in rows:
        title, body = str(e.get("summary") or "").lower(), text_of(e).lower() if find else ""
        n = sum(3 if f(title) else 1 if f(body) else 0 for f in find)
        if n or not find:
            found.append((n, *order(e), rid, e))
    good = 0.7 * max((x[0] for x in found), default=0)

    def place(x):
        n, start, end, rid, _e = x
        over = end <= now
        if way and n >= good and (not over if way == "next" else start <= now):
            return 0, start if way == "next" else -start, 0, 0, rid
        return 1, -n, over, -start if over else start, rid
    return [(x[3], x[4]) for x in sorted(found, key=place)[:limit]]


# -- the stores

def open_only_to_read(path):
    if not path.is_file():
        raise FileNotFoundError("the calendar database is not there")
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def quoted(name) -> str:
    return '"%s"' % str(name).replace('"', '""')


def columns(c, table) -> set:
    return {r[1] for r in c.execute("PRAGMA table_info(%s)" % quoted(table))}


def people_from(v) -> list:
    """Who comes, from a column: a JSON list of names or of {name, email, response, self}, or names with commas between."""
    try:
        got = json.loads(v) if v else []
    except ValueError:
        got = str(v).split(",")
    out = []
    for p in got if isinstance(got, list) else [got]:
        p = p if isinstance(p, dict) else {"name": str(p).strip()}
        out.append({"displayName": p.get("displayName") or p.get("name"), "email": p.get("email"), "resource": p.get("resource"),
                    "self": p.get("self"), "responseStatus": p.get("responseStatus") or p.get("response")})
    return out


class Held:
    """A store on this computer. It is read whole, and again only when its files change."""
    until = False                    # whether what it holds depends on how far ahead someone looks

    def __init__(self, path, skip=(), clock=None):
        self.path, self.skip, self.zone = Path(path).expanduser(), {str(s).casefold() for s in skip}, clock
        self.kept, self.lock = None, threading.Lock()

    def _skips(self, *names) -> bool:
        return any(str(n or "").casefold() in self.skip for n in names)

    def _files(self):
        for p in (self.path, Path(str(self.path) + "-wal")):
            try:
                s = p.stat()
                yield s.st_mtime_ns, s.st_size
            except OSError:
                yield None

    def _all(self, last) -> dict:
        with self.lock:
            now = (*self._files(), last if self.until else None)
            if not self.kept or self.kept[0] != now:
                self.seen, self.unread, out = set(), 0, {}
                for e in self._read(last):
                    self.seen.add(str(e.get("calendar") or "").casefold())
                    if not e.get("id") or e.get("status") == "cancelled" or not e.get("start") or self._skips(e.get("calendar")):
                        continue
                    try:
                        date.fromisoformat(day_of(e)), date.fromisoformat(last_day(e))
                    except ValueError:                                    # a day nobody can read
                        self.unread += 1
                        continue
                    out["%s:%s" % (e.get("calendar") or "calendar", e["id"])] = e
                self._whose(out.values())
                self.kept = (now, dict(sorted(out.items())))
            return self.kept[1]

    @staticmethod
    def _whose(events) -> None:
        """"self" is the one whose calendar it is. Where a store holds the calendars of two people and doesn't say which of
        them is the user, both are called by name."""
        open_ones = [e for e in events if "theirs" not in e]
        owners = {str(p["email"]).casefold() for e in open_ones for p in e.get("attendees") or []
                  if p.get("self") and p.get("email") and not is_calendar(p)}
        for e in open_ones if len(owners) > 1 else ():
            e["theirs"] = True

    def rows(self, first, last, again=True) -> list:
        return [(k, e) for k, e in self._all(last).items() if last_day(e) >= first and day_of(e) <= last]

    def one(self, rid, last):
        return self._all(last).get(rid)

    def check(self, first, last):
        every, rows = self._all(last), self.rows(first, last)
        days, today = [day_of(e) for _k, e in rows], date.today().isoformat()
        lost = len(self.skip - self.seen)
        left = len(every) - len(rows) + self.unread
        return {"records": len(rows),
                "as_of": max((str(e.get("updated") or "") for _k, e in rows), default="") or max((d for d in days if d <= today), default=""),
                "coverage": {**({"from": min(days)} if days else {}), **({"left_out": left} if left else {})},
                "detail": "%d of the names in skip_calendars match no calendar" % lost if lost else ""}


class File(Held):
    """events from a file"""

    def _read(self, last):
        text = self.path.read_text(encoding="utf-8")
        try:
            got = json.loads(text)
            got = got.get("items", [got]) if isinstance(got, dict) else got
        except ValueError:
            got = [json.loads(x) for x in text.splitlines() if x.strip()]
        return [on_clock(e, self.zone) if e.get("start") else e for e in got]


class Table(Held):
    """events from a SQLite database, one row per event"""
    COLUMNS = {"id": ("event_id", "id"), "calendar": ("calendar_name", "calendar"), "title": ("summary", "title"),
               "start": ("start",), "end": ("end",), "all_day": ("all_day",), "where": ("location", "place"),
               "people": ("attendees", "people", "attendee_names"), "answer": ("answer",), "note": ("description", "notes", "note"),
               "series": ("recurring_event_id", "series"), "time_zone": ("time_zone",), "status": ("status",),
               "link": ("html_link", "link"), "updated": ("updated",)}

    def __init__(self, given, skip=(), clock=None):
        given = given if isinstance(given, dict) else {"path": given}
        refuse_unknown(given, ("path", "table", "columns"), "db")
        self.table, self.names = str(given.get("table") or "events"), given.get("columns") or {}
        refuse_unknown(self.names, self.COLUMNS, "columns")
        super().__init__(given["path"], skip, clock)

    def _read(self, last):
        with closing(open_only_to_read(self.path)) as c:
            have = columns(c, self.table)
            use = {k: self.names.get(k) or next((n for n in usual if n in have), None) for k, usual in self.COLUMNS.items()}
            missing = [k for k, n in use.items() if (n and n not in have) or (not n and k in ("id", "title", "start"))]
            if missing:
                raise ValueError("the table has no column for %s" % ", ".join(missing))
            use = {k: n for k, n in use.items() if n}
            rows = c.execute("SELECT %s FROM %s" % (", ".join(map(quoted, use.values())), quoted(self.table))).fetchall()
        return [self._event(dict(zip(use, r))) for r in rows]

    def _event(self, r):
        first, last = str(r["start"] or "").strip().replace(" ", "T"), str(r.get("end") or "").strip().replace(" ", "T")
        whole = bool(r.get("all_day")) and str(r["all_day"]).lower() not in ("0", "false", "no") or len(first) == 10
        side = lambda s: {"date": s[:10]} if whole else {"dateTime": s, **({"timeZone": r["time_zone"]} if r.get("time_zone") else {})}
        e = {"id": str(r["id"] or ""), "summary": r["title"], "start": side(first) if first else None, "end": side(last) if last else None,
             "location": r.get("where"), "description": r.get("note"), "attendees": people_from(r.get("people")), "calendar": r.get("calendar"),
             "status": r.get("status"), "htmlLink": r.get("link"), "updated": r.get("updated"), "recurringEventId": r.get("series")}
        if r.get("answer"):
            e["attendees"] = [p for p in e["attendees"] if not p.get("self")] + [{"self": True, "responseStatus": r["answer"]}]
        if whole or not first:
            return e
        utc = first[-1:] in "Zz"                                          # in UTC a day can be the wrong one: find a better clock
        return on_clock(e, self.zone or (zone(r.get("time_zone")) if utc else None), utc and not zone(r.get("time_zone")))


RULE_DAY = re.compile(r"([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)$")
CODES = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def repeats(start, unit, every, count, rule, week_start, until):
    """The days of a repeating event from `start` to `until`. `unit` is 1 to 4 for days, weeks, months and years; `rule` is
    Apple's short form: D=+1MO,-1FR for weekdays, M=15 for days of the month, O=9 for months. ValueError for any other."""
    given = dict(p.split("=", 1) for p in (rule or "").split(";") if p)
    days = [RULE_DAY.match(d) for d in given.pop("D", "").split(",") if d]
    dates, months = ([int(x) for x in given.pop(k, "").split(",") if x] for k in "MO")
    if given or None in days or unit not in (1, 2, 3, 4) or (unit == 4 and days and not months):
        raise ValueError("a rule this file does not know")
    days = [(int(d[1] or 0), CODES.index(d[2])) for d in days]
    wanted = {w for _n, w in days}

    def in_month(year, month):
        size = monthrange(year, month)[1]
        hits = {d if d > 0 else size + 1 + d for d in dates} if dates else set(range(1, size + 1)) if days else {start.day}
        if days:
            of = {w: [d for d in range(1, size + 1) if date(year, month, d).weekday() == w] for w in wanted}
            hits &= {d for n, w in days for d in (of[w] if not n else of[w][n - 1:n] if n > 0 else of[w][n:][:1])}
        return [date(year, month, d) for d in sorted(hits) if 1 <= d <= size]

    yield start
    n, step, monday = 1, 0, start - timedelta(days=(start.weekday() - week_start) % 7)
    while True:
        jump = step * max(1, every or 1)
        if unit == 1:
            begin = start + timedelta(days=jump)
            block = [begin] if (not days or begin.weekday() in wanted) and (not dates or begin.day in dates) else []
        elif unit == 2:
            begin = monday + timedelta(days=7 * jump)
            block = [d for d in (begin + timedelta(days=x) for x in range(7)) if d.weekday() in (wanted or {start.weekday()})]
        elif unit == 3:
            year, month = divmod(start.year * 12 + start.month - 1 + jump, 12)
            begin, block = date(year, month + 1, 1), in_month(year, month + 1)
        else:
            begin = date(start.year + jump, 1, 1)
            block = [d for m in sorted(months or [start.month]) for d in in_month(begin.year, m)]
        if begin > until:
            return
        for d in block:
            if start < d <= until and not (unit < 4 and months and d.month not in months):
                n += 1
                if count and n > count:
                    return
                yield d
        step += 1


class Mac(Held):
    """events from the Calendar app's own store on a Mac, with the calendars of every account in it.

    Apple counts seconds from 2001, and stores a whole day as midnight in UTC. Its OccurrenceCache holds every date of a
    repeating event for about two years on either side of today. The dates before that are worked out from the rule, but not
    for what comes back every year without end: nobody asks for a birthday of 1604, which is Apple's year for "unknown"."""
    until = True
    EPOCH = 978307200
    ANSWER = {0: "needsAction", 1: "accepted", 2: "declined", 3: "tentative"}

    def __init__(self, given, skip=(), clock=None):
        usual = [Path(p).expanduser() for p in MAC]
        super().__init__(next((p for p in usual if p.is_file()), usual[0])
                         if given is True else given, skip, clock)

    def _read(self, last):
        with closing(open_only_to_read(self.path)) as c:
            c.execute("BEGIN")                                            # all of it as it is at one moment
            calendars, users = {}, {}
            for n, title, account, user in c.execute(
                    "SELECT c.ROWID, c.title, s.name, %s FROM Calendar c LEFT JOIN Store s ON s.ROWID=c.store_id "
                    "WHERE coalesce(s.disabled, 0)=0" % ("c.self_identity_email" if "self_identity_email" in columns(c, "Calendar") else "NULL")):
                self.seen.update(str(x or "").casefold() for x in (title, account))
                if not self._skips(title, account):
                    calendars[n], users[n] = title or "calendar", str(user or "").casefold()
            items = {i["ROWID"]: i for i in c.execute(
                "SELECT i.ROWID, i.summary, i.description, i.start_date, i.end_date, i.start_tz, i.end_tz, i.all_day, i.calendar_id, "
                "i.orig_item_id, i.orig_date, i.status, i.unique_identifier, i.last_modified, i.self_attendee_id, l.title AS place, l.address "
                "FROM CalendarItem i LEFT JOIN Location l ON l.ROWID=i.location_id "
                "WHERE i.entity_type=2 AND coalesce(i.hidden, 0)=0 AND i.start_date IS NOT NULL") if i["calendar_id"] in calendars}
            people, hosts = {}, set()
            for p in c.execute("SELECT p.ROWID, p.owner_id, p.entity_type, p.type, p.status, p.email, p.is_self, d.display_name, d.address "
                               "FROM Participant p LEFT JOIN Identity d ON d.ROWID=p.identity_id WHERE p.entity_type IN (7, 8)"):
                owner = p["owner_id"]
                if p["entity_type"] == 8:                                 # 8 invites, 7 is invited
                    hosts.update([owner] if p["is_self"] else [])
                elif owner in items:
                    people.setdefault(owner, []).append({
                        "displayName": p["display_name"], "email": p["email"] or re.sub(r"(?i)^mailto:", "", p["address"] or ""),
                        "responseStatus": self.ANSWER.get(p["status"]), "resource": p["type"] in (2, 3),
                        "self": bool(p["is_self"]) or p["ROWID"] == items[owner]["self_attendee_id"]})
            rules = {r["owner_id"]: r for r in c.execute("SELECT * FROM Recurrence")}
            gone, cached = {}, {}
            for sql, into in (("SELECT owner_id, date FROM ExceptionDate", gone),
                              ("SELECT orig_item_id, orig_date FROM CalendarItem WHERE orig_item_id>0 AND orig_date IS NOT NULL", gone),
                              ("SELECT event_id, coalesce(occurrence_start_date, occurrence_date) FROM OccurrenceCache", cached)):
                for n, at in c.execute(sql):
                    into.setdefault(n, set()).add(round(at))
            begins = c.execute("SELECT min(day) FROM OccurrenceCache").fetchone()[0]
        two_years = timedelta(days=730)                                   # without a cache, as far as it would have reached
        until = min(last, (date.today() + two_years).isoformat()) if begins is None else self._utc(begins).date().isoformat()
        recent = time.time() - self.EPOCH - two_years.total_seconds()
        for n, i in items.items():
            uid = re.sub(r"@google\.com$", "", str(i["unique_identifier"] or n).split("/RID=")[0])      # as Google's own ids are
            where, address = i["place"] or "", i["address"] or ""
            e = {"id": uid, "summary": i["summary"], "description": i["description"], "calendar": calendars[i["calendar_id"]],
                 "location": where if address in where else ", ".join(filter(None, (where, address))),
                 "attendees": people.get(n), "theirs": self._theirs(people.get(n), users[i["calendar_id"]]),
                 "organizer": {"self": n in hosts}, "status": "cancelled" if i["status"] == 3 else None,
                 "updated": self._utc(i["last_modified"]).strftime("%Y-%m-%dT%H:%M:%SZ") if i["last_modified"] else None}
            if i["orig_item_id"] or n in rules:
                e["recurringEventId"] = uid
            if n not in rules:
                yield self._on(e, i, i["start_date"], i["orig_date"] if i["orig_item_id"] else None)
                continue
            dates = {self._midnight(at) if i["all_day"] else at for at in cached.get(n, ())}
            yearly = rules[n]["frequency"] == 4 and rules[n]["end_date"] is None and not rules[n]["count"]
            try:
                if begins is None or not yearly:
                    dates |= {at for at in self._by_rule(i, rules[n], until) if at >= recent or not yearly}
            except ValueError:
                dates.add(round(i["start_date"]))
                self.unread += 1
            for at in sorted(dates - gone.get(n, set())):
                yield self._on(e, i, at, at)

    @staticmethod
    def _theirs(people, user) -> bool:
        """Whether the one whose calendar it is, is somebody else than the user of this Mac."""
        return any(p["self"] and p["email"] and user and p["email"].casefold() != user for p in people or [])

    def _utc(self, at):
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=at + self.EPOCH)

    def _midnight(self, at):
        """The cache has a whole day begin at midnight on this computer's clock; its event has it in UTC."""
        off = self._utc(at).astimezone(self.zone).utcoffset().total_seconds()
        return round((at + off) / DAY) * DAY

    def _by_rule(self, i, rule, until) -> set:
        """The dates of a series up to the day `until`, in Apple's seconds. It keeps to the clock of the event's own zone."""
        z = None if i["all_day"] else zone(i["start_tz"]) or timezone.utc
        first = self._utc(i["start_date"]) if z is None else self._utc(i["start_date"]).astimezone(z)
        out = set()
        for d in repeats(first.date(), rule["frequency"], rule["interval"], rule["count"], rule["specifier"],
                         ((rule["week_start"] or 1) - 1) % 7, date.fromisoformat(until)):
            at = round(datetime.combine(d, first.time(), first.tzinfo).timestamp() - self.EPOCH)
            if rule["end_date"] is not None and at > rule["end_date"]:
                break
            out.add(at)
        return out

    def _on(self, e, i, at, named):
        """One date of an event. `named` is the time that the calendar first had for it, which stays when it is moved."""
        begin, e = self._utc(at), dict(e)
        if named is not None:
            e["id"] += self._utc(named).strftime("_%Y%m%d" if i["all_day"] else "_%Y%m%dT%H%M%SZ")
        length = (i["end_date"] or i["start_date"]) - i["start_date"]
        if i["all_day"]:
            return {**e, "start": {"date": begin.date().isoformat()},
                    "end": {"date": (begin.date() + timedelta(days=max(1, round(length / DAY)))).isoformat()}}
        side = lambda t, name: {"dateTime": t.isoformat(), "timeZone": name}
        end = begin + timedelta(seconds=round(length))
        return on_clock({**e, "start": side(begin, i["start_tz"]), "end": side(end, i["end_tz"] or i["start_tz"])}, self.zone, True)


class Google:
    """events from Google Calendar, read live.

    A calendar is read whole once a day. In between, a program that keeps running asks only for what changed since."""

    def __init__(self, options, skip=(), clock=None):
        refuse_unknown(options, ("credentials", "calendars"), "google")
        self.credentials = Path(options["credentials"]).expanduser()
        cals = options.get("calendars") or {"personal": "primary"}
        cals = cals if isinstance(cals, dict) else {str(c): str(c) for c in cals}
        skip = {str(s).casefold() for s in skip}
        self.calendars = {k: v for k, v in cals.items() if str(k).casefold() not in skip}
        self.lost = len(skip - {str(k).casefold() for k in cals})
        self.zone, self.token, self.kept, self.lock = clock, (None, 0), {}, threading.RLock()

    def _get(self, url, **params):
        with self.lock:
            if self.token[1] < time.time() + 60:
                c = json.loads(self.credentials.read_text(encoding="utf-8"))
                body = {k: c[k] for k in ("client_id", "client_secret", "refresh_token")}
                t = http(TOKEN, urllib.parse.urlencode({**body, "grant_type": "refresh_token"}).encode())
                self.token = (t["access_token"], time.time() + int(t.get("expires_in", 3600)))
        q = "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v}) if params else ""
        return http(url + q, headers={"Authorization": "Bearer " + self.token[0]})

    def _list(self, name, **params):
        """Every page of a list: (events, the token that asks for what changes from here on)."""
        out, page = [], None
        while True:
            r = self._get(API % urllib.parse.quote(self.calendars[name], safe=""), singleEvents="true", maxResults=2500, pageToken=page, **params)
            out, page = out + r.get("items", []), r.get("nextPageToken")
            if not page:
                return out, r.get("nextSyncToken")

    def _event(self, name, e):
        """In a calendar other than the user's main one, "self" may be someone else: whoever it belongs to."""
        return {**on_clock(e, self.zone), "calendar": name, **({} if self.calendars[name] == "primary" else {"theirs": True})}

    def _now(self, name, first, last) -> dict:
        """The events of one calendar as they are at this moment."""
        kept, now = self.kept.get(name), time.time()
        rows = None
        if kept and kept["token"] and now - kept["at"] < DAY and kept["first"] <= first and last <= kept["last"]:
            try:
                changed, token = self._list(name, syncToken=kept["token"])
                rows, at, (first, last) = dict(kept["rows"]), kept["at"], (kept["first"], kept["last"])
            except OSError as err:
                if not str(err).endswith((" 410", " 400")):               # Google no longer knows the token: start over
                    raise
        if rows is None:
            rows, at, last = {}, now, (date.fromisoformat(last) + timedelta(days=2)).isoformat()          # room for the day to change
            changed, token = self._list(name, timeMin="" if first == LONG_AGO else first + "T00:00:00Z", timeMax=last + "T23:59:59Z")
        for e in changed:
            if e.get("status") == "cancelled" or not e.get("start"):
                rows.pop(e["id"], None)
            else:
                rows[e["id"]] = self._event(name, e)
        self.kept[name] = {"rows": rows, "token": token or (kept or {}).get("token"), "at": at, "first": first, "last": last}
        return rows

    def rows(self, first, last, again=True) -> list:
        """`again`: ask Google. Without it, the later pages of one listing come from what the first page read."""
        with self.lock:
            if again or set(self.kept) != set(self.calendars):
                for name in self.calendars:
                    self._now(name, first, last)
            every = {"%s:%s" % (name, k): e for name in self.calendars for k, e in self.kept[name]["rows"].items()}
        return [(k, e) for k, e in sorted(every.items()) if last_day(e) >= first and day_of(e) <= last]

    def one(self, rid, last):
        name, _, eid = rid.partition(":")
        if name not in self.calendars or not eid:
            return None
        try:
            e = self._get((API % urllib.parse.quote(self.calendars[name], safe="")) + "/" + urllib.parse.quote(eid, safe=""))
        except OSError as err:
            if str(err).endswith((" 404", " 410", " 400")):
                return None
            raise
        return None if e.get("status") == "cancelled" or not e.get("start") else self._event(name, e)

    def check(self, first, last):
        """Signs in, and looks for the last change of the past month."""
        today, since = date.today(), datetime.now(timezone.utc) - timedelta(days=28)
        seen = [str(e.get("updated") or "") for name in self.calendars for e in self._list(
            name, timeMin=(today - timedelta(days=365)).isoformat() + "T00:00:00Z", timeMax=(today + timedelta(days=365)).isoformat() + "T00:00:00Z",
            updatedMin=since.strftime("%Y-%m-%dT%H:%M:%SZ"))[0]]
        return {"as_of": max(seen, default=""), "coverage": {} if first == LONG_AGO else {"from": first},
                "detail": "%d of the names in skip_calendars match no calendar" % self.lost if self.lost else ""}


def days(value, option, usual):
    """A number of days, or None for "all"."""
    value = usual if value is None else value
    if value == "all":
        return None
    try:
        if isinstance(value, bool) or int(value) < 0:
            raise ValueError
        return min(int(value), 700000)                                    # before the year 1 there is no date
    except (TypeError, ValueError):
        raise ValueError('%s takes a number of days, or "all"' % option) from None


class Sands:
    def __init__(self, options):
        refuse_unknown(options, OPTIONS, "the options")
        given = [k for k in STORES if options.get(k)]
        if len(given) != 1:
            raise ValueError("give one of %s" % ", ".join(STORES))
        live, clock, skip = given == ["google"], zone(options.get("time_zone")), options.get("skip_calendars") or []
        if options.get("time_zone") and not clock:
            raise ValueError("time_zone is not a zone this computer knows")
        skip = [skip] if isinstance(skip, str) else skip
        self.store = {"events": File, "google": Google, "mac": Mac, "db": Table}[given[0]](options[given[0]], skip, clock)
        self.back = days(options.get("days_back"), "days_back", 540 if live else "all")
        self.ahead = days(options.get("days_ahead"), "days_ahead", 180)
        if live and self.ahead is None:
            raise ValueError("days_ahead takes a number with google: a repeating event has no end there")
        self.recent = days(options.get("days_back"), "days_back", 540)      # nobody wants to review the trips of ten years
        self.home = [str(h).lower() for h in options.get("home") or []]
        self.kinds = list(options.get("propose") or KINDS[:2])
        if set(self.kinds) - set(KINDS):
            raise ValueError("propose takes %s" % ", ".join(KINDS))

    def _window(self, back=None):
        today = datetime.now(timezone.utc).date()
        back = self.back if back is None else back
        return (LONG_AGO if back is None else (today - timedelta(days=back)).isoformat(),
                FAR_AHEAD if self.ahead is None else (today + timedelta(days=self.ahead)).isoformat())

    def _page(self, since, limit, window):
        """One page of events by id, and the id to go on from."""
        rows = [x for x in self.store.rows(*window, not since) if not since or x[0] > since]
        return rows[:limit], rows[limit - 1][0] if len(rows) > limit else None

    @staticmethod
    def _record(rid, e):
        out = {"id": rid, "type": "event", "title": " ".join(str(e.get("summary") or "(no title)").split()),
               "text": text_of(e), "when": e["start"].get("dateTime") or e["start"].get("date"), "source_ref": e.get("calendar")}
        if e.get("recurringEventId"):
            out["group"] = e["recurringEventId"]
        if e.get("updated"):
            out["updated"] = e["updated"]
        if str(e.get("htmlLink") or "").startswith("https://"):
            out["link"] = e["htmlLink"]
        return out

    def describe(self):
        return {"interface": 1, "name": "sands", "version": "1.1", "title": "Calendar",
                "about": "Calendar events, past and planned, with time, place and people.", "record_types": ["event"],
                "supports": ["describe", "health", "get", "search", "changes", "propose"],
                "suggest": {"by_date": True, "one_per_title": True}}

    def health(self):
        try:
            return {"ok": True, **{k: v for k, v in self.store.check(*self._window()).items() if v not in ("", {})}}
        except (OSError, sqlite3.Error, ValueError) as e:
            why = str(e) if str(e).startswith(("Google answered", "the calendar database", "the table")) else "the calendar could not be read"
            return {"ok": False, "detail": why + (". On a Mac the program needs Full Disk Access" if isinstance(self.store, Mac) else "")}

    def get(self, id):
        e = self.store.one(str(id), self._window()[1])
        return self._record(str(id), e) if e else None

    def search(self, query, limit=20, type=None):
        if type not in (None, "", "event") or not re.search(r"\w", str(query)):
            return []
        return [self._record(k, e) for k, e in best_first(self.store.rows(*self._window()), str(query), int(limit))]

    def changes(self, since=None, limit=100):
        """Every event of the window: it moves with the calendar, so what left it leaves the list."""
        rows, nxt = self._page(since, int(limit), self._window())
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
        rows, nxt = self._page(since, int(limit), self._window(self.recent))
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
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
