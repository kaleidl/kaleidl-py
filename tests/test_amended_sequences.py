"""The MN 112 sequences amendment (metanorma/docs#16, the enclosed
numeral sequences, and #17, the extended built-in numeral systems):
the fourteen built-ins the amended spec rules on -- three enclosed
families, seven positional digit mappings, three letter-numeral
traditions and the Chinese ledger numerals -- asserted against the
rules the spec states and against independent character data:

* the positional and enclosed forms are the code points the spec
  names (zero code points for the digit mappings, the U+2460, U+2474,
  U+3251, U+32B1 and U+3280 runs for the enclosed forms);
* the Ethiopic numerals are the UCD numeric values of their
  characters (U+1369-U+137C all carry `Numeric_Value`);
* the Armenian and Georgian tables are cross-checked against CLDR's
  `%armenian-upper` and `%georgian` rule sets
  (common/rbnf/root.xml) -- the Mkhedruli and Armenian capital
  letters carry no numeric property in the UCD, so the letter values
  come from the tradition as CLDR records it.

The position oracle is the core's tests/amended_sequences.rs, mirrored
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


# The fourteen amended formats with their rendering at the positions
# every family is asked about. Expectations follow the spec's stated
# ranges and the character data above.
AMENDED = [
    (
        "thai",
        [
            (1, "๑"),
            (2, "๒"),
            (10, "๑๐"),
            (11, "๑๑"),
            (20, "๒๐"),
            (21, "๒๑"),
            (36, "๓๖"),
            (50, "๕๐"),
            (51, "๕๑"),
            (100, "๑๐๐"),
            (101, "๑๐๑"),
            (1000, "๑๐๐๐"),
        ],
    ),
    (
        "devanagari",
        [
            (1, "१"),
            (2, "२"),
            (10, "१०"),
            (11, "११"),
            (20, "२०"),
            (21, "२१"),
            (36, "३६"),
            (50, "५०"),
            (51, "५१"),
            (100, "१००"),
            (101, "१०१"),
            (1000, "१०००"),
        ],
    ),
    (
        "bengali",
        [
            (1, "১"),
            (2, "২"),
            (10, "১০"),
            (11, "১১"),
            (20, "২০"),
            (21, "২১"),
            (36, "৩৬"),
            (50, "৫০"),
            (51, "৫১"),
            (100, "১০০"),
            (101, "১০১"),
            (1000, "১০০০"),
        ],
    ),
    (
        "khmer",
        [
            (1, "១"),
            (2, "២"),
            (10, "១០"),
            (11, "១១"),
            (20, "២០"),
            (21, "២១"),
            (36, "៣៦"),
            (50, "៥០"),
            (51, "៥១"),
            (100, "១០០"),
            (101, "១០១"),
            (1000, "១០០០"),
        ],
    ),
    (
        "lao",
        [
            (1, "໑"),
            (2, "໒"),
            (10, "໑໐"),
            (11, "໑໑"),
            (20, "໒໐"),
            (21, "໒໑"),
            (36, "໓໖"),
            (50, "໕໐"),
            (51, "໕໑"),
            (100, "໑໐໐"),
            (101, "໑໐໑"),
            (1000, "໑໐໐໐"),
        ],
    ),
    (
        "myanmar",
        [
            (1, "၁"),
            (2, "၂"),
            (10, "၁၀"),
            (11, "၁၁"),
            (20, "၂၀"),
            (21, "၂၁"),
            (36, "၃၆"),
            (50, "၅၀"),
            (51, "၅၁"),
            (100, "၁၀၀"),
            (101, "၁၀၁"),
            (1000, "၁၀၀၀"),
        ],
    ),
    (
        "extended_arabic",
        [
            (1, "۱"),
            (2, "۲"),
            (10, "۱۰"),
            (11, "۱۱"),
            (20, "۲۰"),
            (21, "۲۱"),
            (36, "۳۶"),
            (50, "۵۰"),
            (51, "۵۱"),
            (100, "۱۰۰"),
            (101, "۱۰۱"),
            (1000, "۱۰۰۰"),
        ],
    ),
    (
        "circled",
        [
            (1, "①"),
            (2, "②"),
            (10, "⑩"),
            (11, "⑪"),
            (20, "⑳"),
            (21, "㉑"),
            (36, "㊱"),
            (50, "㊿"),
            (51, "51"),
            (100, "100"),
            (101, "101"),
            (1000, "1000"),
        ],
    ),
    (
        "parenthesized",
        [
            (1, "⑴"),
            (2, "⑵"),
            (10, "⑽"),
            (11, "⑾"),
            (20, "⒇"),
            (21, "(21)"),
            (36, "(36)"),
            (50, "(50)"),
            (51, "(51)"),
            (100, "(100)"),
            (101, "(101)"),
            (1000, "(1000)"),
        ],
    ),
    (
        "cjk_circled",
        [
            (1, "㊀"),
            (2, "㊁"),
            (10, "㊉"),
            (11, "十一"),
            (20, "二十"),
            (21, "二十一"),
            (36, "三十六"),
            (50, "五十"),
            (51, "五十一"),
            (100, "一百"),
            (101, "一百一"),
            (1000, "一千"),
        ],
    ),
    (
        "armenian",
        [
            (1, "Ա"),
            (2, "Բ"),
            (10, "Ժ"),
            (11, "ԺԱ"),
            (20, "Ի"),
            (21, "ԻԱ"),
            (36, "ԼԶ"),
            (50, "Ծ"),
            (51, "ԾԱ"),
            (100, "Ճ"),
            (101, "ՃԱ"),
            (1000, "Ռ"),
        ],
    ),
    (
        "georgian",
        [
            (1, "ა"),
            (2, "ბ"),
            (10, "ი"),
            (11, "ია"),
            (20, "კ"),
            (21, "კა"),
            (36, "ლვ"),
            (50, "ნ"),
            (51, "ნა"),
            (100, "რ"),
            (101, "რა"),
            (1000, "ჩ"),
        ],
    ),
    (
        "ethiopic",
        [
            (1, "፩"),
            (2, "፪"),
            (10, "፲"),
            (11, "፲፩"),
            (20, "፳"),
            (21, "፳፩"),
            (36, "፴፮"),
            (50, "፶"),
            (51, "፶፩"),
            (100, "፻"),
            (101, "፻፩"),
            (1000, "፲፻"),
        ],
    ),
    (
        "chinese_ledger",
        [
            (1, "壹"),
            (2, "贰"),
            (10, "拾"),
            (11, "拾壹"),
            (20, "贰拾"),
            (21, "贰拾壹"),
            (36, "叁拾陆"),
            (50, "伍拾"),
            (51, "伍拾壹"),
            (100, "壹佰"),
            (101, "壹佰壹"),
            (1000, "壹仟"),
        ],
    ),
]


# The fourteen registry classes, in the amendment's own grouping, each
# with the format it declares.
REGISTRY = [
    # Enclosed sequences.
    ("CircledNumericSequence", "circled"),
    ("ParenthesizedNumericSequence", "parenthesized"),
    ("CJKCircledNumericSequence", "cjk_circled"),
    # Positional numeral systems (extended).
    ("ThaiNumericSequence", "thai"),
    ("DevanagariNumericSequence", "devanagari"),
    ("BengaliNumericSequence", "bengali"),
    ("KhmerNumericSequence", "khmer"),
    ("LaoNumericSequence", "lao"),
    ("MyanmarNumericSequence", "myanmar"),
    ("ExtendedArabicNumericSequence", "extended_arabic"),
    # Letter-numeral traditions.
    ("ArmenianNumericSequence", "armenian"),
    ("GeorgianNumericSequence", "georgian"),
    ("EthiopicNumericSequence", "ethiopic"),
    # Ledger numerals.
    ("ChineseLedgerNumericSequence", "chinese_ledger"),
]


# The UCD `Numeric_Value` of every Ethiopic number character.
ETHIOPIC_UCD = [
    ("፩", 1),
    ("፪", 2),
    ("፫", 3),
    ("፬", 4),
    ("፭", 5),
    ("፮", 6),
    ("፯", 7),
    ("፰", 8),
    ("፱", 9),
    ("፲", 10),
    ("፳", 20),
    ("፴", 30),
    ("፵", 40),
    ("፶", 50),
    ("፷", 60),
    ("፸", 70),
    ("፹", 80),
    ("፺", 90),
    ("፻", 100),
    ("፼", 10000),
]


# CLDR's `%armenian-upper`, `%georgian` and `%ethiopic` rule sets
# (common/rbnf/root.xml) spell these values exactly so.
CLDR = [
    (
        "armenian",
        [
            (11, "ԺԱ"),
            (21, "ԻԱ"),
            (36, "ԼԶ"),
            (101, "ՃԱ"),
            (1000, "Ռ"),
            (9000, "Ք"),
        ],
    ),
    (
        "georgian",
        [
            (8, "ჱ"),
            (11, "ია"),
            (21, "კა"),
            (60, "ჲ"),
            (36, "ლვ"),
            (101, "რა"),
            (1000, "ჩ"),
            (9000, "ჰ"),
            (10000, "ჵ"),
            (12345, "ჵცტმე"),
        ],
    ),
    (
        "ethiopic",
        [
            (11, "፲፩"),
            (21, "፳፩"),
            (36, "፴፮"),
            (100, "፻"),
            (101, "፻፩"),
            (111, "፻፲፩"),
            (200, "፪፻"),
            (1000, "፲፻"),
            (10000, "፼"),
            (10001, "፼፩"),
            (20000, "፪፼"),
            (12345, "፼፳፫፻፵፭"),
        ],
    ),
]


# Each positional system is the decimal positional system with its own
# zero code point, so the digit shapes follow the decimal string.
ZEROS = [
    ("arabic_indic", 0x0660),
    ("extended_arabic", 0x06F0),
    ("devanagari", 0x0966),
    ("bengali", 0x09E6),
    ("myanmar", 0x1040),
    ("thai", 0x0E50),
    ("lao", 0x0ED0),
    ("khmer", 0x17E0),
]

# Values above the traditions' tables: the greedy additive algorithm
# keeps summing the letters it has, as the Roman formatter repeats M
# above 3999. Armenian names no mark above its thousands (CLDR uses a
# presentation form there), so 10000 reads as 9000 + 1000; the Georgian
# table does carry the 10000 letter.
ABOVE_TABLES = [
    ("armenian", 10000, "ՔՌ"),
    ("georgian", 20000, "ჵჵ"),
    ("chinese_ledger", 1260, "壹仟贰佰陆拾"),
    ("chinese", 1260, "一千二百六十"),
]

# "Compounds follow the Chinese numeral grammar": the ledger table drops
# the single unit before the tens marker and leaves internal zeros
# unmarked, exactly as the common numerals do -- here as
# (number, common, ledger).
LEDGER_GRAMMAR = [
    (10, "十", "拾"),
    (12, "十二", "拾贰"),
    (20, "二十", "贰拾"),
    (108, "一百八", "壹佰捌"),
    (1000, "一千", "壹仟"),
]

AMENDED_CASES = [
    (fmt, number, expected)
    for fmt, cases in AMENDED
    for number, expected in cases
]


def render(fmt, number):
    return Formatters.format(fmt, number)


def code_points(value):
    return [ord(character) for character in value]


def registry_name(fmt):
    """The builtin registry class declaring `fmt`: the classes are the
    formats' public face."""
    return next(
        name for name, (_, properties) in BUILTIN_SEQUENCE_SPECS.items()
        if properties.get("format") == fmt
    )


