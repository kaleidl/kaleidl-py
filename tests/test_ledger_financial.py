"""The financial-instrument form of the Chinese ledger numerals (MN 112
"Ledger numerals", the ledger-conventions amendment). Two ledger
conventions exist, and they are distinct built-ins:

* `chinese_ledger` -- the counter form, which drops its lone unit before
  the tens marker: 10 拾, 11 拾壹, as CLDR's zh
  `%spellout-cardinal-financial` rules it (`10: 拾[>>]`);
* `chinese_ledger_financial` -- the financial-instrument form, where the
  tens position carries its unit: 10 壹拾, 11 壹拾壹, 19 壹拾玖, 20 贰拾.

The leading unit is a tens-position rule only: the hundreds and
thousands never drop theirs, so 100 reads 壹佰 and 1000 壹仟. The rest of
the composition -- the 零 that marks an empty position, 105 壹佰零伍 --
is the ordinary CJK grammar, cross-checked here against CLDR's zh
`%spellout-cardinal` (common/rbnf/zh.xml), and the 万/亿 group markers
lift the same grammar past 9999.

The position oracle is the core's tests/ledger_financial.rs, mirrored
position for position: every expectation below is that file's own
string, and the native backend (when the extension is built) is held to
the same strings through the extension's sequence_value.
"""

import pytest

import kaleidl
from kaleidl import (
    BUILTIN_SEQUENCE_SPECS,
    Formatters,
    KaleidlError,
    Registry,
    value_for,
)

try:  # an unbuilt source checkout serves the pure engine only
    import kaleidl._native as native
except ImportError:
    native = None


# The financial form at the twenty positions the amendment is asked
# about: the nine units, the tens rule across 10/11/19/20/21/99/110/120,
# the hundreds and thousands that take no extra unit, the 零 that marks
# an empty position, and the 万 group marker.
FINANCIAL = [
    (1, "壹"),
    (9, "玖"),
    (10, "壹拾"),
    (11, "壹拾壹"),
    (19, "壹拾玖"),
    (20, "贰拾"),
    (21, "贰拾壹"),
    (99, "玖拾玖"),
    (100, "壹佰"),
    (101, "壹佰零壹"),
    (105, "壹佰零伍"),
    (110, "壹佰壹拾"),
    (111, "壹佰壹拾壹"),
    (120, "壹佰贰拾"),
    (1000, "壹仟"),
    (1001, "壹仟零壹"),
    (1010, "壹仟零壹拾"),
    (1100, "壹仟壹佰"),
    (10000, "壹万"),
    (10001, "壹万零壹"),
]

# The remaining positions the core's own oracle rules on: the compounds
# above 20 and the hundreds, and the whole-group compositions the ledger
# markers 拾佰仟 reach.
FINANCIAL_COMPOUNDS = [
    (15, "壹拾伍"),
    (190, "壹佰玖拾"),
    (200, "贰佰"),
    (1260, "壹仟贰佰陆拾"),
]

# The same positions in CLDR's zh `%spellout-cardinal` -- the ordinary
# numerals, whose composition the financial form shares.
CLDR_ORDINARY = [
    (1, "一"),
    (9, "九"),
    (10, "十"),
    (11, "十一"),
    (15, "十五"),
    (19, "十九"),
    (20, "二十"),
    (21, "二十一"),
    (99, "九十九"),
    (100, "一百"),
    (105, "一百零五"),
    (110, "一百一十"),
    (111, "一百一十一"),
    (190, "一百九十"),
    (200, "二百"),
    (1000, "一千"),
    (1001, "一千零一"),
    (1010, "一千零一十"),
    (1100, "一千一百"),
    (1260, "一千二百六十"),
]

# The markers 拾佰仟 within a group, then 万 and 亿 above it, with the
# same 零 rule at a group boundary -- and an entirely empty group left
# unspoken (壹亿, not 壹亿万).
GROUP_MARKERS = [
    (10000, "壹万"),
    (10001, "壹万零壹"),
    (10010, "壹万零壹拾"),
    (12345, "壹万贰仟叁佰肆拾伍"),
    (100000, "壹拾万"),
    (100000000, "壹亿"),
    (100000001, "壹亿零壹"),
]

