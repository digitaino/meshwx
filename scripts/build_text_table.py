#!/usr/bin/env python3
"""Fit a code table for Packed text (docs/MeshWX_v5_Spec.md 8.1, 16.4).

    python3 scripts/build_text_table.py --number 2 --hold-out 2027-01-15 ... CORPUS [CORPUS ...]

A CORPUS is a directory of days, `YYYY-MM-DD/*.TXT`, holding products as EMWIN
delivers them. Every day is run through the bot's own store and text renderers,
so the table is fitted on answers as the bot would send them, and written to
client_data/text_table_<number>.json. Its checksum goes into protocol.json by
hand (v5.packed_text.tables). A shipped table is never changed: phones hold it
by number, so a better one takes the next number.

The held-out days are left out of the fit, and `--report` measures the finished
table on them.

The same input gives the same bytes: everything that decides one is an integer,
and ties are broken by the token itself.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import heapq
import json
import logging
import multiprocessing
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meshcore_weather.protocol import v5  # noqa: E402

OUT = ROOT / "meshcore_weather" / "client_data"
UTC = dt.timezone.utc

SINGLES = [chr(c) for c in range(32, 127)]
ESCAPE, PAD = "\x00", "\x01"            # stand for the two controls while fitting
TOKENS = 4096                           # tokens longer than one character

# A token has to be useful on other days and in other places than the ones it
# was found in.
MIN_DAYS = 6
MIN_OFFICES = 5
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
# A year, a day of a named month, or a report's day and hour (241153Z, FM242300,
# 2412/2512): true once, or once a month.
DATED = re.compile(rf"20\d\d|\b{_MONTH} +\d|\d{{6}}|\d{{3}}Z|FM\d|\d{{4}}/|/\d{{4}}", re.I)
# The same days where they stand in a text.
_DAYS = re.compile(rf"(?P<named>\b{_MONTH} )(?P<d1>\d{{1,2}})(?!\d)"
                   r"|\b(?P<fm>FM(?=\d{6}\b))?(?P<d2>\d\d)(?P<time>\d{4}(?:Z|(?<=FM\d{6}))\b)"
                   r"|\b(?P<d3>\d\d)(?P<h3>\d\d/)(?P<d4>\d\d)(?P<h4>\d\d)\b", re.I)

# Thousandths of the training text each subject may take, so that the many
# METARs do not outweigh the few discussions people read.
SHARES = {"afd": 360, "warning": 270, "hwo": 90, "metar": 80, "taf": 80, "storm": 60, "rain": 50, "space": 10}
TRAIN_CHARS = 8_000_000
# A discussion is cut to what four chunks hold; what comes after is never sent.
SENT_CHARS = 3000
MOMENTS = (6, 12, 18, 24)               # hours UTC at which a day is asked its questions
STATIONS_PER_MOMENT = 150


# -- The bot's answers for one day --------------------------------------------------

_now: "list[dt.datetime | None]" = [None]


class _AnyDatetime(type(dt.datetime)):
    def __instancecheck__(cls, obj):
        return isinstance(obj, dt.datetime)


class _ClockedDatetime(dt.datetime, metaclass=_AnyDatetime):
    @classmethod
    def now(cls, tz=None):
        return _now[0].astimezone(tz) if tz else _now[0].replace(tzinfo=None)


def _set_clock(now: dt.datetime) -> None:
    """The store and the renderers judge age by `datetime.now`: show them the
    moment being asked about."""
    _now[0] = now
    for name, module in list(sys.modules.items()):
        if name.startswith("meshcore_weather") and getattr(module, "datetime", None) in (dt.datetime, _ClockedDatetime):
            module.datetime = _ClockedDatetime


def day_texts(job: "tuple[str, list[str]]") -> "list[tuple[str, str, str, str]]":
    """(day, subject, office, text) of every different answer for one day."""
    day, folders = job
    logging.disable(logging.ERROR)
    from meshcore_weather.core import render_text, services, space_weather
    from meshcore_weather.emwin.fetcher import parse_emwin_file
    from meshcore_weather.geodata import resolver
    from meshcore_weather.parser.weather import WeatherStore
    from meshcore_weather.protocol import broadcaster, v5_builders as b, warnings

    products = {}
    for folder in folders:
        for path in sorted(Path(folder).glob("*.TXT")):
            text = path.read_bytes().decode("utf-8", "replace").strip()
            product = parse_emwin_file(path.name, text, source="sdr")
            if product:
                products[path.name] = product
    products = [products[name] for name in sorted(products)]
    out: dict[tuple[str, str], str] = {}

    def add(subject: str, office: str, text: str | None) -> None:
        text = " ".join((text or "").split())
        if text:
            out.setdefault((subject, text), office)

    for product in products:
        kind, office, raw = product["awips_id"][:3], product["awips_id"][3:], product["raw_text"]
        if kind == "AFD":
            add("afd", office, broadcaster._afd_body(raw))
        elif kind == "HWO":
            for _, segment in services._hwo_segments(raw):
                add("hwo", office, services.hwo_summary(segment))
    b.tables.load()
    resolver.load()
    stations = sorted(s for s in resolver._stations if len(s) == 4 and s[0] in "KP")
    midnight = dt.datetime.fromisoformat(day).replace(tzinfo=UTC)
    for turn, hour in enumerate(MOMENTS):
        now = midnight + dt.timedelta(hours=hour)
        _set_clock(now)
        store = WeatherStore()
        store.ingest([p for p in products if p["timestamp"] <= now], log=False)
        for w in warnings.extract_active_warnings(store):
            ident = b.warning_identity(w)
            if ident is not None:
                add("warning", str(w.get("vtec_office")),
                    " ".join(x for x in (w.get("headline"), w.get("description")) if x))
        for state in sorted(b.tables.states):
            add("storm", state, render_text.storm_reports(
                f"in {state}", services.storm_reports_for(store, state=state), state=state))
            add("rain", state, render_text.rain(f"in {state}", services.rain_for(store, state=state)))
        add("space", "SWPC", space_weather.render(space_weather.space_weather_for(store)))
        # Only the newest collectives, so that a station is not a scan of the whole day.
        store._products = {k: p for k, p in store._products.items()
                           if (p.product_type == "SAH" and now - p.timestamp < dt.timedelta(hours=2))
                           or (p.product_type == "TAF" and now - p.timestamp < dt.timedelta(hours=8))}
        step = max(1, len(stations) // STATIONS_PER_MOMENT)
        for station in stations[(midnight.toordinal() * len(MOMENTS) + turn) % step::step]:
            found = store._find_metar_raw(station)
            if found:
                add("metar", station, f"METAR {found[0]}")
            add("taf", station, services.station_taf(store, station))
    return [(day, subject, office, text) for (subject, text), office in sorted(out.items())]


def corpus_texts(folders: "list[Path]", days: "set[str] | None" = None) -> "list[tuple[str, str, str, str]]":
    """Every day's answers. `days` limits it to those."""
    by_day: dict[str, list[str]] = defaultdict(list)
    for folder in folders:
        for path in sorted(folder.iterdir()):
            if re.fullmatch(r"\d{4}-\d\d-\d\d", path.name) and (days is None or path.name in days):
                by_day[path.name].append(str(path))
    with multiprocessing.get_context("spawn").Pool() as pool:
        return [row for rows in pool.imap(day_texts, sorted(by_day.items())) for row in rows]