def ucd_value(character):
    for known, value in ETHIOPIC_UCD:
        if known == character:
            return value
    raise AssertionError(f"{character} is an Ethiopic number character")


HUNDRED_MARK = next(c for c, value in ETHIOPIC_UCD if value == 100)
TEN_THOUSAND_MARK = next(c for c, value in ETHIOPIC_UCD if value == 10000)


# The native backend (the Rust engine built into the wheel) renders the
# same oracle strings through the extension's sequence_value; the cases
# are empty when the extension is absent, so the pure run skips once.
NATIVE_CASES = [
    (registry_name(fmt), number, expected)
    for fmt, cases in AMENDED + CLDR
    for number, expected in cases
] + [
    (registry_name(fmt), number, expected)
    for fmt, number, expected in ABOVE_TABLES
] + [
    (registry_name(fmt), number, expected)
    for number, common, ledger in LEDGER_GRAMMAR
    for fmt, expected in (("chinese", common), ("chinese_ledger", ledger))
] if native is not None and kaleidl.NATIVE else []


@pytest.mark.parametrize(
    "fmt,number,expected",
    AMENDED_CASES,
    ids=[f"{fmt}@{number}" for fmt, number, _ in AMENDED_CASES],
)
def test_every_amended_format_renders_the_spec_positions(
    fmt, number, expected
):
    assert render(fmt, number) == expected, f"{fmt} at {number}"