# The 10^4 and 10^8 markers belong to the shared grammar, so every CJK
# system composes them too -- above the 9999 the three in-group markers
# reach on their own.
GROUPS_IN_EVERY_GRAMMAR = [
    ("chinese", 12345, "一万二千三百四十五"),
    ("japanese", 12345, "一万二千三百四十五"),
    ("korean", 12345, "일만이천삼백사십오"),
    ("chinese_ledger", 12345, "壹万贰仟叁佰肆拾伍"),
    ("chinese_ledger_financial", 12345, "壹万贰仟叁佰肆拾伍"),
    ("chinese", 100000000, "一亿"),
    ("japanese", 100000000, "一億"),
    ("korean", 100000000, "일억"),
    ("chinese_ledger", 100000000, "壹亿"),
    ("chinese_ledger_financial", 100000000, "壹亿"),
]

# The tens position is where the two ledger conventions part: the
# counter form drops the lone unit, the financial form keeps it. Above
# the tens of a group the unit is not 1 and nothing is added, so both
# forms agree there.
TENS_RULE = [
    (10, "拾", "壹拾"),
    (11, "拾壹", "壹拾壹"),
    (19, "拾玖", "壹拾玖"),
    (110, "壹佰拾", "壹佰壹拾"),
]

TENS_RULE_AGREEMENT = [
    (20, "贰拾"),
    (90, "玖拾"),
    (1260, "壹仟贰佰陆拾"),
]

FORMAT = "chinese_ledger_financial"
CLASS = "ChineseLedgerFinancialNumericSequence"

ALL_FINANCIAL = FINANCIAL + FINANCIAL_COMPOUNDS + GROUP_MARKERS


def render(fmt, number):
    return Formatters.format(fmt, number)


def ledger_character(character):
    """The ledger form of an ordinary numeral character: the digit and
    marker tables are the only difference between the two conventions, so
    零 and the group markers carry over unchanged."""
    ledger = {
        "一": "壹", "二": "贰", "三": "叁", "四": "肆", "五": "伍",
        "六": "陆", "七": "柒", "八": "捌", "九": "玖",
        "十": "拾", "百": "佰", "千": "仟",
        "零": "零", "万": "万", "亿": "亿",
    }
    try:
        return ledger[character]
    except KeyError:
        raise AssertionError(
            f"{character} is not a Chinese numeral character"
        ) from None


def financial_from_ordinary(ordinary):
    """The financial form derived from CLDR's ordinary compound: the
    ledger table substituted, and the unit the ordinary form drops before
    the tens marker restored."""
    ledger = "".join(ledger_character(character) for character in ordinary)
    return f"壹{ledger}" if ledger.startswith("拾") else ledger


def registry_name(fmt):
    """The builtin registry class declaring `fmt`: the classes are the
    formats' public face."""
    return next(
        name for name, (_, properties) in BUILTIN_SEQUENCE_SPECS.items()
        if properties.get("format") == fmt
    )


ORACLE = [
    (fmt, number, expected)
    for fmt, number, expected in GROUPS_IN_EVERY_GRAMMAR
] + [(FORMAT, number, expected) for number, expected in ALL_FINANCIAL] + [
    (fmt, number, expected)
    for number, counter, financial in TENS_RULE
    for fmt, expected in (("chinese_ledger", counter), (FORMAT, financial))
] + [
    (fmt, number, expected)
    for number, expected in TENS_RULE_AGREEMENT
    for fmt in ("chinese_ledger", FORMAT)
]

# The native backend (the Rust engine built into the wheel) renders the
# same oracle strings through the extension's sequence_value; the cases
# are empty when the extension is absent, so the pure run skips once.
NATIVE_ORACLE = [
    (registry_name(fmt), number, expected)
    for fmt, number, expected in ORACLE
] if native is not None and kaleidl.NATIVE else []


@pytest.mark.parametrize(
    "number,expected", FINANCIAL, ids=[str(number) for number, _ in FINANCIAL]
)
def test_the_financial_form_renders_the_amendment_positions(number, expected):
    assert render(FORMAT, number) == expected, f"financial at {number}"


@pytest.mark.parametrize(
    "number,expected",
    FINANCIAL_COMPOUNDS,
    ids=[str(number) for number, _ in FINANCIAL_COMPOUNDS],
)
def test_the_financial_form_renders_the_core_compounds(number, expected):
    assert render(FORMAT, number) == expected, f"financial at {number}"


