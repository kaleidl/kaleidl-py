"""kaleidl: MN 112 labeling engine (Python port of the Ruby kaleidl reference).

Conformance contract: kaleidl/kaleidl-testsuite. Faithful port of
Kaleidl::Runtime::Engine: the element's label resolves through the
association chain (declared context first, then ancestors nearest-first;
contexts that bind no labeller for the type are skipped — they scope but
do not label), counters are scoped by the declaring carrier element and
restart per hierarchical scope, %pn chains through the labeller parent
tree with an element-type fallback, and templates render %n, %pn,
%parent, %self with {key} vocabulary tokens resolved through the host
labels dictionary and the English default vocabulary.

Backends: the pure-Python engine below is the reference implementation
and the always-available fallback. When this distribution's own PyO3
extension is built (kaleidl._native — the Rust kaleidl engine of
kaleidl/kaleidl-rs, compiled by maturin when the kaleidl wheel is
built), the file-level profile loaders and the engine delegate to it
and rebuild this port's own Label/Result objects from the returned
plain-data maps — the public surface is identical either way, guarded
by tests/test_native.py. The NATIVE flag records which backend served
the run; an unbuilt source checkout or KALEIDL_PURE=1 forces the
pure-Python engine.

Public surface mirroring the Ruby reference (testsuite audit,
kaleidl#28 item 3): the full Label fields and the Runtime::Result
accessors (engine.result), the Profile named tables (style, typed
lookups and *_names listings), the public sequence evaluation
(value_for + Registry over BUILTIN_SEQUENCE_SPECS) and the
ContentElement completeness (definition, add_child, depth-first each).
"""

from __future__ import annotations

import functools
import importlib.resources
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import yaml


class KaleidlError(Exception):
    """Base error class for all LADL failures (the gem's Kaleidl::Error)."""


class ParseError(KaleidlError):
    """A profile document cannot be parsed."""


class ResolutionError(KaleidlError):
    """A profile references an instance that does not exist."""


class SequenceExhaustedError(KaleidlError):
    """A sequence is asked for a position it cannot produce."""


CYRILLIC_UPPER = [
    "А", "Б", "В", "Г", "Д", "Е", "Ж", "З", "И", "Й", "К", "Л", "М", "Н",
    "О", "П", "Р", "С", "Т", "У", "Ф", "Х", "Ц", "Ч", "Ш", "Щ", "Ъ", "Ы",
    "Ь", "Э", "Ю", "Я",
]
CYRILLIC_LOWER = [c.lower() for c in CYRILLIC_UPPER]
GREEK_UPPER = [
    "Α", "Β", "Γ", "Δ", "Ε", "Ζ", "Η", "Θ", "Ι", "Κ", "Λ", "Μ", "Ν", "Ξ",
    "Ο", "Π", "Ρ", "Σ", "Τ", "Υ", "Φ", "Χ", "Ψ", "Ω",
]
GREEK_LOWER = [c.lower() for c in GREEK_UPPER]
HEBREW = [
    "א", "ב", "ג", "ד", "ה", "ו", "ז", "ח", "ט", "י", "כ", "ל", "מ", "נ",
    "ס", "ע", "פ", "צ", "ק", "ר", "ש", "ת",
]
KATAKANA_IROHA = [
    "イ", "ロ", "ハ", "ニ", "ホ", "ヘ", "ト", "チ", "リ", "ヌ", "ル", "ヲ",
    "ワ", "カ", "ヨ", "タ", "レ", "ソ", "ツ", "ネ", "ナ", "ラ", "ム", "ウ",
    "ヰ", "ノ", "オ", "ク", "ヤ", "マ", "ケ", "フ", "コ", "エ", "テ", "ア",
    "サ", "キ", "ユ", "メ", "ミ", "シ", "ヱ", "ヒ", "モ", "セ", "ス",
]
KATAKANA = [
    "ア", "イ", "ウ", "エ", "オ", "カ", "キ", "ク", "ケ", "コ", "サ", "シ",
    "ス", "セ", "ソ", "タ", "チ", "ツ", "テ", "ト", "ナ", "ニ", "ヌ", "ネ",
    "ノ", "ハ", "ヒ", "フ", "ヘ", "ホ", "マ", "ミ", "ム", "メ", "モ", "ヤ",
    "ユ", "ヨ", "ラ", "リ", "ル", "レ", "ロ", "ワ", "ヲ", "ン",
]
HANGUL = [
    "가", "나", "다", "라", "마", "바", "사", "아", "자", "차", "카", "타",
    "파", "하",
]
ARABIC_ABJAD = [
    "أ", "ب", "ج", "د", "ه", "و", "ز", "ح", "ط", "ي", "ك", "ل", "م", "ن",
    "س", "ع", "ف", "ص", "ق", "ر", "ش", "ت", "ث", "خ", "ذ", "ض", "ظ", "غ",
]


def _numeric_spec(fmt):
    return ("NumericSequence", {
        "initial_value": 1, "increment": 1, "format": fmt,
    })


# The default sequences required of a LADL-compliant runtime (MN 112
# "NumericSequence"); built fresh on each lookup — the thirty-four MN 112
# default sequences by instance name. Fifteen come from the published
# spec; the enclosed, positional, letter-numeral and ledger families from
# its sequences amendment; the four national-standards character
# sequences (the iroha and gojuon katakana, hangul and the Arabic abjad)
# from the i18n/l10n alignment.
BUILTIN_SEQUENCE_SPECS = {
    "DecimalNumericSequence": _numeric_spec("decimal"),
    "ArabicNumericSequence": _numeric_spec("arabic_indic"),
    "ArabicIndicNumericSequence": (
        "NumericSequence",
        {"initial_value": 1, "increment": 1, "format": "arabic_indic",
         "char_direction": "rtl"},
    ),
    "RomanUpperNumericSequence": _numeric_spec("roman_upper"),
    "RomanLowerNumericSequence": _numeric_spec("roman_lower"),
    "AlphaUpperNumericSequence": _numeric_spec("alpha_upper"),
    "AlphaLowerNumericSequence": _numeric_spec("alpha_lower"),
    "ChineseNumericSequence": _numeric_spec("chinese"),
    "JapaneseNumericSequence": _numeric_spec("japanese"),
    "KoreanNumericSequence": _numeric_spec("korean"),
    # MN 112 "Enclosed sequences".
    "CircledNumericSequence": _numeric_spec("circled"),
    "ParenthesizedNumericSequence": _numeric_spec("parenthesized"),
    "CJKCircledNumericSequence": _numeric_spec("cjk_circled"),
    # MN 112 "Positional numeral systems (extended)".
    "ThaiNumericSequence": _numeric_spec("thai"),
    "DevanagariNumericSequence": _numeric_spec("devanagari"),
    "BengaliNumericSequence": _numeric_spec("bengali"),
    "KhmerNumericSequence": _numeric_spec("khmer"),
    "LaoNumericSequence": _numeric_spec("lao"),
    "MyanmarNumericSequence": _numeric_spec("myanmar"),
    # The extended Arabic-Indic digits are a right-to-left sequence.
    "ExtendedArabicNumericSequence": (
        "NumericSequence",
        {"initial_value": 1, "increment": 1, "format": "extended_arabic",
         "char_direction": "rtl"},
    ),
    # MN 112 "Letter-numeral traditions".
    "ArmenianNumericSequence": _numeric_spec("armenian"),
    "GeorgianNumericSequence": _numeric_spec("georgian"),
    "EthiopicNumericSequence": _numeric_spec("ethiopic"),
    # MN 112 "Ledger numerals": the counter form, then the
    # financial-instrument form of the same numerals.
    "ChineseLedgerNumericSequence": _numeric_spec("chinese_ledger"),
    "ChineseLedgerFinancialNumericSequence": (
        _numeric_spec("chinese_ledger_financial")
    ),
    "CyrillicUpperCharacterSequence": (
        "CharacterSequence",
        {"characters": list(CYRILLIC_UPPER), "expansion_rule": "prepend_prefix"},
    ),
    "CyrillicLowerCharacterSequence": (
        "CharacterSequence",
        {"characters": list(CYRILLIC_LOWER), "expansion_rule": "prepend_prefix"},
    ),
    "GreekUpperCharacterSequence": (
        "CharacterSequence",
        {"characters": list(GREEK_UPPER), "expansion_rule": "prepend_prefix"},
    ),
    "GreekLowerCharacterSequence": (
        "CharacterSequence",
        {"characters": list(GREEK_LOWER), "expansion_rule": "prepend_prefix"},
    ),
    "HebrewNumericSequence": (
        "CharacterSequence",
        {"characters": list(HEBREW), "expansion_rule": "prepend_prefix"},
    ),
    # The national-standards character sequences: the Japanese iroha and
    # gojuon orderings, the Korean alphabet and the Arabic abjad.
    "KatakanaIrohaCharacterSequence": (
        "CharacterSequence",
        {"characters": list(KATAKANA_IROHA), "expansion_rule": "prepend_prefix"},
    ),
    "KatakanaCharacterSequence": (
        "CharacterSequence",
        {"characters": list(KATAKANA), "expansion_rule": "prepend_prefix"},
    ),
    "HangulCharacterSequence": (
        "CharacterSequence",
        {"characters": list(HANGUL), "expansion_rule": "prepend_prefix"},
    ),
    # The Arabic abjad is written right to left.
    "ArabicAbjadCharacterSequence": (
        "CharacterSequence",
        {"characters": list(ARABIC_ABJAD), "expansion_rule": "prepend_prefix",
         "char_direction": "rtl"},
    ),
}