@pytest.mark.parametrize(
    "name,fmt", REGISTRY, ids=[name for name, _ in REGISTRY]
)
def test_the_registry_classes_declare_their_format(name, fmt):
    sequence = Registry.lookup(name)
    assert sequence is not None, f"{name} is a builtin"
    assert sequence.type == "NumericSequence", name
    assert sequence.name == name
    assert sequence.properties.get("format") == fmt, name
    # The registry sequence renders the format's own values: the
    # classes are the formats' public face.
    for number, expected in dict(AMENDED)[fmt]:
        assert value_for(sequence, number) == expected, f"{name} at {number}"


def test_the_extended_arabic_digits_are_a_right_to_left_sequence():
    # The spec names the extended Arabic-Indic digits a right-to-left
    # sequence, as it does the Arabic-Indic ones.
    extended = Registry.lookup("ExtendedArabicNumericSequence")
    assert extended.properties.get("char_direction") == "rtl"


@pytest.mark.parametrize("fmt,zero", ZEROS, ids=[f for f, _ in ZEROS])
def test_the_positional_systems_map_the_decimal_digits_through_their_zero(
    fmt, zero
):
    for number, decimal in [(1, "1"), (9, "9"), (10, "10"), (123, "123")]:
        expected = [zero + int(digit) for digit in decimal]
        assert code_points(render(fmt, number)) == expected, f"{fmt} {number}"


