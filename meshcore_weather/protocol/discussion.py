"""The text of a forecast discussion reply (`>afd`).

A reply holds an excerpt: about 1,190 characters as Text, about 2,000 as
Packed text (spec 8). An office's key messages are what a phone shows first,
and most offices write them first. Some do not: an update or "what has
changed" comes before them, or they sit inside a previous discussion sent
again. When the excerpt would lose them, the office's section that holds them
goes first and the rest follows in the office's order.

Every word sent is the office's own. Only the order of its sections changes,
and only when the key messages would otherwise be cut; the one thing added is
the office's own section mark, `&&`, where a moved section has none.
"""

from __future__ import annotations

import re
from collections.abc import Callable

# The line that opens the list. With a leading full stop it is a section
# heading and may carry more (`.KEY MESSAGES, Issued 917 PM MST ...`, a region
# name after the dots). Without one it stands alone on its line:
# `KEY MESSAGES...`, `Key Messages:`, `Key Points:`, or `KEY MESSAGES` in
# capitals. Never `.KEY MESSAGE 1...`, which heads one message's detail
# further down, and never a sentence that wraps so a line begins with the
# words.
_OPENING = re.compile(
    r"^(?:\.(?i:key (?:messages|points))\s*(?:[.:,/(]|$)"
    r"|(?i:key (?:messages|points))\s*(?:\.\.\.|:)$"
    r"|KEY (?:MESSAGES|POINTS)$)")
# What a point of the list begins with: a dash, a star, a bullet or a number.
_POINT = re.compile(r"^(?:[-*•]|[0-9]{1,2}\.?\))|^[0-9]{1,2}\.(?:\s|$)")
# A heading is a full stop and a name: `.SHORT TERM...`. Some offices put a
# time first: `.12Z AVIATION...`. A wrapped `.10" of precipitation` is neither.
_HEADING = re.compile(r"^\.(?:[A-Za-z]|[0-9][0-9/]*Z?\s+[A-Z])")
# A list under one of these is for pilots, mariners or fire crews, not the
# office's key messages. The app's reader refuses the same sections.
_SPECIALIST = re.compile(r"\b(?:AVIATION|MARINE|FIRE|BEACH|HYDROLOGY)\b", re.IGNORECASE)
# The same without a full stop, as offices write them inside a previous
# discussion: `AVIATION (00Z TAFs)...`, `AVIATION 23/18Z TAFs...`, `Marine:`.
_BARE_SPECIALIST = re.compile(
    r"^(?:[0-9]\S*\s+)?(?:AVIATION|MARINE|FIRE|BEACH|HYDROLOGY)\b[^.]{0,60}(?:\.\.\.|:)", re.IGNORECASE)
_PREVIOUS = re.compile(r"^\.?PREV(?:IOUS)? DISCUSSION", re.IGNORECASE)
# `DISCUSSION...`, `SHORT TERM...`: a heading with no full stop before it.
# Not a station's line in the pilots' section (`KMFR...VFR`).
_BARE_HEADING = re.compile(r"^(?![KPT][A-Z]{3}\.)[A-Z][A-Z ,&/]{3,}(?:\s*\([^)]*\))?\.\.\.")
# What else ends a list that has no `&&`, in the forms the app's reader knows.
_LIST_END = re.compile(
    r"^(?:(?:Near|Short|Long) Term\b[^.]{0,60}\.\.\.|(?:Discussion|Synopsis)(?:\.\.\.|:))", re.IGNORECASE)
_SECTION_END = "&&"
_HEADER_LINES = 30
# How much text may stand between the line that names a previous discussion
# and its key messages for that line to come along.
_PREVIOUS_ROOM = 300


def _is_heading(line: str) -> bool:
    return bool(_HEADING.match(line))


def _is_note(line: str) -> bool:
    """`...New AVIATION...`, `..Updated Aviation Discussion...`: a line to
    other offices about what changed."""
    return line.startswith("..")


def _ends_section(line: str) -> bool:
    return line.endswith(_SECTION_END)


def _ends_list(line: str) -> bool:
    return bool(_ends_section(line) or _BARE_HEADING.match(line) or _LIST_END.match(line))


def _is_specialist(heading: str) -> bool:
    """Is this dotted heading's name one for pilots, mariners or fire crews?
    The name ends at the dots: `.UPDATE...Updated aviation discussion.` is an
    update."""
    name = heading.lstrip(".").split("..")[0]
    return bool(_SPECIALIST.search(name))