@dataclass(frozen=True)
class CjkGrammar:
    """One East-Asian compound-numeral grammar: the digit table, the three
    magnitude markers inside a four-digit group and the markers of the
    groups beyond it. The Chinese, Japanese and Korean systems and the
    amendment's two Chinese ledger conventions all compound alike — they
    differ only in this table."""

    units: tuple[str, ...]
    ten: str
    hundred: str
    thousand: str
    # The 10^4 group markers, least significant first — 万, 亿. Above the
    # last of them the grammar repeats it, as the additive traditions
    # repeat their largest letter above their tables.
    groups: tuple[str, ...]
    # The financial-instrument rule: the tens position always carries its
    # unit, so 10 reads 壹拾 and 110 壹佰壹拾, where the common numerals
    # drop a lone unit before the tens marker (十, 一百十).
    mandatory_unit_on_tens: bool
    # An empty position inside a compound reads 零 — 105 = 壹佰零伍 —
    # where the common numerals leave it unmarked (一百五).
    zero_on_empty_position: bool


# The alteration-resistant "ledger" digits (壹, 贰, 叁 …), shared by the
# two ledger conventions; the common numerals spell the same values
# 一, 二, 三 ….
LEDGER_UNITS = ("零", "壹", "贰", "叁", "肆", "伍", "陆", "柒", "捌", "玖")