def test_the_enclosed_ranges_end_where_the_spec_says():
    # Primary circled forms U+2460-U+2473, the extended runs U+3251-U+325F
    # and U+32B1-U+32BF, then plain decimals.
    assert code_points(render("circled", 1)) == [0x2460]
    assert code_points(render("circled", 20)) == [0x2473]
    assert code_points(render("circled", 21)) == [0x3251]
    assert code_points(render("circled", 35)) == [0x325F]
    assert code_points(render("circled", 36)) == [0x32B1]
    assert code_points(render("circled", 50)) == [0x32BF]
    assert render("circled", 51) == "51"

    # Parenthesized forms U+2474-U+2487, then ordinary parentheses.
    assert code_points(render("parenthesized", 1)) == [0x2474]
    assert code_points(render("parenthesized", 20)) == [0x2487]
    assert render("parenthesized", 21) == "(21)"
    assert render("parenthesized", 123) == "(123)"

    # Circled CJK forms U+3280-U+3289, then the Chinese compounds --
    # including the grammar's unmarked internal zero (101).
    assert code_points(render("cjk_circled", 1)) == [0x3280]
    assert code_points(render("cjk_circled", 10)) == [0x3289]
    assert render("cjk_circled", 11) == "十一"
    assert render("cjk_circled", 101) == render("chinese", 101)


def test_the_armenian_letters_carry_the_code_points_the_spec_names():
    # Units U+0531, decades U+053A, hundreds U+0543 and the thousands
    # starting at U+054C -- each magnitude is a contiguous run, so the
    # letters between follow in order.
    assert code_points(render("armenian", 1)) == [0x0531]
    assert code_points(render("armenian", 9)) == [0x0539]
    assert code_points(render("armenian", 10)) == [0x053A]
    assert code_points(render("armenian", 90)) == [0x0542]
    assert code_points(render("armenian", 100)) == [0x0543]
    assert code_points(render("armenian", 900)) == [0x054B]
    assert code_points(render("armenian", 1000)) == [0x054C]
    assert code_points(render("armenian", 9000)) == [0x0554]


