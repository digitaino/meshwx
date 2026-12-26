"""The text of an `>afd` reply (meshcore_weather/protocol/discussion.py): the
office's order when the reply holds its key messages, else those first.

The products are real ones, trimmed: header, headings and a few lines are the
office's own, and a section that has to be long repeats one of its sentences.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from meshcore_weather.protocol import discussion, v5
from meshcore_weather.protocol import v5_builders as b
from tests.test_packed_text import TAG, _responder

BOT = 0x4C7A
KINDS = pytest.mark.parametrize("packed", [None, TAG], ids=["plain", "packed"])


def _header(wmo, awips, office, issued, title="Area Forecast Discussion"):
    return f"\n000\n{wmo}\n{awips}\n\n{title}\nNational Weather Service {office}\n{issued}\n"


def _raw(*parts):
    return "\n\n".join(parts) + "\n\n$$\n"


def _flat(*parts):
    return " ".join(" ".join(parts).split())


def _long(sentence, chars):
    """A section's body: `sentence` on lines of its own, about `chars` long."""
    return "\n".join([sentence] * (chars // len(_flat(sentence)) + 1))


def _reply(raw, packed=None):
    """The text as `>afd` asks for it. One space between words, as it is sent."""
    return _flat(discussion.reply_text(raw, lambda t: b.text_reach(t, packed)))


def _before(raw):
    """The rule the bot had before key messages could move."""
    lines = raw.splitlines()
    start = 0
    for i, line in enumerate(lines[:30]):
        if line.strip().startswith(".") and "DISCUSSION" not in line.upper():
            start = i
            break
    return _flat(*(s for s in lines[start:] if s.strip() and not s.strip().startswith("$$")))


def _decoded(messages):
    out = [v5.decode(m) for m in messages]
    return "".join(d["text"] for d in out), out[0]


def _sent(text, packed=None):
    return _decoded(b.text_messages(b.SeqCounter(10), BOT, v5.SUBJECT_AFD, text, packed=packed))


def _nothing_lost(new, old):
    new, old = Counter(new.split()), Counter(old.split())
    assert not old - new, "words lost"
    assert set(new - old) <= {"&&"}, "words added"


def _unmoved(raw, packed, lost=None):
    """The office's order, though the reply is cut, and before `lost`: words
    that would move the text if they were taken for the key messages."""
    old = _before(raw)
    assert b.text_reach(old, packed) < (old.index(lost) if lost else len(old))
    assert _reply(raw, packed) == old


def _moved(raw, packed, *expected):
    """The reply starts with the part that holds the key messages, and
    `expected` is the whole text in its new order."""
    old, new = _before(raw), _reply(raw, packed)
    assert new == _flat(*expected) != old
    _nothing_lost(new, old)


# -- Sacramento CA, STO-2026-12-23T0823 ---------------------------------------------

STO_HEAD = _header("FXUS66 KSTO 230823", "AFDSTO", "Sacramento CA", "1223 AM PST Wed Dec 23 2026")
STO_SKIES = """Skies remain mostly clear across the area this morning, with a few
higher level clouds around the Coastal Range through Shasta
county."""
STO_KEYS = """.KEY MESSAGES...

- Winter Storm Watch in effect from 10 AM Thursday through 10 AM
   Sunday for elevations above 4000' in the Sierra and above 2000'
   in the Coast Range/Shasta County mountains

 - Cold Weather Advisory remains in effect through 9 AM Wednesday
   for the Delta and Valley

 - Christmas storm brings rain, heavy mountain snow, and breezy
   winds Thursday-Friday"""
STO_PREV = ".PREV DISCUSSION [1248 PM]..."
STO_DISCUSSION = """.DISCUSSION...

...Today-Wednesday...

""" + _long("""As brief, weak ridging aloft settles in across interior NorCal,
dry weather and chilly mornings are expected to persist through
the middle of the week.""", 3500)


def _sto(update_chars):
    update = ".UPDATE...\n\n" + _long(STO_SKIES, update_chars)
    return update, _raw(STO_HEAD, update, "&&", STO_PREV, STO_KEYS, "&&", STO_DISCUSSION, "&&")


@KINDS
def test_key_messages_after_a_long_update_go_first(packed):
    update, raw = _sto(3500)
    _moved(raw, packed, STO_PREV, STO_KEYS, "&&", update, "&&", STO_DISCUSSION, "&&")


def test_each_kind_of_reply_is_judged_by_what_it_holds():
    update, raw = _sto(1000)
    old = _before(raw)
    list_end = old.index("Thursday-Friday") + len("Thursday-Friday")
    assert b.text_reach(old) < list_end < b.text_reach(old, TAG) < len(old)
    assert _reply(raw, TAG) == old
    _moved(raw, None, STO_PREV, STO_KEYS, "&&", update, "&&", STO_DISCUSSION, "&&")


def test_the_list_moves_only_when_its_last_character_is_cut():
    update, raw = _sto(1000)
    old = _before(raw)
    list_end = old.index("Thursday-Friday") + len("Thursday-Friday")
    assert _flat(discussion.reply_text(raw, lambda t: list_end)) == old
    assert _flat(discussion.reply_text(raw, lambda t: list_end - 1)) == _flat(
        STO_PREV, STO_KEYS, "&&", update, "&&", STO_DISCUSSION, "&&")


@KINDS
def test_a_short_update_stays_first(packed):
    _, raw = _sto(200)
    _unmoved(raw, packed)


# -- After what has changed ---------------------------------------------------------

# Charleston WV, RLX-2026-12-25T0119
RLX_CHANGED = """.WHAT HAS CHANGED...
Increased PoP and lingered them a couple hours longer in the
mountains this evening.
""" + _long("""Steady snow should exit through midnight with additional cold
advection snow showers moving in from the west. As mentioned in
the key messages, moisture will be quite limited.""", 3500)
RLX_KEYS = """.KEY MESSAGES...
1) A polar blast is underway following a strong cold front that
moved through the region earlier this morning, with prospects for
light snow showers returning tonight into Christmas morning.

2) Temperatures moderate Saturday, with the next chances for
precipitation arriving Sunday into Monday."""
RLX_DISCUSSION = """.DISCUSSION...
KEY MESSAGE 1...

18Z upper air analysis depicts a highly amplified, shortwave trough
ejecting eastward across the region."""
RLX = (_header("FXUS61 KRLX 250119", "AFDRLX", "Charleston WV", "819 PM EST Thu Dec 24 2026"),
       RLX_CHANGED, RLX_KEYS, RLX_DISCUSSION)

# Caribou ME, CAR-2026-12-24T1334
CAR_CHANGED = """.WHAT HAS CHANGED...
- 8 am update: extension to the dense fog advisory for
  MEZ001-002/northern Aroostook in lingering fog.

Main Package Changes
""" + _long("""- Pushed the start of the High Wind Warning and Wind Advisories
  up a couple hours.""", 3500)
CAR_KEYS = """.KEY MESSAGES...
1) Widespread heavy rainfall, damaging winds, and near-record
high temperatures are likely for today into early Christmas
Day.

2) An active weather pattern is likely to continue through the
end of 2026, with the potential for another large impactful
weather system early next week."""
CAR_DISCUSSION = """.DISCUSSION...
KEY MESSAGE 1...Widespread heavy rainfall, damaging winds, and
near-record high temperatures are likely for today into early
Christmas Day.

KEY MESSAGE 1 DESCRIPTION...
High Confidence in Rainfall Forecast"""
CAR = (_header("FXUS61 KCAR 241334", "AFDCAR", "Caribou ME", "834 AM EST Thu Dec 24 2026"),
       CAR_CHANGED, CAR_KEYS, CAR_DISCUSSION)


@KINDS
@pytest.mark.parametrize("head, changed, keys, rest", [RLX, CAR], ids=["RLX", "CAR"])
def test_key_messages_after_what_has_changed_go_first(head, changed, keys, rest, packed):
    raw = _raw(head, changed, "&&", keys, "&&", rest, "&&")
    _moved(raw, packed, keys, "&&", changed, "&&", rest, "&&")


# -- Already first ------------------------------------------------------------------

# Chicago IL, LOT-2026-12-24T2344
LOT_HEAD = _header("FXUS63 KLOT 242344", "AFDLOT", "Chicago/Romeoville, IL", "544 PM CST Thu Dec 24 2026")
LOT_KEYS = """.KEY MESSAGES...

- Cold and blustery conditions will continue tonight, with wind
  chills in the single digits below zero amid blustery west-
  southwest winds."""
LOT_DISCUSSION = """.DISCUSSION...
Issued at 153 PM CST Thu Dec 24 2026

""" + _long("""Scattered snow showers have been quite prevalent today owing to
continued CAA and a relatively shallow layer of moisture
focused within the DGZ.""", 3500)
LOT_AVIATION = """.AVIATION /00Z TAFS THROUGH 06Z SATURDAY/...
Issued at 544 PM CST Thu Dec 24 2026

Key Messages:

- Flurries/snow showers and low-end VFR/MVFR ceilings to
  continue through this evening before ending overnight."""


@KINDS
def test_key_messages_already_first_change_nothing(packed):
    raw = _raw(LOT_HEAD, LOT_KEYS, "&&", LOT_DISCUSSION, "&&", LOT_AVIATION, "&&")
    _unmoved(raw, packed)
    # Character for character, not only word for word.
    text = discussion.reply_text(raw, lambda t: b.text_reach(t, packed))
    assert text == _before(raw) == discussion.body(raw)
    assert text.startswith(".KEY MESSAGES... - Cold and blustery") and "$$" not in text


# -- A previous discussion sent again -----------------------------------------------

# Medford OR, MFR-2026-12-24T0531
NEW_AVIATION = "...New Aviation Section..."
MFR_AVIATION = """.AVIATION (06Z TAFs)...

""" + _long("""A strong front will bring precipitation and strong winds to the
area through this cycle, and this will include low level wind
shear for both KOTH and KRBG.""", 3500) + "\n\n-Guerrero"
MFR = (_header("FXUS66 KMFR 240531", "AFDMFR", "Medford OR", "931 PM PST Wed Dec 23 2026"),
       NEW_AVIATION, MFR_AVIATION,
       """.PREV DISCUSSION... /Issued 204 PM PST Wed Dec 23 2026/

KEY MESSAGES...

* Light showers ahead of an impactful front are reaching the
  Oregon coast this afternoon.

* Activity eases on Friday, with another impactful front forecast
  for Saturday.

DISCUSSION...The first showers from an approaching warm front are
reaching the coast this afternoon while midlevel clouds move over
inland areas.""")

# Medford OR, MFR-2026-12-26T0527: a note between the heading and the list
MFR_NOTE = (_header("FXUS66 KMFR 260527", "AFDMFR", "Medford OR", "927 PM PST Fri Dec 25 2026"),
            NEW_AVIATION, """.AVIATION (06Z TAFs)...

""" + _long("""An approaching front will lead to low level wind shear through the
morning hours around 50-55 knots at approximately 1500-2000ft.""", 3500),
            """.PREV DISCUSSION... /Issued 343 PM PST Fri Dec 25 2026/

..Updated Aviation Discussion...

KEY MESSAGES...

* Another strong front is expected late tonight into Saturday
  afternoon, with showers and snow showers lingering through
  Saturday evening.

* Dangerous beach conditions expected Saturday morning through
  Sunday morning due to high surf.

DISCUSSION...Given such an active pattern that will occur during
the next week, model agreement/forecast confidence is higher than
typical.""")

# Reno NV, REV-2026-12-25T0745
REV = (_header("FXUS65 KREV 250745", "AFDREV", "Reno NV", "1145 PM PST Thu Dec 24 2026"),
       "", ".UPDATE...\n" + _long("""Very strong south to southeast winds have developed in Mono
county which has prompted the issuance of a High Wind Warning
through 6am.""", 3500) + "\n\n-Edan",
       """.PREVIOUS DISCUSSION... /issued 1258 PM PST Thu Dec 24 2026/

KEY MESSAGES...

* The first of several storms brings gusty winds, Sierra snow, and
  a brief period of light snow into far western NV through
  Christmas morning.

DISCUSSION...

First Storm - through Christmas Day:

* Gusty winds will ramp up through the remainder of this afternoon
  and evening.""")

# San Juan PR, SJU-2026-12-22T1223: a note between, and the list's own time
SJU = (_header("FXCA62 TJSJ 221223", "AFDSJU", "San Juan PR", "823 AM AST Tue Dec 22 2026"),
       "", ".MARINE UPDATE...\n\n" + _long("""The long-period northwesterly swell affecting the local waters has
already peaked and is expected to gradually subside throughout the
day.""", 3500),
       """.PREV DISCUSSION... /issued 747 AM AST Tue Dec 22 2026/

..New SHORT TERM, LONG TERM, AVIATION, MARINE, BEACH FORECAST...

KEY MESSAGES...
Issued at 449 AM AST Tue Dec 22 2026

- A strong swell peaked during the night with additional pulses
  arriving today, deteriorating marine conditions across the
  Atlantic waters and Mona Passage.

- Breezy conditions and frequent showers continue on forecast for
  Christmas Eve and Christmas Day.

Short Term(Today through Thursday)...
Issued at 449 AM AST Tue Dec 22 2026""")

AGAIN = pytest.mark.parametrize("head, note, news, again, start", [
    (*MFR, "...New Aviation Section... .PREV DISCUSSION... /Issued 204 PM PST Wed Dec 23 2026/ KEY MESSAGES... * Light showers"),
    (*MFR_NOTE, "...New Aviation Section... .PREV DISCUSSION... /Issued 343 PM PST Fri Dec 25 2026/ ..Updated Aviation"),
    (*REV, ".PREVIOUS DISCUSSION... /issued 1258 PM PST Thu Dec 24 2026/ KEY MESSAGES... * The first of"),
    (*SJU, ".PREV DISCUSSION... /issued 747 AM AST Tue Dec 22 2026/ ..New SHORT TERM, LONG TERM,"),
], ids=["MFR", "MFR-note", "REV", "SJU"])


@KINDS
@AGAIN
def test_a_previous_discussion_moves_with_the_time_it_was_written(head, note, news, again, start, packed):
    """A note to other offices at the very top is still first."""
    raw = _raw(head, note, news, "&&", again, "&&", ".MARINE...None.")
    _moved(raw, packed, note, again, "&&", news, "&&", ".MARINE...None.")
    assert _reply(raw, packed).startswith(start)


@KINDS
def test_a_previous_discussion_stays_when_its_list_fits(packed):
    """Medford's list ends at `DISCUSSION...`: what the reply cuts after it
    does not matter."""
    head, note, _, again = MFR
    again += "\n" + _long("Coastal rainfall will increase into early Thursday morning.", 3500)
    raw = _raw(head, note, "&&", again, "&&")
    _unmoved(raw, packed)


@KINDS
def test_a_previous_discussion_inside_a_previous_discussion(packed):
    """Medford OR, MFR-2026-12-20T0352: the list was written at 229 PM, not at
    the 524 PM of the block around it."""
    note = "...Updated the Marine Section..."
    marine = """.MARINE...Updated 700 PM PST Saturday, December 19, 2026...A high
and steep westerly swell will persist overnight."""
    aviation = """.PREV DISCUSSION... /Issued 524 PM PST Sat Dec 19 2026/


AVIATION...20/00Z TAFs...A nearly stationary front will persist
this evening into early Sunday morning (around 15Z) over Coos and
Douglas counties, including the vicinities of North Bend and
Roseburg.
""" + _long("""Low level winds will increase overnight with areas of shear
developing, especially after 06Z.""", 3500)
    first = """PREV DISCUSSION... /Issued 229 PM PST Sat Dec 19 2026/

KEY MESSAGES...

* Light to moderate rainfall along a stalled front is expected
  from the coast to the Cascades today.

* Widespread active weather is expected on Sunday.

DISCUSSION...A quasi-stationary front and associated moist
plume (AR) has set up near and to our north this morning."""
    raw = _raw(_header("FXUS66 KMFR 200352", "AFDMFR", "Medford OR", "752 PM PST Sat Dec 19 2026"),
               note, marine, "&&", aviation, first, "&&", ".MFR WATCHES/WARNINGS/ADVISORIES...None.")
    _moved(raw, packed, note, first, "&&", marine, "&&", aviation, "&&", ".MFR WATCHES/WARNINGS/ADVISORIES...None.")


# -- Above the first dotted heading -------------------------------------------------


@KINDS
def test_key_points_above_the_first_heading_are_part_of_the_text(packed):
    """Spokane WA written by Portland, OTX-2026-12-24T2308."""
    points = """Key Points:

-Christmas Eve storm moves out tonight giving way to quieter
conditions for Christmas Day.

-A break in the active pattern comes early next week."""
    synopsis = ".SYNOPSIS...\n" + _long("""The Christmas Eve storm will wind down through this evening into
tonight yielding quitter weather for Christmas Day.""", 3500)
    head = _header("FXUS66 KOTX 242308", "AFDOTX", "Spokane WA",
                   "Issued by National Weather Service Portland OR\n308 PM PST Thu Dec 24 2026")
    raw = _raw(head, points, "&&", synopsis, "&&")
    assert _before(raw).startswith(".SYNOPSIS...")
    assert _reply(raw, packed) == _flat(points, "&&", synopsis, "&&")


# -- What does not move -------------------------------------------------------------

# Wakefield VA, AKQ-2026-12-25T2348
AKQ_HEAD = _header("FXUS61 KAKQ 252348", "AFDAKQ", "Wakefield VA", "648 PM EST Fri Dec 25 2026",
                   title="AREA FORECAST DISCUSSION")
AKQ_CHANGED = ".WHAT HAS CHANGED...\n" + _long("""Increased confidence in an impactful low pressure system Sunday into
Monday.""", 3500)
AKQ_MARINE = """.MARINE...
As of 321 PM EST Friday...

Key Messages:

- Winds and seas lower through the afternoon and evening as high
pressure moves back overhead bringing relatively benign marine
conditions through Sunday afternoon."""


@KINDS
@pytest.mark.parametrize("raw", [
    _raw(LOT_HEAD, LOT_DISCUSSION.replace(".DISCUSSION", ".SHORT TERM"), "&&", LOT_AVIATION, "&&"),
    _raw(AKQ_HEAD, AKQ_CHANGED, "&&", AKQ_MARINE, "&&"),
], ids=["LOT-aviation", "AKQ-marine"])
def test_a_list_for_pilots_or_mariners_stays(raw, packed):
    _unmoved(raw, packed, "Key Messages:")


@KINDS
def test_a_list_for_mariners_does_not_hide_the_office_s_own(packed):
    """Wakefield's sections with the marine one first, an order of our making."""
    raw = _raw(AKQ_HEAD, AKQ_MARINE, "&&", AKQ_CHANGED, "&&", RLX_KEYS, "&&")
    _moved(raw, packed, RLX_KEYS, "&&", AKQ_MARINE, "&&", AKQ_CHANGED, "&&")


@KINDS
def test_the_list_of_one_region_stays(packed):
    """Anchorage AK, AFC-2026-12-22T0001: at the front it would read as the
    whole office's."""
    raw = _raw(
        _header("FXAK68 PAFC 220001", "AFDAFC", "Anchorage AK", "301 PM AKST Mon Dec 21 2026",
                title="Southcentral and Southwest Alaska Forecast Discussion"),
        ".SHORT TERM FORECAST SOUTHCENTRAL ALASKA (Days 1 through 3)...\n\n" + _long(
            """The front from a Bering Sea low moved across Kodiak Island this
morning reaching the Barren Islands mid-afternon.""", 3500) + "\n\n-DJ/TM",
        "&&",
        """.SHORT TERM FORECAST SOUTHWEST ALASKA (Days 1 through 3/ Monday
through Thursday)...

Key Messages:

* Blizzard Warning remains in effect through 5 AM AKST Tuesday.""",
        "&&")
    _unmoved(raw, packed, "Key Messages:")


# New York NY, OKX-2026-12-24T0856
OKX_HEAD = _header("FXUS61 KOKX 240856", "AFDOKX", "New York NY", "356 AM EST Thu Dec 24 2026")
OKX_CHANGED = ".WHAT HAS CHANGED...\n" + _long("""End times adjusted for wind advisories elsewhere (until 7PM this
evening) and the high wind warnings (until midnight tonight).""", 3500)
OKX_DETAIL = """.DISCUSSION...
.KEY MESSAGE 1...
Strong parent low moves farther north of the Great Lakes, near
975 to 970mb central pressure today into this evening."""

# Raleigh NC, RAH-2026-12-21T0718
RAH_HEAD = _header("FXUS62 KRAH 210718", "AFDRAH", "Raleigh NC", "212 AM EST Mon Dec 21 2026")
RAH_CHANGED = ".WHAT HAS CHANGED...\n\n" + _long("""*  A Flood Watch may be needed for some or all the region as
   forecast confidence grows and the system nears mid-week.""", 3500)
RAH_DETAIL = """.DISCUSSION...
As of 212 AM Monday...

KEY MESSAGE 1...  For collaboration purposes, we pulled back a
little on the advection fog forecast for Tuesday night and early
Wednesday."""


@KINDS
@pytest.mark.parametrize("head, changed, detail", [
    (OKX_HEAD, OKX_CHANGED, OKX_DETAIL), (RAH_HEAD, RAH_CHANGED, RAH_DETAIL),
], ids=["OKX", "RAH"])
def test_the_detail_of_one_message_is_not_the_list(head, changed, detail, packed):
    # The list itself is left out.
    _unmoved(_raw(head, changed, "&&", detail, "&&"), packed, "KEY MESSAGE 1")


@KINDS
def test_a_list_that_numbers_its_messages_moves_whole(packed):
    """Raleigh heads the second message inside the list like a detail."""
    keys = """.KEY MESSAGES...
As of 212 AM Monday...

1) For collaboration purposes, we pulled back a little on the
advection fog forecast for Tuesday night and early Wednesday.

KEY MESSAGE 2... A Flood Watch may be needed for some or all the
region as    forecast confidence grows and the system nears mid-
week."""
    raw = _raw(RAH_HEAD, RAH_CHANGED, "&&", keys, "&&", RAH_DETAIL, "&&")
    _moved(raw, packed, keys, "&&", RAH_CHANGED, "&&", RAH_DETAIL, "&&")


@KINDS
@pytest.mark.parametrize("sentence", [
    "Key Messages refreshed to take us past last night's cold and look\nat the next couple days.",
    "Key messages remain unchanged.",
])
def test_a_sentence_about_key_messages_is_not_the_list(sentence, packed):
    """New Orleans LA, LIX-2026-12-25T1431 (the first sentence), its list left out."""
    head = _header("FXUS64 KLIX 251431", "AFDLIX", "New Orleans LA", "831 AM CST Fri Dec 25 2026")
    short = ".SHORT TERM...\n(Now through Sunday night)\n\n" + _long(
        """Christmas Day will be another cold one but it will be about as
fantastic as you could ask.""", 3500)
    _unmoved(_raw(head, short, "&&", ".UPDATE...\nIssued at 816 AM CST Fri Dec 25 2026\n\n" + sentence, "&&"),
             packed, "Key ")


@KINDS
def test_a_sentence_about_key_messages_does_not_hide_the_list(packed):
    """New Orleans' sentence above Charleston's list, an order of our making."""
    update = ".UPDATE...\nKey Messages refreshed to take us past last night's cold and look\nat the next couple days."
    raw = _raw(RLX[0], update, "&&", RLX_CHANGED, "&&", RLX_KEYS, "&&")
    _moved(raw, packed, RLX_KEYS, "&&", update, "&&", RLX_CHANGED, "&&")


# -- Products with less in them -----------------------------------------------------


@KINDS
def test_a_discussion_without_key_messages_is_as_it_was(packed):
    _unmoved(_raw(AKQ_HEAD, AKQ_CHANGED, "&&", RLX_DISCUSSION, "&&"), packed)


@KINDS
def test_without_section_ends_the_list_stops_at_the_next_heading(packed):
    """Charleston WV as above with its `&&` lines taken out."""
    raw = _raw(RLX[0], RLX_CHANGED, RLX_KEYS, RLX_DISCUSSION)
    assert "&&" not in raw
    _moved(raw, packed, RLX_KEYS, "&&", RLX_CHANGED, "&&", RLX_DISCUSSION)


@KINDS
def test_a_list_that_ends_the_product(packed):
    raw = _raw(RLX[0], RLX_CHANGED, "&&", RLX_KEYS)
    _moved(raw, packed, RLX_KEYS, "&&", RLX_CHANGED, "&&")


@KINDS
def test_nothing_and_a_header_alone(packed):
    assert _reply("", packed) == discussion.body("") == ""
    assert _reply("\n\n$$\n", packed) == ""
    assert _reply(STO_HEAD, packed) == _flat(STO_HEAD) == _before(STO_HEAD)
    assert _reply(_raw(STO_HEAD, ".KEY MESSAGES..."), packed) == ".KEY MESSAGES..."


@KINDS
def test_the_line_ends_of_the_feed_change_nothing(packed):
    r"""The satellite feed ends its lines with `\r\r\n`, read as an extra
    blank line each."""
    for raw in (_sto(3500)[1], _raw(*MFR_NOTE[:3], "&&", MFR_NOTE[3], "&&")):
        assert _reply(raw.replace("\n", "\r\r\n"), packed) == _reply(raw, packed) != _before(raw)


# -- Where a list ends ---------------------------------------------------------------

# Amarillo TX, AMA-2026-12-22T1926: `&&` closes the last point's own line
AMA_HEAD = _header("FXUS64 KAMA 221926", "AFDAMA", "Amarillo TX", "126 PM CST Tue Dec 22 2026")
AMA_NOTE = "...New KEY MESSAGES, SHORT TERM, LONG TERM..."
AMA_KEYS = """.KEY MESSAGES...
Issued at 125 PM CST Tue Dec 22 2026

- Thunderstorms are beginning to move through the southeastern CWA,
with strong wind gusts and lightning as the main threats.

- Snowfall could clip the southwestern Texas Panhandle on
  Thursday, with a 20-40% chance of seeing > 1" of snowfall. &&"""
AMA_REST = """.SHORT TERM...
(This evening through Wednesday night)
Issued at 125 PM CST Tue Dec 22 2026

""" + _long("""The H500 jet has begun ejecting into the combined Panhandles,
placing the CWA in the left exit region.""", 3500) + "\n\nFerguson\n\n&&"

# El Paso TX, EPZ-2026-12-23T1144: no `&&` before the next heading
EPZ_HEAD = _header("FXUS64 KEPZ 231144", "AFDEPZ", "El Paso TX/Santa Teresa NM", "444 AM MST Wed Dec 23 2026")
EPZ_NOTE = "...New AVIATION, FIRE WEATHER..."
EPZ_KEYS = """.KEY MESSAGES...
Updated at 419 AM MST Wed Dec 23 2026

 - Winds continuing to diminish along with dry conditions for the
   next 7 days.

 - Low-end gusty winds make a brief return this weekend."""
EPZ_REST = """.DISCUSSION...
Issued at 952 PM MST Tue Dec 22 2026

Tonight Through Thursday...
""" + _long("""An upper level trough will begin to exit the region tonight into
tomorrow, pushing isolated showers and gusty winds out of the
region.""", 3500) + """

.AVIATION...
(06Z TAFS)
Issued at 855 PM MST Tue Dec 22 2026

Our strong and gusty winds continue to slow tonight.

&&"""

LIST_ENDS = pytest.mark.parametrize("head, note, keys, mark, rest", [
    (AMA_HEAD, AMA_NOTE, AMA_KEYS, "", AMA_REST), (EPZ_HEAD, EPZ_NOTE, EPZ_KEYS, "&&", EPZ_REST),
], ids=["AMA", "EPZ"])


@KINDS
@LIST_ENDS
def test_a_list_the_reply_holds_does_not_move_for_what_follows_it(head, note, keys, mark, rest, packed):
    """A short update of our making first, so the list is not simply the first
    thing. The next line that is only `&&` is far past what the reply holds."""
    update = ".UPDATE...\n" + STO_SKIES
    raw = _raw(head, note, update, "&&", keys, rest)
    old = _before(raw)
    end = old.index(_flat(keys)) + len(_flat(keys))
    assert end < b.text_reach(old, packed) < old.index("&&", end)
    assert _reply(raw, packed) == old == _flat(note, update, "&&", keys, rest)
    # And as the office wrote it.
    _unmoved(_raw(head, note, keys, rest), packed)


@KINDS
@LIST_ENDS
def test_only_the_key_messages_move_from_after_a_long_update(head, note, keys, mark, rest, packed):
    """`mark` is the `&&` the office did not write itself."""
    update = ".UPDATE...\n" + _long(STO_SKIES, 3500)
    raw = _raw(head, note, update, "&&", keys, rest)
    _moved(raw, packed, note, keys, mark, update, "&&", rest)


def test_a_list_before_a_heading_in_small_letters_does_not_move_when_held():
    """San Juan's products above, with a short update."""
    head, _, _, again = SJU
    raw = _raw(head, ".MARINE UPDATE...\n" + STO_SKIES, "&&",
               again + "\n\n" + _long("The islands will remain under a southeasterly flow.", 3500), "&&")
    old = _before(raw)
    assert old.index("Short Term(") < b.text_reach(old)
    assert _reply(raw) == old


# -- Below the end of the product ---------------------------------------------------

# State College PA, CTP-2026-12-24T1800, and Wilmington NC, ILM-2026-12-24T0702
CTP_HEAD = _header("FXUS61 KCTP 241800", "AFDCTP", "State College PA", "100 PM EST Thu Dec 24 2026")
CTP_CHANGED = ".WHAT HAS CHANGED...\n" + _long("""* Multiple warnings issued for inundation and small stream
  flooding impacts ongoing across the Susquehanna Valley""", 3500)
CTP_CREDITS = """WHAT HAS CHANGED...Steinbugl
KEY MESSAGES...Steinbugl
DISCUSSION...Dangelo/Steinbugl
AVIATION...Krantz
CLIMATE...Steinbugl"""
ILM_HEAD = _header("FXUS62 KILM 240702", "AFDILM", "Wilmington NC", "202 AM EST Thu Dec 24 2026")
ILM_CHANGED = ".WHAT HAS CHANGED...\n" + _long("""No significant changes for today's storm system with this
forecast package.""", 3500)
ILM_CREDITS = """WHAT HAS CHANGED...ILM
KEY MESSAGES...ILM
DISCUSSION...ILM
AVIATION...ILM
MARINE...ILM"""
CREDITS = pytest.mark.parametrize("head, changed, credits", [
    (CTP_HEAD, CTP_CHANGED, CTP_CREDITS),
    (ILM_HEAD, ILM_CHANGED, ILM_CREDITS),
    # Our making: a name left out, or on the next line, so the line stands alone.
    (CTP_HEAD, CTP_CHANGED, CTP_CREDITS.replace("KEY MESSAGES...", "KEY MESSAGES...\n")),
    (ILM_HEAD, ILM_CHANGED, ILM_CREDITS.replace("KEY MESSAGES", ".KEY MESSAGES")),
], ids=["CTP", "ILM", "alone", "dotted"])


@KINDS
@CREDITS
def test_the_names_below_the_product_are_not_the_list(head, changed, credits, packed):
    """The offices' own lists are left out."""
    raw = _raw(head, changed, "&&") + "\n" + credits + "\n"
    _unmoved(raw, packed, "KEY MESSAGES...")
    assert _reply(raw, packed) == _flat(changed, "&&", credits)


@KINDS
@CREDITS
def test_a_list_at_the_end_of_the_product_leaves_the_names_behind(head, changed, credits, packed):
    raw = _raw(head, changed, "&&", RLX_KEYS) + "\n" + credits + "\n"
    _moved(raw, packed, RLX_KEYS, "&&", changed, "&&", credits)


# -- The line that opens the list ---------------------------------------------------


@KINDS
@pytest.mark.parametrize("opening", [
    ".KEY MESSAGES...",
    ".KEY MESSAGES, Issued 917 PM MST Thu Dec 24 2026...",            # SLC-2026-12-25T0541
    ".KEY MESSAGES...Central and Eastern Interior...",                # AFG-2026-12-22T0010
    ".KEY MESSAGES..",                                                # EWX-2026-12-26T0533
    ".KEY MESSAGES...44 46 53 67 73 63 54 50 45 41 48 57 62 54 44 40 35 59",      # EWX-2026-12-25T2347
    "KEY MESSAGES...",                                                # MFR-2026-12-24T0531
    "KEY MESSAGES:",                                                  # MSO-2026-12-21T2031
    "Key Messages:",                                                  # AFC-2026-12-23T1437
    " KEY MESSAGES",                                                  # SGX-2026-12-24T1042
    "Key Points:",                                                    # OTX-2026-12-24T2308
])
def test_each_way_an_office_opens_its_list(opening, packed):
    """The opening lines are real, put above Charleston's points."""
    keys = opening + "\n\n" + RLX_KEYS.split("\n", 1)[1]
    raw = _raw(RLX[0], RLX_CHANGED, "&&", keys, "&&", RLX_DISCUSSION, "&&")
    _moved(raw, packed, keys, "&&", RLX_CHANGED, "&&", RLX_DISCUSSION, "&&")


@KINDS
@pytest.mark.parametrize("line", [
    "key messages, moisture will be limited",                         # RLX-2026-12-25T0119, wrapped elsewhere
    "Key Messages refreshed to take us past last night's cold and look",          # LIX-2026-12-25T1431
    ".KEY MESSAGE 1...",                                              # OKX-2026-12-24T0856
    "KEY MESSAGE 1...",                                               # RLX-2026-12-25T0119
    "KEY MESSAGES...Steinbugl",                                       # CTP-2026-12-24T1800, there below `$$`
])
def test_a_line_that_only_begins_like_an_opening(line, packed):
    """At the start of a section, where an opening would count."""
    points = line + "\n\n" + RLX_KEYS.split("\n", 1)[1]
    _unmoved(_raw(RLX[0], RLX_CHANGED, "&&", points, "&&"), packed, line)
    # The office's list after it is still found.
    raw = _raw(RLX[0], RLX_CHANGED, "&&", points, "&&", CAR_KEYS, "&&")
    _moved(raw, packed, CAR_KEYS, "&&", RLX_CHANGED, "&&", points, "&&")


# -- Lists for others, and the office's own after them ------------------------------

LOT_POINTS = LOT_AVIATION[LOT_AVIATION.index("Key Messages:"):]
AKQ_POINTS = AKQ_MARINE[AKQ_MARINE.index("Key Messages:"):]
SPECIALISTS = pytest.mark.parametrize("section", [
    LOT_AVIATION,
    ".AVIATION...\n\n" + LOT_POINTS,
    ".12Z AVIATION...\n\n" + LOT_POINTS,                              # a heading of our making
    ".MARINE UPDATE...\n\n" + AKQ_POINTS,                             # SJU-2026-12-22T1223
    # MFR-2026-12-25T0532 heads its aviation so, with no list there
    ".PREV DISCUSSION... /Issued 403 PM PST Thu Dec 24 2026/\n\nAVIATION (00Z TAFs)...\n\n" + LOT_POINTS,
    "SHORT TERM...\nRain ends tonight.\n\nMARINE...\n\n" + AKQ_POINTS,                    # our making
], ids=["LOT", "aviation", "12Z", "marine-update", "bare-aviation", "bare-marine"])


@KINDS
@SPECIALISTS
def test_a_list_under_a_heading_for_others_stays(section, packed):
    _unmoved(_raw(RLX[0], RLX_CHANGED, "&&", section, "&&", RLX_DISCUSSION, "&&"), packed, "Key Messages:")


@KINDS
@SPECIALISTS
def test_the_office_s_list_after_one_for_others_moves(section, packed):
    raw = _raw(RLX[0], RLX_CHANGED, "&&", section, "&&", RLX_KEYS, "&&", RLX_DISCUSSION, "&&")
    _moved(raw, packed, RLX_KEYS, "&&", RLX_CHANGED, "&&", section, "&&", RLX_DISCUSSION, "&&")


# Anchorage AK, AFC-2026-12-23T1437
AFC_HEAD = _header("FXAK68 PAFC 231437", "AFDAFC", "Anchorage AK", "537 AM AKST Wed Dec 23 2026",
                   title="Southcentral and Southwest Alaska Forecast Discussion")
AFC_REGION = """.SHORT TERM FORECAST SOUTHCENTRAL ALASKA (Days 1 through 3)...

Key Messages:

- A Blizzard Warning is in effect for Thompson Pass until 3 AM
Thursday morning.


Discussion:

""" + _long("""A very dynamic 945 mb low has been rapidly lifting north-northwest
across the northern Gulf overnight.""", 3500)


@KINDS
def test_a_dotted_list_after_that_of_one_region_moves(packed):
    """Anchorage writes no list for the whole office: Caribou's stands in."""
    raw = _raw(AFC_HEAD, AFC_REGION, "&&", CAR_KEYS, "&&")
    _moved(raw, packed, CAR_KEYS, "&&", AFC_REGION, "&&")


@KINDS
def test_a_list_under_the_synopsis_stays(packed):
    """San Diego CA, SGX-2026-12-24T1042."""
    raw = _raw(
        _header("FXUS66 KSGX 241042", "AFDSGX", "San Diego CA", "242 AM PST Thu Dec 24 2026"),
        "...New AVIATION, MARINE, BEACHES...",
        ".SYNOPSIS...\n" + _long("""High temperatures will warm today, and again for the weekend with
high temperatures for the coast and valleys as much as 5 to 10
degrees above average on Sunday.""", 3500),
        """ KEY MESSAGES

 - Cold nights and mornings through Friday with areas of frost in
   portions of the valleys and deserts.""", "&&")
    _unmoved(raw, packed, "KEY MESSAGES -")


# -- The line that dates a previous discussion --------------------------------------


@KINDS
def test_sacramento_s_list_moves_with_the_time_it_was_written(packed):
    """STO-2026-12-25T1203."""
    head = _header("FXUS66 KSTO 251203", "AFDSTO", "Sacramento CA", "403 AM PST Fri Dec 25 2026")
    update = ".UPDATE...\n" + _long("""RADAR early this morning shows a band of precipitation extending
from the Delta into the northern Sierra around Downieville.""", 3500)
    prev = """.PREV DISCUSSION [159 PM]...

.KEY MESSAGES...

 - Christmas storm brings rain, heavy mountain snow, and breezy
   winds today-Friday"""
    rest = """.DISCUSSION...

...Christmas Eve, Christmas Day, and Saturday..."""
    raw = _raw(head, update, "&&", prev, "&&", rest, "&&")
    _moved(raw, packed, prev, "&&", update, "&&", rest, "&&")
    assert _reply(raw, packed).startswith(
        ".PREV DISCUSSION [159 PM]... .KEY MESSAGES... - Christmas storm brings rain,")


@KINDS
@pytest.mark.parametrize("dot", [".", ""], ids=["dotted", "bare"])
def test_the_time_on_a_line_of_its_own_under_the_heading(dot, packed):
    """Medford's, its first line in two as Great Falls (TFX-2026-12-24T2339)
    writes `.DISCUSSION...`."""
    head, note, news, again = MFR
    again = dot + again.removeprefix(".").replace("... /Issued", "...\n/Issued", 1)
    raw = _raw(head, note, news, "&&", again, "&&")
    _moved(raw, packed, note, again, "&&", news, "&&")
    assert _reply(raw, packed).startswith(
        f"{note} {dot}PREV DISCUSSION... /Issued 204 PM PST Wed Dec 23 2026/ KEY MESSAGES...")


@KINDS
@pytest.mark.parametrize("room, along", [(300, True), (301, False), (900, False)])
def test_how_much_may_stand_between_the_time_and_the_list(room, along, packed):
    """Medford's, with text of our making where MFR-2026-12-26T0527 has a note."""
    head, note, news, again = MFR
    dated, keys = again.split("\n\n", 1)
    text = ("Rain " * 200)[:room - 1] + "."
    assert len(text) == room and keys.startswith("KEY MESSAGES...")
    raw = _raw(head, note, news, "&&", dated, text, keys, "&&", ".MARINE...None.")
    if along:
        _moved(raw, packed, note, dated, text, keys, "&&", news, "&&", ".MARINE...None.")
    else:
        _moved(raw, packed, note, keys, "&&", news, "&&", dated, text, "&&", ".MARINE...None.")


def test_the_time_of_an_update_is_not_that_of_the_list():
    """Great Falls dates `.UPDATE...` so (TFX-2026-12-25T1741). Here, in an
    order of our making, with no `&&` before Charleston's list."""
    update = ".UPDATE...\n/Issued 431 AM MST Fri Dec 25 2026/\nNo changes."
    raw = _raw(RLX[0], RLX_CHANGED, "&&", update, RLX_KEYS, "&&")
    _moved(raw, None, RLX_KEYS, "&&", RLX_CHANGED, "&&", update, "&&")


# -- Notes to other offices ---------------------------------------------------------


@KINDS
def test_a_list_after_notes_alone_is_already_first(packed):
    """Amarillo's, longer than the reply, so that only its place can keep it."""
    keys = AMA_KEYS.removesuffix(" &&") + "\n\n" + _long("- Low-end gusty winds return this weekend.", 3500)
    for notes in ((AMA_NOTE,), (AMA_NOTE, NEW_AVIATION, "..Updated Aviation Discussion...")):
        raw = _raw(AMA_HEAD, *notes, keys, "&&", AMA_REST)
        _unmoved(raw, packed)
        assert _reply(raw, packed) == _flat(*notes, keys, "&&", AMA_REST)
    # With a section before it, it does move.
    raw = _raw(AMA_HEAD, AMA_NOTE, AMA_REST, keys, "&&")
    _moved(raw, packed, AMA_NOTE, keys, "&&", AMA_REST)


# -- A previous discussion stays in one piece ---------------------------------------


@KINDS
def test_the_discussion_follows_the_list_in_a_previous_discussion(packed):
    """MFR-2026-12-26T0527 with its later sections: a phone ends the list at
    `DISCUSSION...`."""
    head, note, news, again = MFR_NOTE
    again += """

AVIATION...26/00Z TAFs... Another frontal system will move in this
evening.

MARINE...Updated 200 PM PST Friday, December 25, 2026...Gusty south
winds continue."""
    rest = ".MFR WATCHES/WARNINGS/ADVISORIES...\nOR...None."
    raw = _raw(head, note, news, "&&", again, "&&", rest, "&&")
    _moved(raw, packed, note, again, "&&", news, "&&", rest, "&&")
    text = _reply(raw, packed)
    assert ("Sunday morning due to high surf. DISCUSSION...Given such an active pattern" in
            text[:b.text_reach(text, packed)])


# -- Where the text starts ----------------------------------------------------------


@KINDS
def test_a_list_under_the_first_discussion_heading_starts_the_text(packed):
    """Missoula MT, MSO-2026-12-21T2031."""
    found = """.DISCUSSION...

KEY MESSAGES:

- Vigorous cold front causes strong winds and snow showers today.

- Coldest temperatures of the season so far ahead with morning
  temperatures in the single digits above and below zero Wednesday
  morning.

""" + _long("""A deep trough that originated in the Gulf of Alaska is settling
over the region.""", 3500)
    aviation = """.AVIATION...A cold front continues to cross through the Northern
Rockies this afternoon."""
    raw = _raw(_header("FXUS65 KMSO 212031", "AFDMSO", "Missoula MT", "131 PM MST Mon Dec 21 2026"),
               found, "&&", aviation, "&&")
    assert _before(raw).startswith("000 FXUS65 KMSO 212031 AFDMSO")
    assert _reply(raw, packed) == _flat(discussion.body(raw)) == _flat(found, "&&", aviation, "&&")
    assert _reply(raw, packed).startswith(".DISCUSSION... KEY MESSAGES: - Vigorous cold front")


@KINDS
def test_a_first_line_about_the_discussion_is_dropped_as_before(packed):
    """Boise ID, BOI-2026-12-24T1826."""
    keys = """.KEY MESSAGES...
- Next storm system will impact the area this afternoon into
  Christmas Day with with impactful snow expected across the
  Central Mountains of Idaho."""
    rest = """.SHORT TERM /Through Saturday Night/...
Issued 301 AM MST THU DEC 24 2026
""" + _long("""An incoming system tied to an atmospheric river remains on
track to arrive this afternoon (Christmas Eve).""", 3500)
    raw = _raw(_header("FXUS65 KBOI 241826", "AFDBOI", "Boise ID", "1126 AM MST Thu Dec 24 2026"),
               ".UPDATE...Updated aviation discussion.", "&&", keys, "&&", rest, "&&")
    _unmoved(raw, packed)
    assert _reply(raw, packed) == _flat(keys, "&&", rest, "&&")


# -- Real products, whole -----------------------------------------------------------

CORPUS = Path(__file__).resolve().parents[2] / "encoding-review" / "afd-reader"


@pytest.mark.skipif(not CORPUS.is_dir(), reason="the corpus is kept outside the repository")
def test_no_word_is_lost_in_real_products():
    """Every tenth of the 3,676, as each reply asks for it and with a reply
    that holds nothing, which moves every list that can move."""
    files = sorted(CORPUS.glob("*/corpus10/*.txt"))[::10]
    assert len(files) >= 300
    moved = 0
    for file in files:
        raw = file.read_text(errors="replace")
        body = discussion.body(raw)
        assert body, file.name
        assert discussion.reply_text(raw, len) == body, file.name
        for reach in (b.text_reach, lambda t: b.text_reach(t, TAG), lambda t: 0):
            text = discussion.reply_text(raw, reach)
            new, old = Counter(text.split()), Counter(body.split())
            assert not old - new, file.name
            assert set(new - old) <= {"&&"}, file.name
            moved += text != body
    assert moved


# -- What a reply holds -------------------------------------------------------------


@KINDS
@pytest.mark.parametrize("text, cut", [
    ("Rain.", False),
    (_raw(STO_HEAD, STO_KEYS), False),                            # whitespace collapsed
    (_sto(3500)[1], True),
    ("Kj9 " * 1500, True),                                        # no sentence to stop at
    ("x" * 9000, True),                                           # nor a word
    ("Ewa \N{DEGREE SIGN} \N{SNOWMAN} " * 600, True),
], ids=["short", "whole", "sentence", "word", "neither", "escaped"])
def test_text_reach_is_what_is_sent(text, cut, packed):
    got, first = _sent(text, packed)
    whole = _flat(text)
    assert first["name"] == ("text" if packed is None else "packed_text")
    assert b.text_reach(text, packed) == len(got) and whole.startswith(got)
    assert bool(first["cut"]) is cut is (len(got) < len(whole))


def test_without_the_table_the_reach_is_that_of_text(monkeypatch):
    text = _sto(3500)[1]
    assert b.text_reach(text, TAG) > b.text_reach(text)
    monkeypatch.setattr(b, "packed_table", lambda: None)
    got, first = _sent(text, TAG)
    assert first["name"] == "text"
    assert b.text_reach(text, TAG) == b.text_reach(text) == len(got)
    # So a list only the Packed reply would have held moves.
    assert _reply(_sto(1000)[1], TAG).startswith(_flat(STO_PREV, STO_KEYS, "&&"))


# -- The answer to `>afd` -----------------------------------------------------------


async def _ask(monkeypatch, raw, packed):
    sent = []
    r = _responder(monkeypatch, sent)
    r.store._products["x"].raw_text = raw
    await r.handle_request(">afd EWX", "a", packed=packed)
    text, first = _decoded(sent)
    assert (first["subject"], first["name"]) == (v5.SUBJECT_AFD, "text" if packed is None else "packed_text")
    return text, first


@KINDS
async def test_the_answer_begins_with_the_key_messages(monkeypatch, packed):
    text, first = await _ask(monkeypatch, _sto(3500)[1], packed)
    assert text.startswith(_flat(STO_PREV, STO_KEYS, "&&", ".UPDATE... Skies remain mostly clear"))
    assert first["cut"]


async def test_the_answer_is_ordered_for_the_form_it_is_sent_in(monkeypatch):
    raw = _sto(1000)[1]
    packed, first = await _ask(monkeypatch, raw, TAG)
    assert packed.startswith(".UPDATE...") and _flat(STO_PREV, STO_KEYS) in packed and first["cut"]
    plain, first = await _ask(monkeypatch, raw, None)
    assert plain.startswith(_flat(STO_PREV, STO_KEYS, "&&")) and first["cut"]


# -- What a second review broke (inputs of our making, in real forms) ---------------

LONG_UPDATE = ".UPDATE...\n" + _long(STO_SKIES, 3500)
AGAIN = ".PREV DISCUSSION... /Issued 204 PM PST Wed Dec 23 2026/"
STAR_KEYS = "KEY MESSAGES...\n\n* Strong winds arrive Saturday.\n\n* Snow levels fall Sunday."
PILOT_LIST = "Key Messages:\n\n- Low ceilings return after midnight.\n\n- Gusty winds at the coast by noon."


@KINDS
def test_text_between_the_first_heading_and_the_list_is_kept(packed):
    """When key messages start the text, only the product header goes."""
    text = _long("Snow is moving through the valleys tonight.", 400)
    keys = "KEY MESSAGES:\n\n- Strong winds arrive Saturday.\n\n- Snow levels fall Sunday."
    raw = _raw(STO_HEAD, ".DISCUSSION...\n" + text, keys)
    assert _reply(raw, packed) == _flat(".DISCUSSION...", text, keys)


@KINDS
def test_a_previous_discussion_at_the_top_keeps_its_heading_and_date(packed):
    raw = _raw(STO_HEAD, ".PREV DISCUSSION...\n/Issued 204 PM PST Wed Dec 23 2026/", STAR_KEYS)
    assert _reply(raw, packed) == _flat(AGAIN, STAR_KEYS)


@KINDS
def test_a_heading_with_no_list_under_it_is_passed_over(packed):
    again = _raw(AGAIN, STAR_KEYS, "DISCUSSION...Rain ends tonight.", "&&").removesuffix("$$\n")
    raw = _raw(STO_HEAD, LONG_UPDATE, "&&", ".KEY MESSAGES...", "&&", again)
    _moved(raw, packed, again, LONG_UPDATE, "&&", ".KEY MESSAGES...", "&&")


@KINDS
def test_a_wrapped_line_that_is_only_the_words_is_not_the_list(packed):
    prose = AGAIN + "\nNo change was made to the\nkey messages\nbelow."
    raw = _raw(STO_HEAD, LONG_UPDATE, "&&", prose, "&&", RLX_KEYS, "&&")
    _moved(raw, packed, RLX_KEYS, "&&", LONG_UPDATE, "&&", prose, "&&")


@KINDS
def test_an_end_mark_with_a_section_after_it_is_not_the_end(packed):
    """Juneau ends its update with `$$` and goes on (AJK-2026-12-21T1741)."""
    raw = _raw(STO_HEAD, LONG_UPDATE, "$$", RLX_KEYS, "&&", STO_DISCUSSION, "&&")
    _moved(raw, packed, RLX_KEYS, "&&", LONG_UPDATE, "&&", STO_DISCUSSION, "&&")


@KINDS
@pytest.mark.parametrize("heading", [
    "AVIATION 23/18Z TAFs...",                                        # MFR-2026-12-24T0531 heads its aviation so
    "AVIATION /06Z TAFS/...",
    "AVIATION (00Z TAFs)...\n\nKMFR...VFR through the period.",       # a station's line is not the next heading
    "Marine:",
], ids=["time", "slashes", "station", "colon"])
def test_a_pilots_list_inside_a_previous_discussion_stays(heading, packed):
    raw = _raw(STO_HEAD, LONG_UPDATE, "&&", AGAIN, heading, PILOT_LIST, "&&")
    _unmoved(raw, packed, "Key Messages:")


def test_a_section_s_list_ends_at_a_heading_without_a_full_stop():
    """No `&&` and no dotted heading after the points: the reply holds the
    list, so the office's order stays."""
    raw = _raw(STO_HEAD, ".UPDATE...\n" + STO_SKIES, "&&", RLX_KEYS, "DISCUSSION...\n" + _long(STO_SKIES, 3500), "&&")
    old = _before(raw)
    assert old.index("DISCUSSION...") < b.text_reach(old) < len(old)
    assert _reply(raw) == old