class Formatters:
    """Labeling formats: renders a 1-based numeric value in a particular
    alphanumeric system (MN 112 "labeling format"). Raises on an unknown
    format or a non-positive value."""

    ROMAN = [
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
        (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
        (5, "V"), (4, "IV"), (1, "I"),
    ]

    # The Armenian letter-numeral tradition (MN 112 "Letter-numeral
    # traditions"), descending: units Ա–Թ (1–9, U+0531–U+0539), decades
    # Ժ–Ղ (10–90, U+053A–U+0542), hundreds Ճ–Ջ (100–900, U+0543–U+054B) and
    # thousands Ռ onwards (1000–9000, U+054C–U+0554). Additive with no
    # subtractive forms — ԺԱ = 11 — as in CLDR's `%armenian-upper` rules.
    ARMENIAN = [
        (9000, "Ք"), (8000, "Փ"), (7000, "Ւ"), (6000, "Ց"), (5000, "Ր"),
        (4000, "Տ"), (3000, "Վ"), (2000, "Ս"), (1000, "Ռ"),
        (900, "Ջ"), (800, "Պ"), (700, "Չ"), (600, "Ո"), (500, "Շ"),
        (400, "Ն"), (300, "Յ"), (200, "Մ"), (100, "Ճ"),
        (90, "Ղ"), (80, "Ձ"), (70, "Հ"), (60, "Կ"), (50, "Ծ"),
        (40, "Խ"), (30, "Լ"), (20, "Ի"), (10, "Ժ"),
        (9, "Թ"), (8, "Ը"), (7, "Է"), (6, "Զ"), (5, "Ե"),
        (4, "Դ"), (3, "Գ"), (2, "Բ"), (1, "Ա"),
    ]

    # The Georgian letter-numeral tradition, descending. Unlike Armenian
    # the numeral alphabet is not the modern letter order — it runs
    # through the archaic letters ჱ (8), ჲ (60), ჴ (7000) and ჵ (10000) —
    # so the values are spelled out one by one (CLDR's `%georgian` rules;
    # the Mkhedruli letters carry no numeric property in the UCD).
    GEORGIAN = [
        (10000, "ჵ"), (9000, "ჰ"), (8000, "ჯ"), (7000, "ჴ"), (6000, "ხ"),
        (5000, "ჭ"), (4000, "წ"), (3000, "ძ"), (2000, "ც"), (1000, "ჩ"),
        (900, "შ"), (800, "ყ"), (700, "ღ"), (600, "ქ"), (500, "ფ"),
        (400, "უ"), (300, "ტ"), (200, "ს"), (100, "რ"),
        (90, "ჟ"), (80, "პ"), (70, "ო"), (60, "ჲ"), (50, "ნ"),
        (40, "მ"), (30, "ლ"), (20, "კ"), (10, "ი"),
        (9, "თ"), (8, "ჱ"), (7, "ზ"), (6, "ვ"), (5, "ე"),
        (4, "დ"), (3, "გ"), (2, "ბ"), (1, "ა"),
    ]

    CJK = {
        "chinese": CjkGrammar(
            units=("零", "一", "二", "三", "四", "五", "六", "七", "八", "九"),
            ten="十", hundred="百", thousand="千",
            groups=("万", "亿"),
            mandatory_unit_on_tens=False, zero_on_empty_position=False,
        ),
        "japanese": CjkGrammar(
            units=("零", "一", "二", "三", "四", "五", "六", "七", "八", "九"),
            ten="十", hundred="百", thousand="千",
            groups=("万", "億"),
            mandatory_unit_on_tens=False, zero_on_empty_position=False,
        ),
        "korean": CjkGrammar(
            units=("영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"),
            ten="십", hundred="백", thousand="천",
            groups=("만", "억"),
            mandatory_unit_on_tens=False, zero_on_empty_position=False,
        ),
        # The alteration-resistant "ledger" numerals (壹, 贰, 叁...) over
        # the same grammar, with the ledger markers 拾, 佰, 仟 (MN 112
        # "Ledger numerals": compounds follow the Chinese numeral grammar).
        # This is the counter form: the tens position drops its lone unit,
        # so 10 reads 拾 and 11 拾壹, as CLDR's zh
        # `%spellout-cardinal-financial` rules it (`10: 拾[>>]`).
        "chinese_ledger": CjkGrammar(
            units=LEDGER_UNITS,
            ten="拾", hundred="佰", thousand="仟",
            groups=("万", "亿"),
            mandatory_unit_on_tens=False, zero_on_empty_position=False,
        ),
        # The financial-instrument form of the same numerals: the tens
        # position carries its unit — 10 壹拾, 11 壹拾壹, 110 壹佰壹拾 — and
        # an empty position reads 零 (105 壹佰零伍), the composition CLDR's
        # zh `%spellout-cardinal` gives the common numerals. The hundreds
        # and thousands never drop their unit, so they take no extra one
        # (100 壹佰, 1000 壹仟).
        "chinese_ledger_financial": CjkGrammar(
            units=LEDGER_UNITS,
            ten="拾", hundred="佰", thousand="仟",
            groups=("万", "亿"),
            mandatory_unit_on_tens=True, zero_on_empty_position=True,
        ),
    }

    # The positional numeral systems are digit mappings of the decimal
    # positional system (MN 112 "Positional numeral systems (extended)"):
    # each carries the same compounding behavior as the decimal digits and
    # differs only in the code point its zero sits at — Arabic-Indic
    # U+0660, Thai U+0E50, Devanagari U+0966, Bengali U+09E6, Khmer
    # U+17E0, Lao U+0ED0, Myanmar U+1040 and the extended Arabic-Indic
    # digits U+06F0.
    POSITIONAL_ZEROS = {
        "arabic_indic": 0x0660,
        "extended_arabic": 0x06F0,
        "devanagari": 0x0966,
        "bengali": 0x09E6,
        "myanmar": 0x1040,
        "thai": 0x0E50,
        "lao": 0x0ED0,
        "khmer": 0x17E0,
    }

    @classmethod
    def format(cls, fmt: str, number: int) -> str:
        if number < 1:
            raise ResolutionError(
                f"sequence value must be positive, got {number}"
            )
        if fmt == "decimal":
            return str(number)
        if fmt == "roman_upper":
            return cls._roman(number)
        if fmt == "roman_lower":
            return cls._roman(number).lower()
        if fmt == "alpha_upper":
            return cls._alpha(number)
        if fmt == "alpha_lower":
            return cls._alpha(number).lower()
        if fmt in cls.POSITIONAL_ZEROS:
            return cls._positional(cls.POSITIONAL_ZEROS[fmt], number)
        if fmt == "circled":
            return cls._circled(number)
        if fmt == "parenthesized":
            return cls._parenthesized(number)
        if fmt == "cjk_circled":
            return cls._cjk_circled(number)
        if fmt == "armenian":
            return cls._additive(number, cls.ARMENIAN)
        if fmt == "georgian":
            return cls._additive(number, cls.GEORGIAN)
        if fmt == "ethiopic":
            return cls._ethiopic(number)
        if fmt in cls.CJK:
            return cls._east_asian(fmt, number)
        raise ResolutionError(f"unknown labeling format: {fmt!r}")

    @classmethod
    def _roman(cls, number: int) -> str:
        return cls._additive(number, cls.ROMAN)

    @staticmethod
    def _additive(number: int, table: list[tuple[int, str]]) -> str:
        """The greedy descending additive algorithm — the Roman-numeral
        algorithm, shared by every additive letter-numeral tradition: the
        largest table value not above the remainder is emitted and
        subtracted. A value above the table's largest entry therefore
        repeats that entry (4000 = MMMM), which is how the traditions
        without a mark above their top letter extend."""
        out = ""
        n = number
        for value, letters in table:
            while n >= value:
                out += letters
                n -= value
        return out

    @staticmethod
    def _positional(zero: int, number: int) -> str:
        return "".join(chr(zero + int(digit)) for digit in str(number))

    @classmethod
    def _alpha(cls, number: int) -> str:
        return "".join(chr(64 + d) for d in cls.digits(number, 26))

    @classmethod
    def _east_asian(cls, fmt: str, number: int) -> str:
        grammar = cls.CJK[fmt]
        units = grammar.units
        markers = (grammar.thousand, grammar.hundred, grammar.ten)
        groups = cls._cjk_groups(number)
        out = ""
        # An empty position passed inside the compound: the financial
        # ledger form marks it 零 before the next digit, the common
        # numerals do not.
        empty_position = False
        for index, group in enumerate(groups):
            # An entire group left empty is skipped — 壹亿, not 壹亿万.
            if group == 0:
                continue
            digits = (
                group // 1000, group // 100 % 10, group // 10 % 10, group % 10,
            )
            for position, digit in enumerate(digits):
                if digit == 0:
                    if out:
                        empty_position = True
                    continue
                if empty_position and grammar.zero_on_empty_position:
                    out += units[0]
                empty_position = False
                if position < 3:
                    # The hundreds and thousands always carry their unit;
                    # the tens position drops a lone one in the common
                    # numerals.
                    out += cls._compound(
                        units, digit, markers[position],
                        drop_single_unit=(
                            position == 2 and not grammar.mandatory_unit_on_tens
                        ),
                    )
                else:
                    out += units[digit]
            out += cls._cjk_group_marker(grammar, len(groups) - index - 1)
        return out

    @staticmethod
    def _cjk_groups(number: int) -> list[int]:
        """The number as four-digit groups, most significant first —
        12,345,678 reads as the groups 1234 and 5678 — the unit the CJK
        grammars compose."""
        groups = []
        rest = number
        while rest > 0:
            groups.insert(0, rest % 10_000)
            rest //= 10_000
        return groups

    @staticmethod
    def _cjk_group_marker(grammar: CjkGrammar, index: int) -> str:
        """The marker of the group `index` places above the units: none
        for the units group, then 万, 亿, and the last marker repeated
        beyond them."""
        if index == 0:
            return ""
        return grammar.groups[min(index - 1, len(grammar.groups) - 1)]

    # Enclosed numerals (MN 112 "Enclosed sequences"): the enclosed forms
    # cover a fixed range and the sequence falls back past it — to the
    # plain decimal for the circled (beyond 50) and parenthesized (beyond
    # 20) forms, and to the Chinese compound numerals for the circled CJK
    # forms (beyond 10).

    @classmethod
    def _circled(cls, number: int) -> str:
        """Circled decimal numbers: ① … ⑳ (U+2460–U+2473), then the
        extended circled forms ㉑ … ㉟ (U+3251–U+325F) and ㊱ … ㊿
        (U+32B1–U+32BF), then plain decimals."""
        if 1 <= number <= 20:
            return chr(0x2460 + number - 1)
        if 21 <= number <= 35:
            return chr(0x3251 + number - 21)
        if 36 <= number <= 50:
            return chr(0x32B1 + number - 36)
        return str(number)

    @classmethod
    def _parenthesized(cls, number: int) -> str:
        """Decimal numbers in parentheses: ⑴ … ⒇ (U+2474–U+2487), then
        the plain decimal in ordinary parentheses — (21), (22)."""
        if number <= 20:
            return chr(0x2474 + number - 1)
        return f"({number})"

    @classmethod
    def _cjk_circled(cls, number: int) -> str:
        """Circled CJK numerals: ㊀ … ㊉ (U+3280–U+3289), then the plain
        Chinese compound numerals — 十一, 十二."""
        if number <= 10:
            return chr(0x3280 + number - 1)
        return cls._east_asian("chinese", number)

    # Ethiopic numerals, the huēta tradition (MN 112 "Letter-numeral
    # traditions"): units ፩–፱ (U+1369–U+1371), tens ፲–፺ (U+1372–U+137A),
    # the hundred mark ፻ (U+137B) and the ten-thousand mark ፼ (U+137C).
    # Tens precede units (፲፩ = 11); a mark carries the count before it,
    # the bare mark standing for one — ፻ = 100, ፪፻ = 200, ፲፻ = 1000,
    # ፼ = 10000 — as in CLDR's `%ethiopic` rules.

    @classmethod
    def _ethiopic(cls, number: int) -> str:
        if number >= 10_000:
            return cls._ethiopic_mark(number, 10_000, "\U0000137C")
        if number >= 100:
            return cls._ethiopic_mark(number, 100, "\U0000137B")
        out = ""
        tens, ones = divmod(number, 10)
        if tens > 0:
            out += cls._ethiopic_digit(0x1372, tens)
        if ones > 0:
            out += cls._ethiopic_digit(0x1369, ones)
        return out

    @classmethod
    def _ethiopic_mark(cls, number: int, scale: int, mark: str) -> str:
        """The Ethiopic mark composition: the count before `mark` —
        spelled out again, and omitted when it is one — then the
        remainder."""
        out = ""
        count = number // scale
        if count > 1:
            out += cls._ethiopic(count)
        out += mark
        rest = number % scale
        if rest > 0:
            out += cls._ethiopic(rest)
        return out

    @staticmethod
    def _ethiopic_digit(base: int, digit: int) -> str:
        return chr(base + digit - 1)

    @staticmethod
    def _compound(units, count: int, marker: str,
                  drop_single_unit: bool = True) -> str:
        prefix = "" if count == 1 and drop_single_unit else units[count]
        return f"{prefix}{marker}"

    @staticmethod
    def digits(number: int, radix: int) -> list[int]:
        """Bijective (spreadsheet-style) decomposition of a 1-based
        number into digits of the given radix."""
        digits = []
        n = number
        while n > 0:
            n -= 1
            digits.insert(0, (n % radix) + 1)
            n //= radix
        return digits


@dataclass
class Instance:
    name: str
    type: str
    properties: dict = field(default_factory=dict)

    def ref(self, key: str) -> str:
        value = self.properties.get(key)
        if isinstance(value, dict):
            return value.get("ref", "")
        return value or ""

    def refs(self, key: str) -> list[str]:
        value = self.properties.get(key)
        if value is None:
            return []
        values = value if isinstance(value, list) else [value]
        return [
            v.get("ref") if isinstance(v, dict) else v for v in values
        ]


@dataclass
class Profile:
    """A loaded LADL profile: the instance table keyed by instance
    name, with the gem's typed named tables over it — the LabelStyle
    instance, per-base-class lookups and the four name listings."""

    instances: dict[str, Instance]

    def instance(self, name: str) -> Instance | None:
        return self.instances.get(name)

    def _typed(self, name: str, *instance_types: str) -> Instance | None:
        found = self.instances.get(name)
        if found is not None and found.type in instance_types:
            return found
        return None

    def _typed_names(self, *instance_types: str) -> list[str]:
        return [
            name for name, inst in self.instances.items()
            if inst.type in instance_types
        ]

    @property
    def style(self) -> Instance | None:
        """The profile's LabelStyle instance (the gem's Profile#style)."""
        for inst in self.instances.values():
            if inst.type == "LabelStyle":
                return inst
        return None

    def labeller(self, name: str) -> Instance | None:
        return self._typed(name, "Labeller")

    def labeller_by_id(self, labeller_id: str) -> Instance | None:
        for inst in self.instances.values():
            if inst.type == "Labeller" and inst.properties.get("id") == labeller_id:
                return inst
        return None

    def context(self, name: str) -> Instance | None:
        return self._typed(name, "LabelContext")

    def template(self, name: str) -> Instance | None:
        return self._typed(name, "LabelTemplate")

    def sequence(self, name: str) -> Instance | None:
        return self._typed(name, "NumericSequence", "CharacterSequence")

    def element(self, name: str) -> Instance | None:
        """The ContentElement instance (the gem's Profile#element)."""
        return self._typed(name, "ContentElement")

    def label(self, name: str) -> Instance | None:
        """The Label instance (the gem's Profile#label)."""
        return self._typed(name, "Label")

    def labeller_names(self) -> list[str]:
        return self._typed_names("Labeller")

    def context_names(self) -> list[str]:
        return self._typed_names("LabelContext")

    def template_names(self) -> list[str]:
        return self._typed_names("LabelTemplate")

    def sequence_names(self) -> list[str]:
        return self._typed_names("NumericSequence", "CharacterSequence")


@dataclass
class Element:
    """MN 112 "ContentElement" — a content element in an information
    container that can potentially hold a LabelContext object; elements
    form the content tree, one of the three model trees of MN 112."""

    type: str
    id: str
    context: str | None = None
    children: list["Element"] = field(default_factory=list)
    definition: str | None = None
    # An explicit number the host sets on the element (an author's
    # `number="3bis"` or `number="0"`). When present the engine uses
    # it verbatim as the element's sequence value instead of the next
    # value of its sequence and chains it into the descendants'
    # hierarchical labels. An all-digit number also moves the counter,
    # so the next sibling follows on from it ("0" then 1, "10" then
    # 11); any other ("3bis") leaves the counter alone. No other
    # counter changes.
    number: str | None = None

    @property
    def label_context(self):
        """The gem's label_context name for the context association."""
        return self.context

    @label_context.setter
    def label_context(self, value):
        self.context = value

    def add_child(self, child: "Element") -> "Element":
        self.children.append(child)
        return child

    def each(self):
        """Depth-first enumeration of the subtree rooted at this
        element (the gem's ContentElement#each)."""
        yield self
        for child in self.children:
            yield from child.each()


@dataclass
class Label:
    """MN 112 "Label" — a machine-readable label assigned to a content
    element: the rendered local (`value`) and global (`reference`, the
    gem's `global_value`) strings plus the intermediate values used to
    build them. Conscious delta: no runtime element backref — the
    Result carries the element association instead."""

    value: str
    reference: str
    hierarchical: str | None = None
    sequence_value: str | None = None
    position: int | None = None
    labeller_id: str | None = None
    content_element: str | None = None

    @property
    def global_value(self) -> str:
        """The gem's name for the rendered global label string."""
        return self.reference


class Result:
    """The output of a labeling run: the Label assigned to each content
    element, in document order, with lookup by element identity (the
    gem's Runtime::Result). Elements are tracked by object identity —
    two distinct elements sharing an id resolve separately."""

    def __init__(self):
        self._labels: list[Label] = []
        self._by_element: dict[int, Label] = {}
        self._elements: list[Element | None] = []

    def add(self, label: Label, element: Element | None = None) -> Label:
        self._labels.append(label)
        self._elements.append(element)
        if element is not None:
            self._by_element[id(element)] = label
        return label

    def __iter__(self):
        return iter(self._labels)

    def __len__(self) -> int:
        return len(self._labels)

    def is_empty(self) -> bool:
        return not self._labels

    def label_for(self, element: Element) -> Label | None:
        """The label for the given content element, or None."""
        return self._by_element.get(id(element))

    def local_for(self, element: Element) -> str | None:
        """The rendered local label for the given content element, or None."""
        label = self.label_for(element)
        return label.value if label is not None else None

    def global_for(self, element: Element) -> str | None:
        """The rendered global label for the given content element, or None."""
        label = self.label_for(element)
        return label.reference if label is not None else None

    def labels_by_element_id(self) -> dict[str, Label]:
        """Labels keyed by the content element id (elements without an
        id are omitted)."""
        out: dict[str, Label] = {}
        for element, label in zip(self._elements, self._labels):
            if element is not None and element.id:
                out[element.id] = label
        return out


class Registry:
    """The default labeling sequences a LADL-compliant runtime must
    provide (MN 112 "NumericSequence"), backed by
    BUILTIN_SEQUENCE_SPECS — the Python shape of
    Sequences::Registry."""

    @classmethod
    def defaults(cls) -> dict[str, Instance]:
        """The built-in sequences by instance name. The sequence
        objects are pure position→string formatters (value_for carries
        no internal counter), so sharing them across labellers is safe;
        a fresh mapping is built per call to protect the registry."""
        return {
            name: Instance(
                name=name, type=spec[0], properties=dict(spec[1])
            )
            for name, spec in BUILTIN_SEQUENCE_SPECS.items()
        }

    @classmethod
    def lookup(cls, name: str) -> Instance | None:
        """Looks up a sequence by instance name in the default registry."""
        spec = BUILTIN_SEQUENCE_SPECS.get(name)
        if spec is None:
            return None
        return Instance(name=name, type=spec[0], properties=dict(spec[1]))


def value_for(sequence: Instance, position: int, lookup=None) -> str:
    """MN 112 Sequence#value_for_position: the rendered value of a
    sequence model at a 1-based position. `lookup` resolves
    NumericSequence#base_sequence references; when omitted, base
    sequences resolve against the default registry only."""
    sequence_type = getattr(sequence, "type", type(sequence).__name__)
    if sequence_type == "NumericSequence":
        return _numeric_value(sequence, position, lookup)
    if sequence_type == "CharacterSequence":
        return _character_value(sequence, position)
    raise KaleidlError(f"unsupported sequence: {sequence_type!r}")


def _numeric_value(sequence: Instance, position: int, lookup) -> str:
    initial = sequence.properties.get("initial_value") or 1
    increment = sequence.properties.get("increment") or 1
    raw = initial + (position - 1) * increment
    base_name = sequence.ref("base_sequence")
    if base_name:
        base = (
            lookup(base_name) if lookup is not None
            else Registry.lookup(base_name)
        )
        if base is None:
            raise ResolutionError(
                "sequence references undefined base sequence "
                f"{base_name!r}"
            )
        return value_for(base, raw, lookup=lookup)
    fmt = sequence.properties.get("format") or "decimal"
    cycle_length = sequence.properties.get("cycle_length")
    if isinstance(cycle_length, int) and cycle_length > 0:
        return "".join(
            Formatters.format(fmt, digit)
            for digit in Formatters.digits(raw, cycle_length)
        )
    return Formatters.format(fmt, raw)


def _character_value(sequence: Instance, position: int) -> str:
    chars = list(sequence.properties.get("characters") or [])
    if not chars:
        raise SequenceExhaustedError("sequence has no characters")
    pos = position - 1
    if 0 <= pos < len(chars):
        return chars[pos]
    return _expand(chars, pos, sequence)


def _expand(chars: list[str], pos: int, sequence: Instance) -> str:
    size = len(chars)
    cycle = pos // size
    rule = sequence.properties.get("expansion_rule")
    if rule == "repeat_label":
        return chars[pos % size]
    if rule == "prepend_prefix":
        prefixes = _prefixes_for(sequence, chars)
        return prefixes[(cycle - 1) % len(prefixes)] + chars[pos % size]
    if rule == "double_character":
        return chars[pos % size] * (cycle + 1)
    if rule == "append_suffix":
        suffixes = _prefixes_for(sequence, chars)
        return chars[pos % size] + suffixes[(cycle - 1) % len(suffixes)]
    if rule in ("none", None):
        raise SequenceExhaustedError(
            f"sequence exhausted at position {pos + 1} "
            "(expansion_rule none)"
        )
    raise ResolutionError(f"unknown expansion_rule: {rule!r}")


def _prefixes_for(sequence: Instance, chars: list[str]) -> list[str]:
    prefixes = sequence.properties.get("expansion_prefix") or []
    if isinstance(prefixes, str):
        prefixes = [prefixes]
    prefixes = [p for p in prefixes if p]
    return prefixes if prefixes else chars


# The English label vocabulary backing {key} tokens in template
# patterns — the isodoc i18n key set, so a host document's i18n table
# slots in directly through Engine(labels:).
LABEL_VOCABULARY = {
    "clause": "Clause",
    "subclause": "Clause",
    "annex": "Annex",
    "appendix": "Appendix",
    "section": "Section",
    "figure": "Figure",
    "table": "Table",
    "formula": "Formula",
    "inequality": "Inequality",
    "note": "NOTE",
    "note_xref": "NOTE",
    "note_to_entry": "Note { $n } to entry",
    "note_to_entry_xref": "{ $parent }, Note { $n } to entry",
    "example": "EXAMPLE",
    "example_xref": "EXAMPLE",
    "termexample": "EXAMPLE",
    "list": "List",
    "introduction": "Introduction",
    "norm_annex": "normative",
    "inform_annex": "informative",
}

PLACEHOLDER = re.compile(r"%pn|%parent|%self|%h|%n|\{([A-Za-z][A-Za-z0-9_]*)\}")


# Label catalog values are Fluent message patterns (metanorma/
# fluent-min semantics): `{ $var }` placeables bind from the labeller
# bindings, `{ $var -> [key] pattern *[default] pattern }` selects by
# exact match, `{ message }` references resolve within the catalog
# (default vocabulary + host labels), depth is bounded, and a missing
# variable renders as its own literal `{$name}`.
# Label catalog values are Fluent message patterns resolved by the
# rhoella engine (metanorma/fluent-min, the fleet's l10n layer):
# `{ $var }` placeables bind from the labeller bindings, `{ message }`
# references resolve within the catalog (default vocabulary + host
# labels), and `{ $var -> [key] ... *[default] ... }` selects by exact
# match, then the CLDR cardinal plural category of an integer value
# under the catalog's reserved `_locale` entry (default "en"), then the
# default arm. A missing variable renders as its own literal `{$name}`;
# the four labeller variables stay always-bound.


def _merged_catalog(labels: dict | None) -> dict:
    """The host labels over the English default vocabulary. The
    reserved underscore namespace (`_locale` and friends) is metadata,
    never a message."""
    merged = dict(LABEL_VOCABULARY)
    for key, value in (labels or {}).items():
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", key):
            merged[key] = value
    return merged


def _catalog_source(labels: dict | None, entry: str) -> str:
    """The catalog as synthesized FTL (`id = pattern`), the pattern's
    newlines indented as continuation lines, plus the entry pattern
    under a reserved id. Deterministic order (sorted ids) so parse
    behavior cannot depend on dict layout."""
    merged = _merged_catalog(labels)
    source = ""
    for message_id in sorted(merged):
        source += f"{message_id} = {merged[message_id].replace(chr(10), chr(10) + '    ')}\n"
    source += f"kaleidl_entry = {entry.replace(chr(10), chr(10) + '    ')}\n"
    return source


def _check_catalog(entry_references: list, messages: dict) -> None:
    """The catalog contract's profile errors, checked before
    resolution: an unknown message reference, and a reference cycle.
    rhoella renders both softly (its Fluent-source fallbacks); MN 112
    raises them. The reference sets are rhoella's own
    (`Message.references()`) — the engine parses, the contract rules."""
    stack: list[str] = []

    def visit(refs: list) -> None:
        for reference in refs:
            if len(stack) >= 5:
                raise ResolutionError("catalog message nesting too deep")
            message = messages.get(reference)
            if message is None:
                raise ResolutionError(
                    "catalog message references unknown message "
                    f"{reference!r}"
                )
            if reference in stack:
                raise ResolutionError(
                    f"cyclic catalog message reference: {reference}"
                )
            stack.append(reference)
            visit(message.references())
            stack.pop()

    visit(entry_references)


def _ensure_cldr_data() -> None:
    """Point the rhoella engine at the sealed rhoella-cldr data package.

    Both backends resolve CLDR plural tables through RHOELLA_CLDR_DATA:
    the pure path's rhoella call reads it, and the native Rust core
    (the PyO3 delegation) reads the same variable. Hand the
    rhoella-cldr package's resolved path over when the environment has
    not pointed it anywhere — the loader caches its first resolution.
    """
    if os.environ.get("RHOELLA_CLDR_DATA"):
        return
    try:
        from rhoella_cldr import PATH
    except ImportError:
        return
    os.environ["RHOELLA_CLDR_DATA"] = str(PATH)


def resolve_message(value: str, bindings: dict) -> str:
    import rhoella

    _ensure_cldr_data()
    locale = (bindings.get("labels") or {}).get("_locale") or "en"
    source = _catalog_source(bindings.get("labels"), value)
    parsed = rhoella.parse(source)
    messages = {message.id: message for message in parsed}
    entry = messages.get("kaleidl_entry")
    if entry is None:
        # The entry pattern parsed as junk: a malformed catalog value is
        # a profile parse error (MN 112 "Error reporting"), never a
        # silent literal.
        raise ResolutionError("catalog parse failed: malformed Fluent pattern")
    _check_catalog(entry.references(), messages)
    bundle = rhoella.Bundle(locale=locale)
    bundle.add_resource(source)
    rendered = bundle.format("kaleidl_entry", {
        "n": bindings.get("n") if bindings.get("n") is not None else "",
        "pn": bindings.get("pn") if bindings.get("pn") is not None else "",
        "parent": bindings.get("parent") if bindings.get("parent") is not None else "",
        "self": bindings.get("self") if bindings.get("self") is not None else "",
    })
    if rendered is None:
        raise ResolutionError("catalog message renders nothing")
    return rendered


def render(pattern: str, bindings: dict) -> str:
    def sub(match: re.Match) -> str:
        token = match.group(0)
        if token in ("%n", "%pn", "%h", "%parent", "%self"):
            value = bindings.get(token[1:])
            if value is None:
                if token in ("%parent", "%self"):
                    return ""
                raise ResolutionError(
                    f"template {bindings.get('pattern')!r} uses {token} "
                    "but the labeller has no parent labeller bound for "
                    "this element"
                )
            return str(value)
        key = match.group(1)
        labels = bindings.get("labels") or {}
        if key in labels:
            value = str(labels[key])
        elif key in LABEL_VOCABULARY:
            value = LABEL_VOCABULARY[key]
        else:
            raise ResolutionError(
                f"template {bindings.get('pattern')!r} uses {{{key}}} but the "
                "key is in neither the labels dictionary nor the default "
                "vocabulary"
            )
        return resolve_message(value, bindings)

    return PLACEHOLDER.sub(sub, pattern)


# --- native delegation ---------------------------------------------------
#
# The `kaleidl_native` module speaks plain data: a profile is
# `{"instances": [{"name":, "type":, "properties":}, ...]}` and a
# content element is `{"id":, "type":, "context":, "children":
# [...]}`. The port converts its model objects to those shapes (and
# the returned label maps back) so both backends serve the same public
# surface. The module raises every core failure as
# `RuntimeError("kaleidl: <message>")` — the messages quote the shared
# engine text, mapped back onto this port's KaleidlError taxonomy.

# The module's rejection of data outside its JSON-representable shape;
# delegation falls back to the pure walk instead of surfacing it.
_NATIVE_SHAPE_MESSAGE = "value is not representable as JSON profile data"

# Known core error fragments → the port exception carrying the same
# meaning (the fragments quote the port's own messages; anything else
# lands on the KaleidlError base).
_NATIVE_ERROR_MAP = (
    ("sequence exhausted", SequenceExhaustedError),
    ("sequence references undefined base sequence", ResolutionError),
    ("undefined sequence", ResolutionError),
    ("unknown labeling format", ResolutionError),
    ("catalog message nesting too deep", ResolutionError),
    ("references undefined parent labeller", ResolutionError),
    ("references undefined instance", ResolutionError),
    ("has no label template", ResolutionError),
    ("but the labeller has no parent labeller bound", ResolutionError),
    ("but the key is in neither the labels dictionary", ResolutionError),
    ("duplicate instance name", ParseError),
    ("realizes unknown model", ParseError),
    ("a YAML realization is a mapping", ParseError),
    ("each instance mapping has exactly", ParseError),
    ("has a ref mapping", ParseError),
    ("aliases are not allowed", ParseError),
    ("custom tags are not allowed", ParseError),
    ("repeated mapping keys", ParseError),
    ("unsupported schema", ParseError),
    ("`instances` must be a sequence", ParseError),
    ("instance name must be a non-empty string", ParseError),
    ("properties must be a mapping", ParseError),
    ("mapping keys must be plain scalars", ParseError),
    ("YAML profile parse failed", ParseError),
    ("invalid YAML realization", ParseError),
)


def _native_error(exc: Exception) -> KaleidlError:
    """Map a native RuntimeError onto the port's KaleidlError
    taxonomy, stripping the module's `kaleidl: ` prefix so the message
    is the engine's own text."""
    message = str(exc)
    prefix = "kaleidl: "
    if message.startswith(prefix):
        message = message[len(prefix):]
    for fragment, error_class in _NATIVE_ERROR_MAP:
        if fragment in message:
            return error_class(message)
    return KaleidlError(message)


def _profile_to_native(profile: Profile) -> dict:
    """The Profile as the module's plain-data shape."""
    return {
        "instances": [
            {
                "name": instance.name,
                "type": instance.type,
                "properties": instance.properties,
            }
            for instance in profile.instances.values()
        ]
    }


def _element_to_native(element: Element) -> dict:
    """The content element subtree as the module's plain-data shape."""
    return {
        "id": element.id,
        "type": element.type,
        "context": element.context,
        "definition": element.definition,
        "number": element.number,
        "children": [
            _element_to_native(child) for child in element.children
        ],
    }


def _profile_from_native(data: dict) -> Profile:
    """The module's plain-data profile shape back onto the Profile
    model — the same instance data the pure loaders derive."""
    instances: dict[str, Instance] = {}
    for entry in data.get("instances") or []:
        name = entry.get("name") or ""
        instances[name] = Instance(
            name=name,
            type=entry["type"],
            properties=entry.get("properties") or {},
        )
    return Profile(instances=instances)


def _native_profile_load(load, source: str, error_class) -> Profile:
    """Run a native realization loader and map its failure onto the
    port's taxonomy (`error_class` is ParseError for the YAML
    realization, LmlError for LML; a typed error the map names —
    ResolutionError for an undefined reference, ParseError for a
    validation rejection — is raised as itself)."""
    try:
        return _profile_from_native(load(source))
    except RuntimeError as exc:
        typed = _native_error(exc)
        if type(typed) is not KaleidlError:
            raise typed from exc
        raise error_class(typed) from exc


class Resolver:
    """Indexes a loaded profile: labellers by (context, element type),
    instance names, and the labeller-tree ancestor chains used for %pn."""

    def __init__(self, profile: Profile):
        self.profile = profile
        style = profile.style
        if style is not None:
            missing: list[str] = []
            for reference in style.refs("labellers"):
                identifier = (
                    reference[3:]
                    if reference.startswith("id:")
                    else reference
                )
                if (
                    profile.labeller_by_id(identifier) is None
                    and profile.labeller(reference) is None
                ):
                    missing.append(reference)
            for reference in style.refs("contexts"):
                if profile.context(reference) is None:
                    missing.append(reference)
            for reference in style.refs("templates"):
                if profile.template(reference) is None:
                    missing.append(reference)
            for reference in style.refs("sequences"):
                if (
                    profile.sequence(reference) is None
                    and reference not in BUILTIN_SEQUENCE_SPECS
                ):
                    missing.append(reference)
            if missing:
                style_name = style.properties.get("name", style.name)
                raise ResolutionError(
                    f"label style {style_name!r} references undefined "
                    f"instances: {', '.join(missing)}"
                )
        self._name_of: dict[int, str] = {}
        self.labellers_by_context: dict[str, dict[str, Instance]] = {}
        for name, inst in profile.instances.items():
            if inst.type != "Labeller":
                continue
            context = inst.ref("context")
            if not context:
                raise ResolutionError(
                    f"labeller {name!r} declares no context"
                )
            if profile.context(context) is None:
                raise ResolutionError(
                    f"labeller {name!r} references undefined context "
                    f"{context!r}"
                )
            self._name_of[id(inst)] = name
            element_type = inst.properties.get("type")
            self.labellers_by_context.setdefault(context, {})[element_type] = inst

    def context_name(self, instance_name: str) -> str | None:
        context = self.profile.context(instance_name)
        if context is None:
            return None
        name = context.properties.get("name")
        return None if name is None else str(name)

    def contexts_with_parent(self, instance_name: str) -> list[str]:
        return [
            name for name in self.profile.context_names()
            if (context := self.profile.context(name)) is not None
            and context.ref("parent") == instance_name
        ]

    def contexts_named(self, element_type: str) -> list[str]:
        return [
            name for name in self.profile.context_names()
            if self.context_name(name) == element_type
        ]

    def lookup_sequence(self, name: str) -> Instance | None:
        return self.profile.sequence(name) or Registry.lookup(name)

    def sequence_value(self, sequence_name: str, position: int) -> str | None:
        if not sequence_name:
            return None
        sequence = self.lookup_sequence(sequence_name)
        if sequence is None:
            raise ResolutionError(
                f"undefined sequence: {sequence_name!r}"
            )
        return value_for(sequence, position, self.lookup_sequence)

    def descendant_labeller(
        self, ancestor_name: str, labeller_name: str
    ) -> bool:
        return (
            labeller_name != ancestor_name
            and ancestor_name in self.ancestor_chain(labeller_name)
        )

    def parent_labeller_name(self, labeller: Instance) -> str | None:
        return labeller.ref("parent") or None

    def labeller_for_context(
        self, context_name: str, element_type: str
    ) -> Instance | None:
        return self.labellers_by_context.get(context_name, {}).get(element_type)

    def instance_name_of(self, labeller: Instance) -> str:
        return self._name_of[id(labeller)]

    def ancestor_chain(self, labeller_name: str) -> list[str]:
        chain = [labeller_name]
        seen = {labeller_name}
        current = labeller_name
        while True:
            labeller = self.profile.instance(current)
            if labeller is None:
                break
            parent = labeller.ref("parent")
            if not parent or parent in seen:
                break
            chain.append(parent)
            seen.add(parent)
            current = parent
        return chain


PROFILE_SCHEMA = "mn112/1"
PROFILE_INSTANCE_TYPES = {
    "LabelStyle",
    "LabelContext",
    "Labeller",
    "LabelTemplate",
    "NumericSequence",
    "CharacterSequence",
    "ContentElement",
    "Label",
}


class _StrictProfileLoader(yaml.SafeLoader):
    """SafeLoader enforcing the MN 112 "Validation" rejection list for
    the YAML realization: no aliases and no repeated mapping keys."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            event = self.peek_event()
            raise ParseError(
                "aliases are not allowed in a realization "
                f"(line {event.start_mark.line + 1})"
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise ParseError(f"repeated mapping keys: {key}")
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _collect_profile_refs(value, instance_name: str, refs: list[str]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_profile_refs(item, instance_name, refs)
        return
    if not isinstance(value, dict):
        return
    if "ref" in value:
        if set(value.keys()) != {"ref"}:
            raise ParseError(
                f"instance {instance_name!r} has a ref mapping with keys "
                "other than `ref`"
            )
        ref = value["ref"]
        if not isinstance(ref, str) or not ref:
            raise ParseError(
                f"instance {instance_name!r} has a ref mapping whose value "
                "is not a string"
            )
        refs.append(ref)
        return
    for item in value.values():
        _collect_profile_refs(item, instance_name, refs)


def _validate_profile_entries(entries: list[Instance]) -> None:
    """MN 112 "Validation" over a realization's instance list: unique
    names, known model types, well-formed `{ref:}` mappings, and
    references resolving to a declared instance or a built-in
    sequence."""
    seen: set[str] = set()
    repeated: list[str] = []
    for entry in entries:
        if entry.name in seen and entry.name not in repeated:
            repeated.append(entry.name)
        seen.add(entry.name)
    if repeated:
        raise ParseError(
            "duplicate instance name in profile: " + ", ".join(repeated)
        )
    for entry in entries:
        if entry.type not in PROFILE_INSTANCE_TYPES:
            raise ParseError(
                f"instance {entry.name!r} realizes unknown model {entry.type!r}"
            )
    declared = {entry.name for entry in entries}
    for entry in entries:
        refs: list[str] = []
        _collect_profile_refs(entry.properties, entry.name, refs)
        for ref in refs:
            if ref in declared or ref in BUILTIN_SEQUENCE_SPECS:
                continue
            raise ResolutionError(
                f"instance {entry.name!r} references undefined instance {ref!r}"
            )


class ProfileLoader:
    @classmethod
    def load_yaml(cls, text: str) -> Profile:
        try:
            data = yaml.load(text, Loader=_StrictProfileLoader)
        except yaml.YAMLError as exc:
            raise ParseError(f"invalid YAML realization: {exc}") from exc
        if not isinstance(data, dict) or sorted(data.keys()) != [
            "instances",
            "schema",
        ]:
            raise ParseError(
                "a YAML realization is a mapping with exactly the keys "
                "`schema` and `instances`"
            )
        if data.get("schema") != PROFILE_SCHEMA:
            raise ParseError(
                f"unsupported schema {data.get('schema')!r}; "
                f"expected {PROFILE_SCHEMA!r}"
            )
        raw_instances = data.get("instances")
        if not isinstance(raw_instances, list):
            raise ParseError("`instances` must be a sequence")
        entries: list[Instance] = []
        for entry in raw_instances:
            if not isinstance(entry, dict) or sorted(entry.keys()) != [
                "name",
                "properties",
                "type",
            ]:
                raise ParseError(
                    "each instance mapping has exactly the keys `name`, "
                    "`type` and `properties`"
                )
            name = entry["name"]
            instance_type = entry["type"]
            properties = entry["properties"]
            if not isinstance(name, str) or not name:
                raise ParseError("instance name must be a non-empty string")
            if not isinstance(instance_type, str) or not instance_type:
                raise ParseError(f"instance needs name and type: {name!r}")
            if not isinstance(properties, dict):
                raise ParseError(
                    f"instance {name!r} properties must be a mapping"
                )
            entries.append(
                Instance(name=name, type=instance_type, properties=properties)
            )
        _validate_profile_entries(entries)
        return Profile(instances={entry.name: entry for entry in entries})

    @classmethod
    def load_file(cls, path: str | Path) -> Profile:
        """Dispatches on the file extension: `.yaml`/`.yml` load through
        the YAML realization, anything else (`.lml`) through the LML
        realization — equivalent realizations derive the same instance
        data (MN 112 "Label style realizations"). When the native
        module is installed the realization loaders delegate to it
        (the optional accelerator); otherwise — and for any other
        suffix — the pure loaders serve."""
        suffix = Path(path).suffix.lower()
        text = Path(path).read_text(encoding="utf-8")
        if suffix in (".yaml", ".yml"):
            if NATIVE:
                return _native_profile_load(
                    _native.load_yaml, text, ParseError
                )
            return cls.load_yaml(text)
        if NATIVE and suffix == ".lml":
            return _native_profile_load(_native.load_lml, text, LmlError)
        return cls.load_lml(text)

    @classmethod
    def load_lml(cls, text: str) -> Profile:
        """Parse LML source (the textual MN 112 realization) through
        the sealed parsanol `lml` artifact."""
        artifact = _lml_artifact()
        return profile_from_lml_tree(artifact.parse(text, "main"))

    @classmethod
    def load_lml_file(cls, path: str | Path) -> Profile:
        return cls.load_lml(Path(path).read_text(encoding="utf-8"))


def load_profile(path: str | Path) -> Profile:
    """Load a LADL profile from a file path, dispatching on the
    realization: `.lml` (the LML realization) or `.yaml`/`.yml` (the
    YAML realization)."""
    return ProfileLoader.load_file(path)


def load_lml(source: str) -> Profile:
    return ProfileLoader.load_lml(source)


def load_lml_file(path: str | Path) -> Profile:
    return ProfileLoader.load_lml_file(path)


class LmlError(KaleidlError):
    """An LML (LutaML) profile failed to load: artifact verification,
    parse rejection, or a tree without the instance shape."""


# LML (LutaML) profile loading — the textual MN 112 realization —
# through the sealed parsanol `lml` grammar artifact.
#
# Provenance: parsanol/grammars grammars/lml.parg, artifact
# sha256:2be6267c036caef844bb7abb7dd4f3d38613a9126647a1eb8c4b8cca4cfe2d4e,
# compiled with parsanol 1.5.26. The registry's corpus freezes the
# kaleidl golden fixtures. Re-vendor the artifact from parsanol/grammars
# when its seal changes — never hand-edit it here. The seal is a
# raw-byte digest, so the artifact travels as a vendored data file and
# PargArtifact re-verifies it on every load.
LML_ARTIFACT_CHECKSUM = (
    "sha256:2be6267c036caef844bb7abb7dd4f3d38613a9126647a1eb8c4b8cca4cfe2d4e"
)


@functools.lru_cache(maxsize=1)
def _lml_artifact():
    from parsanol import PargArtifact

    artifact_text = (
        importlib.resources.files("kaleidl") / "lml_artifact.json"
    ).read_text(encoding="utf-8")
    return PargArtifact(artifact_text)


def _unquote(raw: str) -> str:
    """Strip one level of quoting and the escape backslashes: the raw
    span text `"a \\"b\\""` yields `a "b"`."""
    inner = raw
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        inner = raw[1:-1]
    return re.sub(r"\\(.)", r"\1", inner)


def _span(node, key: str) -> str:
    try:
        return node[key]["value"]
    except (KeyError, TypeError):
        raise LmlError(f"LML parse tree: missing span {key!r}") from None


def _items(node):
    """The items of a repetition site (`block`, `array`, the instance
    spine). The parslet shape law flattens a single iteration to the
    bare node, an empty repetition to null (or the empty string) —
    normalize to a list."""
    if not node:
        return []
    if isinstance(node, list):
        return node
    return [node]


def _map_value(node):
    """Map a parsanol `lml` value node to the property value the engine
    consumes (the YAML property conventions)."""
    if "string" in node:
        return _unquote(_span(node, "string"))
    if "integer" in node:
        return int(_span(node, "integer"))
    if "symbol" in node:
        # A bare identifier is a reference: `{ref: Name}`.
        return {"ref": _span(node, "symbol")}
    if "ref" in node:
        return {"ref": _span(node["ref"], "symbol")}
    if "prose" in node:
        # Free text inside braces: trim the braces and their padding.
        raw = _span(node, "prose")
        return re.sub(r"[}\s]+$", "", re.sub(r"^[{ \n\r\t]+", "", raw))
    if "array" in node:
        return [_map_value(item) for item in _items(node["array"])]
    if "block" in node:
        # Inline block: a nested attribute object.
        out = {}
        for entry in _items(node["block"]):
            attr = entry.get("attr") if isinstance(entry, dict) else None
            if not attr:
                continue
            out[_span(attr, "key")] = _map_value(attr)
        return out
    raise LmlError("unreachable LML value kind")


def profile_from_lml_tree(tree) -> Profile:
    """Map a parsanol `lml` parse tree to the Profile the engine
    consumes."""
    entries: list[Instance] = []
    for node in _items(tree):
        inst = node.get("instance") if isinstance(node, dict) else None
        if not inst:
            raise LmlError("LML parse tree: expected an instance node")
        # The quoted-name header form (Type "Name") captures the name
        # with its quotes; normalize to the bare identifier.
        raw_name = (inst.get("name") or {}).get("value") or ""
        name = _unquote(raw_name) if raw_name.startswith('"') else raw_name
        instance_type = (inst.get("type") or {}).get("value")
        if not name or not instance_type:
            raise LmlError("LML parse tree: instance needs name and type")
        properties = {}
        for entry in _items(inst.get("block")):
            attr = entry.get("attr") if isinstance(entry, dict) else None
            if not attr:
                continue
            properties[_span(attr, "key")] = _map_value(attr)
        entries.append(
            Instance(name=name, type=instance_type, properties=properties)
        )
    _validate_profile_entries(entries)
    return Profile(instances={entry.name: entry for entry in entries})


@dataclass
class Entry:
    element: Element
    etype: str
    labeller: Instance
    labeller_name: str
    context_name: str
    carrier_object_id: int
    carrier_entry: "Entry | None"
    position: int | None
    raw_value: str | None
    parent_hier: str | None
    parent_entry: "Entry | None"
    hierarchical: str | None
    local: str | None = None
    global_: str | None = None


class Engine:
    """The LADL labeling evaluator (MN 112 "Algorithm to resolve the
    label for a content element") over a profile and a content tree.

    When the native module is installed the run delegates to it and
    the labels/Result surface is rebuilt from the returned map (see
    _native_label); the walk bookkeeping (`plan`, `totals`) then stays
    empty — it is the pure walk's intermediate state. Construction
    always validates through the pure Resolver, so profile errors
    raise the same canonical messages on both backends."""

    def __init__(self, profile: Profile | Resolver, labels: dict | None = None):
        self.resolved = (
            profile if isinstance(profile, Resolver) else Resolver(profile)
        )
        self.labels_input = labels or {}
        self.plan: list[Entry] = []
        self.totals: dict[tuple, int] = {}
        self.counts: dict[tuple, int] = {}
        self.labels: dict[str, Label] = {}
        self.result = Result()

    def label(self, root: Element) -> "Engine":
        # The native backend serves the run when the module is
        # installed and the inputs fit its shapes; the pure walk is
        # the reference and the fallback.
        if NATIVE and self._native_label(root):
            return self
        self.plan = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()
        self._walk(root, [])
        self._render()
        return self

    def _native_shaped(self, root: Element) -> bool:
        """True when the delegation is faithful. The module's label
        map is keyed by element id, so every element must carry a
        unique non-empty id for the rebuilt Result to keep the
        identity association the pure Result tracks (idless and
        duplicated-id trees fall back to the pure walk); the host
        labels must be plain strings."""
        if self.labels_input and not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in self.labels_input.items()
        ):
            return False
        seen: set[str] = set()
        stack = [root]
        while stack:
            element = stack.pop()
            if not element.id or element.id in seen:
                return False
            seen.add(element.id)
            stack.extend(element.children)
        return True

    def _native_label(self, root: Element) -> bool:
        """Run kaleidl_native.label over the converted profile and
        tree and rebuild this engine's `labels` dict and `Result` from
        the returned element-id → label map, in the tree's document
        walk order (the same order the pure plan renders in). Returns
        False — leaving the engine untouched — when the inputs are not
        in the module's shape, so the pure walk serves the run and
        raises its own canonical errors."""
        if not self._native_shaped(root):
            return False
        _ensure_cldr_data()
        try:
            native_map = _native.label(
                _profile_to_native(self.resolved.profile),
                _element_to_native(root),
                self.labels_input or None,
            )
        except RuntimeError as exc:
            if _NATIVE_SHAPE_MESSAGE in str(exc):
                return False
            raise _native_error(exc) from exc
        rendered = {
            element_id: Label(
                value=entry["value"],
                reference=entry["reference"],
                hierarchical=entry.get("hierarchical"),
                sequence_value=entry.get("sequence_value"),
                position=entry.get("position"),
                labeller_id=entry.get("labeller_id"),
                content_element=element_id,
            )
            for element_id, entry in native_map.items()
        }
        self.plan = []
        self.totals = {}
        self.counts = {}
        self.labels = {}
        self.result = Result()

        def attach(element: Element):
            label = rendered.get(element.id)
            if label is not None:
                self.result.add(label, element)
                self.labels[element.id] = label
            for child in element.children:
                attach(child)

        attach(root)
        return True

    def _walk(self, element: Element, ancestors: list[dict]):
        labeller, context_name, label_carrier = self._resolve_own_label(
            element, ancestors
        )
        association = self._nearest_association(element, ancestors)
        frame = {"element": element, "declared": element.context, "entry": None}
        if labeller is not None:
            frame["entry"] = self._plan_element(
                element, labeller, context_name, label_carrier,
                association, ancestors,
            )
        ancestors.append(frame)
        for child in element.children:
            self._walk(child, ancestors)
        ancestors.pop()

    def _resolve_own_label(self, element: Element, ancestors: list[dict]):
        if element.context:
            labeller = self.resolved.labeller_for_context(
                element.context, element.type
            )
            if labeller is not None:
                carrier = {
                    "element": element,
                    "context_name": element.context,
                    "entry": None,
                }
                return labeller, element.context, carrier
        for frame in reversed(ancestors):
            if not frame["declared"]:
                continue
            labeller = self.resolved.labeller_for_context(
                frame["declared"], element.type
            )
            if labeller is not None:
                return labeller, frame["declared"], frame
        return None, None, None

    def _nearest_association(
        self, element: Element, ancestors: list[dict]
    ) -> dict | None:
        if element.context:
            return {
                "element": element,
                "context_name": element.context,
                "entry": None,
            }
        for frame in reversed(ancestors):
            if frame["declared"]:
                return frame
        return None

    def _plan_element(self, element, labeller, context_name, label_carrier,
                      scope_association, ancestors) -> Entry:
        parent = self._find_parent_entry(labeller, ancestors)
        parent_hier = parent.hierarchical if parent is not None else None
        # MN 112 Labeller#hierarchical_separator: the separator written
        # after the parent entry's labeller value in the hierarchical
        # path (default "."). A lettered-part labeller declares " ".
        sep_value = (
            parent.labeller.properties.get("hierarchical_separator")
            if parent is not None else None
        )
        separator = "." if sep_value is None else str(sep_value)
        if element.number is not None:
            # An explicit number takes no sequence position: it is the
            # element's sequence value verbatim, and an all-digit
            # number moves the counter so the next sibling follows on
            # from it (an author numbering by hand expects that); any
            # other number leaves the counter where it was.
            self._take_explicit(
                label_carrier, labeller, parent_hier, element.number
            )
            position = None
            raw = element.number
        else:
            position = self._increment_counter(
                label_carrier, labeller, parent_hier
            )
            raw = self._sequence_raw(labeller, position)
        entry = Entry(
            element=element,
            etype=element.type,
            labeller=labeller,
            labeller_name=self.resolved.instance_name_of(labeller),
            context_name=context_name,
            carrier_object_id=id(label_carrier["element"]),
            carrier_entry=(
                scope_association["entry"]
                if scope_association is not None else None
            ),
            position=position,
            raw_value=raw,
            parent_hier=parent_hier,
            parent_entry=parent,
            hierarchical=self._join_hierarchical(parent_hier, raw, separator),
        )
        if scope_association is not None and scope_association["element"] is element:
            scope_association["entry"] = entry
            entry.carrier_entry = entry
        self.plan.append(entry)
        return entry

    def _find_parent_entry(self, labeller: Instance, ancestors: list[dict]):
        parent_name = labeller.ref("parent")
        if not parent_name:
            return None
        parent_labeller = self.resolved.profile.instance(parent_name)
        if parent_labeller is None:
            raise ResolutionError(
                f"labeller {self.resolved.instance_name_of(labeller)!r} "
                f"references undefined parent labeller {parent_name!r}"
            )
        chain = self.resolved.ancestor_chain(
            self.resolved.instance_name_of(labeller)
        )
        for frame in reversed(ancestors):
            entry = frame["entry"]
            if entry is not None and entry.labeller_name in chain:
                return entry
        parent_type = parent_labeller.properties.get("type")
        for frame in reversed(ancestors):
            entry = frame["entry"]
            if entry is not None and entry.etype == parent_type:
                return entry
        return None

    def _increment_counter(self, carrier: dict, labeller: Instance,
                           parent_hier: str | None) -> int:
        key = (
            id(carrier["element"]),
            self.resolved.instance_name_of(labeller),
            parent_hier or "",
        )
        # Elements labeled per counter key, explicit numbers included:
        # what the template conditions count.
        self.counts[key] = self.counts.get(key, 0) + 1
        self.totals[key] = self.totals.get(key, 0) + 1
        return self.totals[key]

    def _take_explicit(self, carrier: dict, labeller: Instance,
                       parent_hier: str | None, number: str) -> None:
        key = (
            id(carrier["element"]),
            self.resolved.instance_name_of(labeller),
            parent_hier or "",
        )
        self.counts[key] = self.counts.get(key, 0) + 1
        if number and number.isascii() and number.isdigit():
            self.totals[key] = int(number)

    def _sequence_raw(self, labeller: Instance, position: int) -> str | None:
        sequence = labeller.ref("sequence")
        if not sequence:
            return None
        return value_for(
            self._lookup_sequence(sequence), position,
            lookup=self._sequence_instance,
        )

    def _sequence_instance(self, name: str) -> Instance | None:
        """Sequence reference resolution (the gem's
        Resolver#lookup_sequence): a declared sequence instance, else
        the default registry; None when neither resolves."""
        instance = self.resolved.profile.instance(name)
        if instance is not None and instance.type in (
            "NumericSequence", "CharacterSequence",
        ):
            return instance
        return Registry.lookup(name)

    def _lookup_sequence(self, name: str) -> Instance:
        instance = self._sequence_instance(name)
        if instance is None:
            raise ResolutionError(f"undefined sequence: {name!r}")
        return instance

    @staticmethod
    def _join_hierarchical(parent_hier: str | None, raw: str | None,
                           separator: str = "."):
        if parent_hier and raw is None:
            return parent_hier
        if parent_hier is None:
            return raw
        return f"{parent_hier}{separator}{raw}"

    def _render(self):
        for entry in self.plan:
            labeller = entry.labeller
            key = (
                entry.carrier_object_id,
                entry.labeller_name,
                entry.parent_hier or "",
            )
            total = self.counts.get(key, 1)
            local_template = self._select_template(
                self._templates(labeller, "template"), total
            )
            if local_template is None:
                raise ResolutionError(
                    f"labeller {entry.labeller_name!r} has no label template"
                )
            pattern = local_template.properties.get("pattern")
            bindings = {
                "n": entry.raw_value,
                "pn": entry.parent_hier,
                "h": entry.hierarchical,
                "parent": (
                    entry.carrier_entry.global_
                    if entry.carrier_entry is not None else None
                ),
                "labels": self.labels_input,
                "pattern": pattern,
            }
            entry.local = render(pattern, bindings)
            globals_ = self._templates(labeller, "global_template")
            if not globals_:
                entry.global_ = entry.local
            else:
                global_template = self._select_template(globals_, total)
                bindings = dict(
                    bindings,
                    pattern=global_template.properties.get("pattern"),
                    self=entry.local,
                )
                entry.global_ = render(
                    global_template.properties.get("pattern"), bindings
                )
            label = Label(
                value=entry.local,
                reference=entry.global_,
                hierarchical=entry.hierarchical,
                sequence_value=entry.raw_value,
                position=entry.position,
                labeller_id=labeller.properties.get("id"),
                content_element=entry.element.id,
            )
            self.result.add(label, entry.element)
            if entry.element.id:
                self.labels[entry.element.id] = label

    def _templates(self, labeller: Instance, key: str) -> list[Instance]:
        names = labeller.refs(key)
        found = [self.resolved.profile.instance(n) for n in names]
        return [t for t in found if t is not None]

    @staticmethod
    def _select_template(templates: list[Instance], total: int):
        for template in templates:
            condition = template.properties.get("condition")
            if condition is not None and Engine._condition_holds(condition, total):
                return template
        for template in templates:
            if template.properties.get("condition") is None:
                return template
        return templates[0] if templates else None

    @staticmethod
    def _condition_holds(condition: dict, total: int) -> bool:
        """The MN 112 label context condition: compares the count of
        similar elements in the same label context against the
        condition threshold. An unknown condition type raises — a
        typo'd condition must never silently mislabel."""
        kind = condition.get("type", "")
        threshold = condition.get("threshold")
        if kind == "element_count_gt":
            return total > threshold
        if kind == "element_count_eq":
            return total == threshold
        if kind == "element_count_lt":
            return total < threshold
        raise KaleidlError(
            f"unknown label context condition type: {kind!r}"
        )


# --- the native backend ---------------------------------------------------
#
# The extension lives inside this very distribution: the crate at the
# repository root builds `kaleidl._native` (the Rust kaleidl engine
# over PyO3, compiled by maturin when the kaleidl wheel is built). It
# is an optional accelerator — never a dependency; when the extension
# is absent (an unbuilt source checkout) the pure-Python engine above
# serves everything with zero behavior change, and KALEIDL_PURE=1 opts
# the environment out of the delegation entirely. Only ImportError is
# swallowed — a broken extension must surface, never hide.
if os.environ.get("KALEIDL_PURE"):
    _native = None
    NATIVE = False
else:
    try:
        from . import _native

        NATIVE = True
    except ImportError:
        _native = None
        NATIVE = False