def other_days(text: str, shift: int) -> str:
    """`text` with every day of the month moved on by `shift`. A corpus of a
    few days a month would teach the table those days' numbers."""
    def moved(m):
        def day(name):
            return (int(m[name]) + shift - 1) % 31 + 1
        if m["d1"]:
            return f"{m['named']}{day('d1')}"
        if m["d2"]:
            return f"{m['fm'] or ''}{day('d2'):02d}{m['time']}"
        return f"{day('d3'):02d}{m['h3']}{day('d4'):02d}{m['h4']}"
    return _DAYS.sub(moved, text)


def training_rows(rows: "list[tuple[str, str, str, str]]", chars: int = TRAIN_CHARS) -> "list[tuple[str, str, str]]":
    """(day, office, text) to fit on: each subject cut to its share of
    `chars`, taken evenly over the year. A text seen on two days counts once."""
    out = []
    for subject, share in SHARES.items():
        seen, picked = set(), []
        for day, sub, office, text in rows:
            text = text[:SENT_CHARS]
            if sub == subject and text not in seen:
                seen.add(text)
                picked.append((day, office, text))
        have, room = sum(len(t) for _, _, t in picked), chars * share // 1000
        if have > room:
            keep = max(1, len(picked) * room // have)
            picked = [picked[i * len(picked) // keep] for i in range(keep)]
        out += [(day, office, other_days(text, i % 31)) for i, (day, office, text) in enumerate(picked)]
    return out


# -- Fitting ------------------------------------------------------------------------


def candidates(texts: "list[str]", size: int) -> "list[str]":
    """Strings that keep turning up: the commonest neighbouring pair of tokens
    becomes a token, over and over, spaces included, so phrases form."""
    import numpy as np
    ids = {c: i for i, c in enumerate(SINGLES, 1)}          # 0: no token may cross it
    tokens = [""] + SINGLES
    known = set(tokens)
    a = np.array([ids.get(c, 0) for t in texts for c in t + "\n"], dtype=np.int64)
    while len(tokens) <= size + len(SINGLES):
        key = (a[:-1] << 20) | a[1:]
        pairs, seen = np.unique(key[(a[:-1] != 0) & (a[1:] != 0)], return_counts=True)
        used: set[int] = set()
        want = max(8, min(200, len(tokens) // 12))
        done = 0
        for k in np.argsort(-seen, kind="stable")[:600]:
            left, right = int(pairs[k]) >> 20, int(pairs[k]) & 0xFFFFF
            if seen[k] < 6:
                break
            joined = tokens[left] + tokens[right]
            if left in used or right in used or len(joined) > v5.MAX_TOKEN_BYTES or joined in known:
                continue
            used |= {left, right}
            hits = np.flatnonzero((a[:-1] == left) & (a[1:] == right))
            if left == right and len(hits):
                hits = hits[np.insert(np.diff(hits) > 1, 0, True)]
            tokens.append(joined)
            known.add(joined)
            a[hits] = len(tokens) - 1
            a[hits + 1] = -1
            a = a[a >= 0]
            done += 1
            if done >= want or len(tokens) > size + len(SINGLES):
                break
        if not done:
            break
    return [t for t in tokens if len(t) > 1 and not DATED.search(t)]


def _count(job) -> "tuple[Counter, dict, dict]":
    rows, costs = job
    longest, escape = max(map(len, costs)), costs[ESCAPE] + 8
    tokens = {t: n for t, n in costs.items() if t not in (ESCAPE, PAD)}
    used: Counter = Counter()
    days: dict[str, set] = defaultdict(set)
    offices: dict[str, set] = defaultdict(set)
    for day, office, text in rows:
        _, start, at = v5.cheapest_split(text, tokens, longest, escape)
        while at:
            piece = text[start[at]:at]
            at = start[at]
            if piece in tokens:
                used[piece] += 1
                days[piece].add(day)
                offices[piece].add(office)
            else:
                used[ESCAPE] += len(piece.encode("utf-8"))
    return used, dict(days), dict(offices)


def _count_all(pool, rows, costs, parts: int = 32) -> "tuple[Counter, dict, dict]":
    used: Counter = Counter()
    days: dict[str, set] = defaultdict(set)
    offices: dict[str, set] = defaultdict(set)
    for u, d, o in pool.imap(_count, [(rows[i::parts], costs) for i in range(parts)]):
        used.update(u)
        for token, some in d.items():
            days[token] |= some
        for token, some in o.items():
            offices[token] |= some
    return used, days, offices


def code_lengths(freq: "dict[str, int]", limit: int = v5.MAX_CODE_BITS) -> "dict[str, int]":
    """Huffman code lengths of at most `limit` bits. PAD gets the greatest."""
    weights = dict(sorted(freq.items()))
    while True:
        heap = [(n, i, (s,)) for i, (s, n) in enumerate(weights.items())]
        heapq.heapify(heap)
        depth: Counter = Counter()
        order = len(heap)
        while len(heap) > 1:
            a, b = heapq.heappop(heap), heapq.heappop(heap)
            for symbol in a[2] + b[2]:
                depth[symbol] += 1
            heapq.heappush(heap, (a[0] + b[0], order, a[2] + b[2]))
            order += 1
        deepest = max(depth.values())
        if deepest <= limit:
            break
        weights = {s: n // 2 + 1 for s, n in weights.items()}   # flatter, until it fits
    if depth[PAD] < deepest:
        other = min(s for s, n in depth.items() if n == deepest)
        depth[PAD], depth[other] = depth[other], depth[PAD]
    return dict(depth)


def _log2(n: int) -> int:
    """256 times the base 2 logarithm of n, rounded down, without a float."""
    return (n ** 256).bit_length() - 1


def fit(rows: "list[tuple[str, str, str]]", size: int = TOKENS) -> "dict[str, int]":
    """Code lengths of the `size` tokens that save most on `rows`, the single
    characters and the controls. Counting how each token is used in the
    cheapest split changes the lengths, which changes the split: a few rounds
    settle it."""
    pool_tokens = candidates([t for _, _, t in rows], size * 2)
    costs = {t: 11 for t in pool_tokens} | {c: 6 for c in SINGLES} | {ESCAPE: 10}
    singles = SINGLES + [ESCAPE]
    with multiprocessing.get_context("spawn").Pool() as pool:
        # The pool shrinks to `size` over the rounds that choose; the last
        # rounds only recount.
        for keep in (size * 3 // 2, size * 5 // 4, size * 9 // 8, size, None, None):
            used, days, offices = _count_all(pool, rows, costs)
            multi = sorted(t for t in costs if len(t) > 1)
            if keep is not None:
                multi = [t for t in multi if len(days[t]) >= MIN_DAYS and len(offices[t]) >= MIN_OFFICES]
                total = _log2(sum(used.values()))
                alone = {c: total - _log2(used[c] + 1) for c in SINGLES}
                saved = {t: used[t] * (sum(alone[c] for c in t) - total + _log2(used[t])) for t in multi}
                multi = sorted(multi, key=lambda t: (-saved[t], t))[:keep]
            freq = {t: used[t] + 1 for t in multi} | {c: used[c] + 1 for c in singles} | {PAD: 1}
            costs = code_lengths(freq)
    return costs


def table_file(number: int, lengths: "dict[str, int]") -> bytes:
    """The table as shipped: symbols in code order, the controls as "" with
    their positions beside the lists."""
    order = sorted(lengths, key=lambda s: (lengths[s], s == PAD, s))
    doc = {
        "table": number,
        "escape": order.index(ESCAPE),
        "pad": order.index(PAD),
        "bits": [lengths[s] for s in order],
        "tokens": ["" if s in (ESCAPE, PAD) else s for s in order],
    }
    data = (json.dumps(doc, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    v5.TextTable.from_json(data)                # refuses anything a client would
    return data


# -- Measuring ----------------------------------------------------------------------

SEASONS = {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring", 5: "spring",
           6: "summer", 7: "summer", 8: "summer", 9: "autumn", 10: "autumn", 11: "autumn"}


def report(rows, table: "v5.TextTable") -> str:
    """Bits per character on whole texts and characters per full chunk, by
    subject and season, over all days of the month."""
    room = v5.MAX_PACKED_BYTES * 8
    sums: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    for i, (day, subject, _, text) in enumerate(rows):
        text = other_days(text[:SENT_CHARS], i % 31)
        bits = v5.TextParse(table, text, 1 << 40).cost[len(text)]
        for key in ((subject, SEASONS[int(day[5:7])]), (subject, "year")):
            s = sums[key]
            s[0], s[1], s[2] = s[0] + 1, s[1] + len(text), s[2] + bits
    lines = [f"{'subject':8} {'season':7} {'texts':>6} {'chars':>9} {'bits/char':>9} {'chars/chunk':>11}"]
    for (subject, season), (n, chars, bits) in sorted(sums.items()):
        lines.append(f"{subject:8} {season:7} {n:6} {chars:9} {bits / chars:9.2f} {room * chars // bits:11}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("corpus", nargs="+", type=Path)
    ap.add_argument("--number", type=int, required=True, help="the new table's number")
    ap.add_argument("--hold-out", nargs="*", default=[], metavar="DAY", help="days left out of the fit")
    ap.add_argument("--size", type=int, default=TOKENS, help="tokens of more than one character")
    ap.add_argument("--out", type=Path, help="write here instead of into client_data/")
    ap.add_argument("--report", action="store_true", help="measure the table on the held-out days")
    args = ap.parse_args()
    out = (args.out or OUT / f"text_table_{args.number}.json").resolve()
    # No .env and no data directory of a running bot: the texts depend on the corpus alone.
    args.corpus = [c.resolve() for c in args.corpus]
    os.chdir(Path(__file__).resolve().parent)

    held = set(args.hold_out)
    rows = corpus_texts(args.corpus)
    train = training_rows([r for r in rows if r[0] not in held])
    data = table_file(args.number, fit(train, args.size))
    if out.exists() and out.read_bytes() != data:
        print(f"{out.name} exists and differs; a shipped table is never changed. Use the next number.")
        return 1
    out.write_bytes(data)
    table = v5.TextTable.from_json(data)
    print(f"{out.name}: {len(table.tokens)} symbols, codes of {table.bits[0]} to {table.bits[-1]} bits, "
          f"{len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()}")
    if args.report and held:
        print(report([r for r in rows if r[0] in held], table))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