def _lines(raw: str) -> list[str]:
    """The product's lines without its header. The text starts at the first
    dotted line that is not the product's title. Key messages written before
    any such line start it instead (an office writing for another puts
    `Key Points:` there), from the first heading above them if there is one
    (Missoula: `.DISCUSSION...`, then `KEY MESSAGES:`)."""
    lines = [line.strip() for line in raw.splitlines()]
    start = 0
    for i, line in enumerate(lines[:_HEADER_LINES]):
        if line.startswith(".") and "DISCUSSION" not in line.upper():
            start = i
            break
        if _OPENING.match(line):
            start = next((j for j in range(i) if _is_heading(lines[j])), i)
            break
    return lines[start:]


def _join(lines: list[str]) -> str:
    return " ".join(line for line in lines if line and not line.startswith("$$"))


def _part_start(lines: list[str], at: int, floor: int) -> int:
    """The first line of the part that moves with the list opening at `at`.
    A discussion sent again says so above its key messages:
    `.PREV DISCUSSION... /Issued 343 PM PST .../` (the phone ages the points
    by that time) or `.PREV DISCUSSION [159 PM]...` (a person can read it).
    That line comes along, with the little that may stand between."""
    for i in range(at - 1, floor - 1, -1):
        if _PREVIOUS.match(lines[i]):
            return i if len(_join(lines[i + 1:at])) <= _PREVIOUS_ROOM else at
        if _is_heading(lines[i]):
            break
    return at


def _key_part(lines: list[str]) -> tuple[int, int, int] | None:
    """Where the key messages are: the first line of the part to move, the
    line after the list, and the line after the office's section. None when
    the office wrote none, or wrote them where they speak for one section
    only."""
    # Below the last `$$` are the forecasters' credits (`KEY MESSAGES...ILM`).
    # A `$$` with a section after it is not the end (Juneau, after an update).
    last_heading = max((i for i, line in enumerate(lines) if _is_heading(line)), default=-1)
    stop = next((i for i in range(last_heading + 1, len(lines)) if lines[i].startswith("$$")), len(lines))
    heading = None              # the dotted heading in force
    bare_specialist = False     # under a bare `AVIATION...` or `MARINE...`
    floor = 0                   # first line of the office's section
    for at in range(stop):
        line = lines[at]
        if _ends_section(line):
            heading, bare_specialist, floor = None, False, at + 1
            continue
        if not _OPENING.match(line):
            if _is_heading(line):
                heading, bare_specialist = line, False
            elif _BARE_SPECIALIST.match(line):
                bare_specialist = True
            elif _BARE_HEADING.match(line):
                bare_specialist = False
            continue
        own_section = line.startswith(".")
        if own_section:
            heading, bare_specialist = line, False
        elif bare_specialist or (heading is not None and _is_specialist(heading)):
            continue
        elif heading is not None and not _PREVIOUS.match(heading):
            # Under a forecast section, as Anchorage writes them for one of
            # its two regions: moved to the front they would read as the
            # whole office's.
            continue
        end = stop
        for i in range(at + 1, stop):
            if _ends_section(lines[i]):
                end = i + 1
                break
            if lines[i].startswith("$$") or (own_section and _is_heading(lines[i])):
                end = i
                break
        list_end = next((i for i in range(at + 1, end) if _ends_list(lines[i])), end)
        if not any(_POINT.match(lines[i]) for i in range(at + 1, list_end)):
            continue            # a heading with no list under it
        return _part_start(lines, at, floor), list_end, end
    return None


def _closed(lines: list[str]) -> list[str]:
    """`lines` ending in the office's section mark, so the part does not run
    into what now follows it."""
    last = next((line for line in reversed(lines) if line), "")
    return lines if not last or _ends_section(last) else lines + [_SECTION_END]


def body(raw: str) -> str:
    """The discussion without its product header, whole and in the office's
    order, its lines joined."""
    return _join(_lines(raw))


def reply_text(raw: str, reach: Callable[[str], int]) -> str:
    """The text to send: the discussion in the office's order when the reply
    holds its key messages whole (or it has none), else the key messages
    first. `reach(text)` is how many characters of `text`, whitespace
    collapsed, the reply holds."""
    lines = _lines(raw)
    whole = _join(lines)
    part = _key_part(lines)
    if part is None:
        return whole
    first, list_end, end = part
    # Notes to other offices at the very top stay there: a phone drops them.
    top = next((i for i, line in enumerate(lines[:first]) if line and not _is_note(line)), first)
    notes, before = lines[:top], lines[top:first]
    if not _join(before):
        return whole                                    # already first
    held = " ".join(_join(lines[:list_end]).split()).removesuffix(_SECTION_END).rstrip()
    if len(held) <= reach(whole):
        return whole                                    # the reply holds them as written
    # The office's whole section moves, so a list inside a previous discussion
    # keeps the `DISCUSSION...` line after it: a phone ends the list there.
    return _join(notes + _closed(lines[first:end]) + _closed(before) + lines[end:])