@pytest.mark.parametrize(
    "number,ordinary",
    CLDR_ORDINARY,
    ids=[str(number) for number, _ in CLDR_ORDINARY],
)
def test_the_financial_form_composes_as_cldr_s_ordinary_cardinal(
    number, ordinary
):
    # CLDR's zh `%spellout-cardinal` gives these compounds for the common
    # numerals -- including the 零 that marks an empty position (105
    # 一百零五, 1010 一千零一十). The financial ledger form is that
    # composition over the ledger table, plus the unit before the tens
    # marker: nothing else in it is specific to the financial convention.
    assert financial_from_ordinary(ordinary) == render(FORMAT, number), (
        f"the financial form of CLDR's {number}"
    )


@pytest.mark.parametrize(
    "number,counter,financial", TENS_RULE, ids=[str(n) for n, _, _ in TENS_RULE]
)
def test_the_leading_unit_is_a_tens_position_rule(number, counter, financial):
    # The hundreds and thousands carry their unit in every convention, so
    # the financial rule adds nothing there -- 壹佰, never 壹壹佰.
    assert render(FORMAT, 100) == "壹佰"
    assert render(FORMAT, 200) == "贰佰"
    assert render(FORMAT, 1000) == "壹仟"
    assert render(FORMAT, 1260) == "壹仟贰佰陆拾"
    assert render("chinese_ledger", number) == counter
    assert render(FORMAT, number) == financial


@pytest.mark.parametrize(
    "number,same",
    TENS_RULE_AGREEMENT,
    ids=[str(number) for number, _ in TENS_RULE_AGREEMENT],
)
def test_no_unit_is_added_above_the_tens(number, same):
    # Above the tens of a group the unit is not 1 and nothing is added.
    assert render("chinese_ledger", number) == same
    assert render(FORMAT, number) == same


def test_the_two_ledger_conventions_differ_only_in_the_tens_unit_and_the_zero():
    # Across a whole group: dropping the 零 marks and the unit the
    # financial form puts before 拾 turns it back into the counter form.
    for number in range(1, 10000):
        reduced = render(FORMAT, number).replace("零", "").replace("壹拾", "拾")
        assert reduced == render("chinese_ledger", number), (
            f"the two ledger forms at {number}"
        )


@pytest.mark.parametrize(
    "number,expected",
    GROUP_MARKERS,
    ids=[str(number) for number, _ in GROUP_MARKERS],
)
def test_the_financial_form_marks_the_group_markers(number, expected):
    assert render(FORMAT, number) == expected


@pytest.mark.parametrize(
    "fmt,number,expected",
    GROUPS_IN_EVERY_GRAMMAR,
    ids=[f"{fmt}@{number}" for fmt, number, _ in GROUPS_IN_EVERY_GRAMMAR],
)
def test_the_group_markers_compose_in_every_cjk_grammar(fmt, number, expected):
    assert render(fmt, number) == expected, f"{fmt} at {number}"


def test_the_registry_class_declares_the_financial_format():
    sequence = Registry.lookup(CLASS)
    assert sequence is not None, f"{CLASS} is a builtin"
    assert sequence.type == "NumericSequence"
    assert sequence.name == CLASS
    assert sequence.properties.get("format") == FORMAT
    # The registry sequence renders the format's own values: the class is
    # the format's public face.
    for number, expected in ALL_FINANCIAL:
        assert value_for(sequence, number) == expected, f"{CLASS} at {number}"


def test_the_financial_form_rejects_non_positive_values():
    with pytest.raises(KaleidlError):
        render(FORMAT, 0)
    # The counter form is untouched: it keeps its own class and its own
    # tens rule.
    counter = Registry.lookup("ChineseLedgerNumericSequence")
    assert counter is not None
    assert counter.properties.get("format") == "chinese_ledger"


@pytest.mark.parametrize(
    "fmt,number,expected",
    ORACLE,
    ids=[f"{fmt}@{number}" for fmt, number, _ in ORACLE],
)
def test_every_cjk_oracle_position(fmt, number, expected):
    assert render(fmt, number) == expected, f"{fmt} at {number}"


@pytest.mark.parametrize(
    "name,number,expected",
    NATIVE_ORACLE,
    ids=[f"{name}@{number}" for name, number, _ in NATIVE_ORACLE],
)
def test_the_native_backend_renders_the_oracle_strings(name, number, expected):
    assert native.sequence_value(name, number) == expected, (
        f"{name} at {number}"
    )
