"""Parsers of the sources (pure functions of the text they got) and the code that fetches them.

A day is a string of 48 characters, one per half hour from 00:00: "0" power on, "1" off, "2" may be off.
A parser gives {queue: {"2026-11-22": "0011..."}}; a queue or a day that the source does not publish is absent.
"""
import gzip
import html
import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import regions

KYIV = ZoneInfo("Europe/Kyiv")
SLOTS = 48
USER_AGENT = "Wattlo-Collector/1.0 (+https://github.com/termit-uanic/wattlo-data)"
# a volunteers' file older than this is not trusted (their script may have stopped)
MAX_FILE_AGE = timedelta(hours=48)


class SourceError(Exception):
    """The source did not give a usable answer (the text is for the log and for the report)."""


class NoSchedule(SourceError):
    """The source answered, but it has no fresh schedule: the operator has not published one, or the mirror is behind.
    Nothing of ours is broken, so it does not fail the run."""


def today_kyiv(now: datetime = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(KYIV).date()


# ---------------------------------------------------------------- bezsvitla.com.ua

_DATE_RE = re.compile(r'data-schedule-date="(\d{4}-\d\d-\d\d)"')
_TODAY_RE = re.compile(r'data-schedule-intervals="([^"]*)"')
_TOMORROW_RE = re.compile(r'data-schedule-tomorrow="([^"]*)"')
_ITEM_RE = re.compile(
    r'\{[^{}]*?"from"\s*:\s*"(\d\d):(\d\d)"[^{}]*?"to"\s*:\s*"(\d\d):(\d\d)"[^{}]*?"state"\s*:\s*"([A-Za-z_]+)"[^{}]*?\}')
_HEADINGS = ("Черга", "Група")  # most regions say "Черга 1.1", Chernivtsi region "Група 1"


def _bz_card(page: str, queue: str):
    """The part of the page with the card of the queue that holds the schedule, or None."""
    for word in _HEADINGS:
        marker = f"<strong>{word} {queue}</strong>"
        i = page.find(marker)
        while i >= 0:
            start = i + len(marker)
            ends = [e for e in (page.find(f"<strong>{w} ", start) for w in _HEADINGS) if e >= 0]
            seg = page[i:min(ends) if ends else len(page)]
            if "data-schedule-intervals" in seg:
                return seg
            i = page.find(marker, start)
    return None


def _bz_intervals(text: str):
    flags = ["0"] * SLOTS
    seen = [False] * SLOTS
    for m in _ITEM_RE.finditer(html.unescape(text)):
        fh, fm, th, tm, state = m.groups()
        a, b = int(fh) * 2 + int(fm) // 30, min(SLOTS, int(th) * 2 + int(tm) // 30)
        for s in range(a, b):
            flags[s] = "0" if state.upper() == "ON" else "1"
            seen[s] = True
    return "".join(flags) if all(seen) else None


def parse_bezsvitla(page: str, queues, today: date):
    out = {}
    for q in queues:
        card = _bz_card(page, q)
        if card is None:
            continue
        m = _DATE_RE.search(card)
        day = date.fromisoformat(m.group(1)) if m else today
        days = {}
        m = _TODAY_RE.search(card)
        if m and (s := _bz_intervals(m.group(1))):
            days[day.isoformat()] = s
        m = _TOMORROW_RE.search(card)
        if m and (s := _bz_intervals(m.group(1))):
            days[(day + timedelta(days=1)).isoformat()] = s
        if days:
            out[q] = days
    return out


# ---------------------------------------------------------------- YASNO

def parse_yasno(text: str, queues):
    data = json.loads(text)
    out = {}
    for q in queues:
        group = data.get(q)
        if not isinstance(group, dict):
            continue
        days = {}
        for key in ("today", "tomorrow"):
            d = group.get(key)
            if not isinstance(d, dict) or "date" not in d:
                continue
            status = d.get("status")
            if status == "NoOutages":
                states = "0" * SLOTS
            elif status == "ScheduleApplies" and d.get("slots"):
                flags = ["0"] * SLOTS
                for slot in d["slots"]:
                    state = {"NotPlanned": "0", "Definite": "1"}.get(slot.get("type"), "2")
                    for k in range(slot["start"] // 30, min(SLOTS, (slot["end"] + 29) // 30)):
                        flags[k] = state
                states = "".join(flags)
            else:
                continue  # WaitingForSchedule, EmergencyShutdowns: no schedule to show
            days[d["date"][:10]] = states
        if days:
            out[q] = days
    return out


# ---------------------------------------------------------------- the volunteers' files

# Checked against poe.pl.ua (the official schedule of Poltava) on all 12 queues: "msecond" is off in the first half of
# the hour and "may be off" in the second; "mfirst" is "may be off" in the first half and on in the second.
_HOUR = {"yes": "00", "no": "11", "maybe": "22", "first": "10", "second": "01", "mfirst": "20", "msecond": "12"}


def parse_mirror(text: str, queues, now: datetime = None):
    """{"lastUpdated": ..., "fact": {"data": {"<unix seconds of the start of the day>": {"GPV1.1": {"1": "yes", ...}}}}}.
    Key "h" is the hour that ends at h:00. A file without a day of today, or older than MAX_FILE_AGE, is refused."""
    now = now or datetime.now(timezone.utc)
    root = json.loads(text)
    updated = root.get("lastUpdated")
    if isinstance(updated, str):
        try:
            updated = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        except ValueError:
            updated = None
    elif isinstance(updated, (int, float)):
        updated = datetime.fromtimestamp(updated, timezone.utc)
    else:
        updated = None
    if updated is not None and now - updated > MAX_FILE_AGE:
        raise NoSchedule(f"file not updated since {updated.isoformat()}")
    data = (root.get("fact") or {}).get("data") or {}
    out = {}
    for key, groups in data.items():
        try:
            day = datetime.fromtimestamp(int(key), timezone.utc).astimezone(KYIV).date().isoformat()
        except ValueError:
            continue
        for q in queues:
            hours = groups.get(f"GPV{q}")
            if not isinstance(hours, dict):
                continue
            out.setdefault(q, {})[day] = "".join(_HOUR.get(hours.get(str(h), ""), "00") for h in range(1, 25))
    if out and today_kyiv(now).isoformat() not in {d for days in out.values() for d in days}:
        raise NoSchedule("the file has no day of today")
    return out


# ---------------------------------------------------------------- Svitlobot (a mirror, JSON per queue)

# "slots" of a day: 24 values, one per hour: 0 power on, 1 off the whole hour, 2 off the first half, 3 off the second
_SVITLOBOT_HOUR = {0: "00", 1: "11", 2: "10", 3: "01"}


def parse_svitlobot_queue(text: str, now: datetime = None):
    """One group file (<region>/<group>.json) -> {day: states}. A day with null slots is not published yet.
    A file whose source has not been updated for MAX_FILE_AGE is refused: the mirror keeps the last week as it was."""
    now = now or datetime.now(timezone.utc)
    root = json.loads(text)
    stamp = root.get("source_updated_at") or root.get("updated_at")
    if isinstance(stamp, str):
        try:
            updated = datetime.fromisoformat(stamp)
        except ValueError:
            updated = None
        if updated is not None and now - updated > MAX_FILE_AGE:
            raise NoSchedule(f"file not updated since {stamp}")
    out = {}
    for d in root.get("days") or []:
        slots = d.get("slots")
        if not isinstance(slots, list) or len(slots) != 24 or not all(s in _SVITLOBOT_HOUR for s in slots):
            continue
        out[d["date"]] = "".join(_SVITLOBOT_HOUR[s] for s in slots)
    return out


# ---------------------------------------------------------------- the public preview of a Telegram channel

_TG_POST_RE = re.compile(r'data-post="[^"]+/(\d+)"(.*?)(?=data-post="|\Z)', re.S)
_TG_TEXT_RE = re.compile(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
_TG_TIME_RE = re.compile(r'<time[^>]*datetime="([^"]+)"')
_TG_DATE_RE = re.compile(r"(\d\d)\.(\d\d)\.(\d{4})")
_TG_LINE_RE = re.compile(r"(?:Черга|Підчерга|Група)\s+(\d+(?:\.\d+)?)\s*:?\s*(.*)", re.I)
_TG_RANGE_RE = re.compile(r"(\d{1,2})(?::(\d\d))?\s*[-–—]\s*(\d{1,2})(?::(\d\d))?")


def _tg_text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def _tg_states(rest: str):
    """The hours of one line ("12-14, 16-18" or "08:30-10:00") -> a day; None if the line gives no hours."""
    ranges = _TG_RANGE_RE.findall(rest)
    if not ranges:
        return "0" * SLOTS if re.search(r"немає|не плануєтьс|не передбачен|відсутн", rest, re.I) else None
    flags = ["0"] * SLOTS
    for h1, m1, h2, m2 in ranges:
        a = int(h1) * 2 + (int(m1) // 30 if m1 else 0)
        b = min(SLOTS, int(h2) * 2 + (int(m2) // 30 if m2 else 0))
        if not 0 <= a < b:
            return None
        for k in range(a, b):
            flags[k] = "1"
    return "".join(flags)


# A post that gives the whole day even if it names only a few queues (those that still have outages)
_TG_WHOLE_DAY_RE = re.compile(r"внесено зміни до графік|буде діяти наступний графік", re.I)
_TG_CANCELLED_RE = re.compile(r"застосування графік\w+ погодинних відключень(?:\s*\(ГПВ\))?\s+скасовано", re.I)


def parse_telegram(page: str, queues, now: datetime = None):
    """The posts of the channel with lines "Черга 2.1: 12-14, 16-18" under a date ("На 20.12.2026 ... "). For every
    date the latest post that has the date wins (the operator reissues the whole schedule when it changes).
    Hours "h1-h2" are the hours without power, "24" ends the day. A post that changes the schedule names only the
    queues that have outages: the others have none. The same for a day whose schedule is cancelled. Any other post
    that lists less than 80% of the queues, and a post without a date, is not a schedule and is skipped."""
    now = now or datetime.now(timezone.utc)
    best = {}  # day -> (posted at, {queue: states})
    for m in _TG_POST_RE.finditer(page):
        body = m.group(2)
        t = _TG_TEXT_RE.search(body)
        when = _TG_TIME_RE.search(body)
        if not t or not when:
            continue
        text = _tg_text(t.group(1))
        d = _TG_DATE_RE.search(text.split("Черга", 1)[0])
        if not d:
            continue
        try:
            day = date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat()
            posted = datetime.fromisoformat(when.group(1))
        except ValueError:
            continue
        found, unread = {}, False
        for line in text.splitlines():
            lm = _TG_LINE_RE.match(line.strip())
            if lm and lm.group(1) in queues:
                states = _tg_states(lm.group(2))
                if states is not None:
                    found[lm.group(1)] = states
                else:
                    unread = True
        whole = len(found) >= 0.8 * len(queues)
        if _TG_CANCELLED_RE.search(text) or (found and not unread and _TG_WHOLE_DAY_RE.search(text)):
            found = {q: found.get(q, "0" * SLOTS) for q in queues}
            whole = True
        if whole and (day not in best or posted >= best[day][0]):
            best[day] = (posted, found)
    out = {}
    for day, (_, found) in best.items():
        for q, states in found.items():
            out.setdefault(q, {})[day] = states
    return out


# ---------------------------------------------------------------- poe.pl.ua

_POE_ROW_RE = re.compile(r'<td class="gpv-q"[^>]*>\s*(\d\.\d)\s*</td>(.*?)</tr>', re.S)
_POE_CELL_RE = re.compile(r'<td class="gpv-c gpv-s(\d)')
POE_URL = "https://www.poe.pl.ua/customs/newgpv-info.php"


def parse_poe(page: str, queues):
    """newgpv-info.php: a table with a row per queue and 48 cells gpv-s1 (on), gpv-s2 (off), gpv-s3 (switching: "may
    be off"). Returns {queue: day}; empty if the day is not published yet."""
    start = page.find('class="gpv-hview')
    start = max(start, 0)
    end = page.find('class="gpv-vview', start)  # the second (vertical) table repeats the first
    table = page[start:end if end >= 0 else len(page)]
    out = {}
    for m in _POE_ROW_RE.finditer(table):
        q = m.group(1)
        if q not in queues or q in out:
            continue
        cells = _POE_CELL_RE.findall(m.group(2))
        if len(cells) == SLOTS:
            out[q] = "".join({"1": "0", "3": "2"}.get(c, "1") for c in cells)
    return out


# ---------------------------------------------------------------- fetching

def http_get(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
    except Exception as e:  # network errors, HTTP errors, timeouts
        raise SourceError(f"{type(e).__name__}: {e}") from e
    text = body.decode("utf-8", "replace")
    if "Just a moment" in text[:5000]:
        raise SourceError("the site asks for a browser check")
    return text


POE_PROXY_HOST = "brd.superproxy.io:44445"


def http_post_poe(url: str, body: str, timeout: int = 40) -> str:
    """POST through a Ukrainian proxy: poe.pl.ua does not answer to the USA. The proxy comes from the environment
    (POE_PROXY_USER, POE_PROXY_PASSWORD, and POE_PROXY_HOST if it is not the default one); without it the source
    is simply not available."""
    user, password = os.environ.get("POE_PROXY_USER"), os.environ.get("POE_PROXY_PASSWORD")
    if not user or not password:
        raise SourceError("no proxy configured")
    host = os.environ.get("POE_PROXY_HOST") or POE_PROXY_HOST
    proxy = f"http://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(password, safe='')}@{host}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"https": proxy, "http": proxy}))
    req = urllib.request.Request(url, data=body.encode(), headers={
        "User-Agent": USER_AGENT, "Accept-Encoding": "gzip", "Content-Type": "application/x-www-form-urlencoded",
        "X-Requested-With": "XMLHttpRequest"})
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
    except Exception as e:  # the message must not carry the proxy address with its password
        raise SourceError(f"proxy request failed: {type(e).__name__}") from e
    return raw.decode("utf-8", "replace")


_POE_MONTHS = ("січня", "лютого", "березня", "квітня", "травня", "червня",
               "липня", "серпня", "вересня", "жовтня", "листопада", "грудня")
_POE_DATE_RE = re.compile(r"(\d{1,2}) (%s) (\d{4})" % "|".join(_POE_MONTHS))


def parse_poe_day(page: str, queues, day: date):
    """The schedule of one day of the answer to a request for that day. The page has a notice block per day
    ("gpvinfodetail"), with the table of that day inside, and it may add the block of the next day: when no outages
    are expected today, the only table on the page is tomorrow's. So only the block of the asked day counts."""
    blocks = page.split('class="gpvinfodetail"')[1:]
    if not blocks:
        return parse_poe(page, queues)
    for block in blocks:
        m = _POE_DATE_RE.search(block)
        if not m or (int(m.group(3)), _POE_MONTHS.index(m.group(2)) + 1, int(m.group(1))) != (day.year, day.month, day.day):
            continue
        if 'class="gpv-hview' in block:
            return parse_poe(block, queues)
        if "не прогнозується" in block:
            return {q: "0" * SLOTS for q in queues}
        return {}
    return {}


def fetch_poe(region: regions.Region, poster, now: datetime):
    """Today and tomorrow, a request each. Today must work; a failed or empty tomorrow is just not there yet."""
    today = today_kyiv(now)
    out = {}
    for offset in (0, 1):
        day = today + timedelta(days=offset)
        body = "seldate=" + urllib.parse.quote('{"date_in":"%s"}' % day.strftime("%d-%m-%Y"))
        try:
            queues = parse_poe_day(poster(POE_URL, body), region.queues, day)
        except SourceError:
            if offset == 0:
                raise
            continue
        for q, states in queues.items():
            out.setdefault(q, {})[day.isoformat()] = states
    return out

SVITLOBOT_RAW = "https://raw.githubusercontent.com/Svitlobot-official/timetables/main/"
TELEGRAM_PREVIEW = "https://t.me/s/"


def fetch_svitlobot(region: regions.Region, getter, now: datetime):
    """A file per queue. Queues that fail are left out; coverage is judged by the caller (MIN_COVERAGE), but if the
    very first requests all fail the source is down."""
    def one(q):
        try:
            return q, parse_svitlobot_queue(getter(f"{SVITLOBOT_RAW}{region.svitlobot}/{q}.json"), now)
        except (SourceError, ValueError, KeyError, TypeError) as e:
            return q, e
    with ThreadPoolExecutor(max_workers=6) as pool:
        got = list(pool.map(one, region.queues))
    out = {q: days for q, days in got if isinstance(days, dict) and days}
    if not out:
        errors = [e for _, e in got if isinstance(e, Exception)]
        answered = [e for e in errors if isinstance(e, NoSchedule)]
        if errors and not answered:
            raise SourceError(str(errors[0]))  # not a single file could be read
        raise NoSchedule(str(answered[0]) if answered else "no queue has a schedule")
    return out


def fetch(source: str, region: regions.Region, getter=http_get, now: datetime = None, poster=http_post_poe):
    """{queue: {day: states}} of the region from the source; raises SourceError."""
    now = now or datetime.now(timezone.utc)
    if source == "bezsvitla":
        text = getter(f"https://bezsvitla.com.ua/{region.slug}")
        return parse_bezsvitla(text, region.queues, today_kyiv(now))
    if source == "poe":
        return fetch_poe(region, poster, now)
    if source == "svitlobot":
        if not region.svitlobot:
            raise SourceError("the region is not in Svitlobot")
        return fetch_svitlobot(region, getter, now)
    if source == "telegram":
        if not region.telegram:
            raise SourceError("no Telegram channel known")
        return parse_telegram(getter(TELEGRAM_PREVIEW + region.telegram), region.queues, now)
    if source == "yasno":
        rid, did = region.yasno
        text = getter(f"https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/{rid}/dsos/{did}/planned-outages")
        return parse_yasno(text, region.queues)
    if source in regions.RAW_BASE:
        return parse_mirror(getter(regions.RAW_BASE[source] + region.data_file), region.queues, now)
    raise SourceError(f"unknown source {source}")