@pytest.mark.parametrize(
    "fmt,number,expected",
    [(fmt, number, expected) for fmt, cases in CLDR
     for number, expected in cases],
    ids=[f"{fmt}@{number}" for fmt, cases in CLDR
         for number, _ in cases],
)
def test_the_letter_numeral_traditions_match_cldr(fmt, number, expected):
    # The letter values compose additively and descending in the two
    # alphabetic traditions, and the Ethiopic marks carry the count
    # before them.
    assert render(fmt, number) == expected, f"{fmt} at {number}"


def test_the_ethiopic_numerals_are_the_ucd_number_characters():
    # The units run U+1369 ... U+1371, the tens run U+1372 ... U+137A,
    # the hundred mark U+137B and the ten-thousand mark U+137C -- each
    # character renders its own UCD Numeric_Value.
    assert code_points(render("ethiopic", 1)) == [0x1369]
    assert code_points(render("ethiopic", 9)) == [0x1371]
    assert code_points(render("ethiopic", 10)) == [0x1372]
    assert code_points(render("ethiopic", 90)) == [0x137A]
    assert code_points(render("ethiopic", 100)) == [0x137B]
    assert code_points(render("ethiopic", 10000)) == [0x137C]
    for character, value in ETHIOPIC_UCD:
        assert render("ethiopic", value)[0] == character, (
            f"the Ethiopic numeral for {value}"
        )


def test_the_ethiopic_composition_arithmetizes_as_the_ucd_values_read():
    # Tens followed by units: for 11 through 99 the rendered characters'
    # UCD Numeric_Values sum to the number.
    for number in range(11, 100):
        rendered = render("ethiopic", number)
        assert sum(ucd_value(c) for c in rendered) == number, (
            f"ethiopic {number} renders {rendered}"
        )

    # A mark carries the count spelled before it and the remainder after
    # it, the bare mark standing for a count of one: the characters
    # before the mark sum to the count, the characters after it to the
    # remainder, so ten-hundred reads as 10 x 100 and the bare hundred
    # mark as 100.
    def assert_mark(number, mark, scale):
        rendered = render("ethiopic", number)
        before, separator, after = rendered.partition(mark)
        assert separator, f"ethiopic {number} renders {rendered} without {mark}"
        count = 1 if not before else sum(ucd_value(c) for c in before)
        rest = sum(ucd_value(c) for c in after)
        assert (count, rest, count * scale + rest) == (
            number // scale, number % scale, number
        ), f"ethiopic {number} renders {rendered}"

    for number in [100, 200, 350, 999, 1000, 9000]:
        assert_mark(number, HUNDRED_MARK, 100)
    for number in [10000, 10001, 20000, 20099]:
        assert_mark(number, TEN_THOUSAND_MARK, 10000)


@pytest.mark.parametrize(
    "fmt,number,expected",
    ABOVE_TABLES,
    ids=[f"{fmt}@{number}" for fmt, number, _ in ABOVE_TABLES],
)
def test_values_above_the_traditions_tables_compose_additively(
    fmt, number, expected
):
    assert render(fmt, number) == expected, f"{fmt} at {number}"


@pytest.mark.parametrize(
    "number,common,ledger",
    LEDGER_GRAMMAR,
    ids=[str(number) for number, _, _ in LEDGER_GRAMMAR],
)
def test_the_ledger_numerals_share_the_chinese_compound_grammar(
    number, common, ledger
):
    # The ledger table drops the single unit before the tens marker and
    # leaves internal zeros unmarked, exactly as the common numerals do.
    assert render("chinese", number) == common
    assert render("chinese_ledger", number) == ledger


@pytest.mark.parametrize("fmt", [fmt for fmt, _ in AMENDED],
                         ids=[fmt for fmt, _ in AMENDED])
def test_the_amended_formats_reject_non_positive_values(fmt):
    with pytest.raises(KaleidlError):
        render(fmt, 0)


def test_an_unknown_format_and_an_unknown_class_raise():
    with pytest.raises(KaleidlError):
        render("cyrillic_upper", 1)
    assert Registry.lookup("ThaiCharacterSequence") is None


@pytest.mark.parametrize(
    "name,number,expected",
    NATIVE_CASES,
    ids=[f"{name}@{number}" for name, number, _ in NATIVE_CASES],
)
def test_the_native_backend_renders_the_oracle_strings(name, number, expected):
    assert native.sequence_value(name, number) == expected, (
        f"{name} at {number}"
    )
