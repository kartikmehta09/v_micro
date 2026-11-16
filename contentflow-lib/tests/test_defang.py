"""Unit tests for the ``defang`` utility.

Only synthetic indicators are used: ``example.com`` / ``example.net`` /
``example.org`` domains and documentation IPv4 ranges (192.0.2.0/24,
198.51.100.0/24).
"""

import random
import re
import time

import pytest
from markupsafe import Markup

from contentflow.utils.defang import defang


def test_ac04_defang_http_url():
    assert (
        defang("http://malware.example.com/payload")
        == "hxxp[://]malware[.]example[.]com/payload"
    )


def test_ac05_defang_https_url_with_path_and_query():
    assert (
        defang("https://login.example.org/auth/reset.php?next=account.html&id=7")
        == "hxxps[://]login[.]example[.]org/auth/reset[.]php?next=account[.]html&id=7"
    )


def test_ac05_url_keeps_trailing_sentence_punctuation():
    assert (
        defang("See http://bad.example.net/x.")
        == "See hxxp[://]bad[.]example[.]net/x."
    )
    assert (
        defang("(https://bad.example.net/x), then")
        == "(hxxps[://]bad[.]example[.]net/x), then"
    )


def test_ac06_defang_bare_domain():
    assert (
        defang("Contacted portal.example.net today")
        == "Contacted portal[.]example[.]net today"
    )


def test_ac06_file_name_shaped_tokens_are_defanged():
    # Documented over-match (FR-005 d): file names have the shape of a domain.
    assert defang("Attachment report.pdf was opened") == "Attachment report[.]pdf was opened"


def test_ac06_domain_before_sentence_period():
    assert defang("Contacted portal.example.net.") == "Contacted portal[.]example[.]net."


def test_ac07_defang_ipv4():
    assert defang("Source 192.0.2.10.") == "Source 192[.]0[.]2[.]10."
    assert defang("198.51.100.7") == "198[.]51[.]100[.]7"


@pytest.mark.parametrize("text", ["1.2.3.4.5", "999.1.1.1", "3.14", "1.2.3", "v2.1"])
def test_ac07_non_ipv4_numbers_are_unchanged(text):
    assert defang(text) == text


def test_ac08_defang_email_address():
    assert (
        defang("Sender analyst.one@example.com")
        == "Sender analyst[.]one[@]example[.]com"
    )


def test_ac09_defang_leaves_ordinary_text_unchanged():
    text = "The user signed in. Then the session ended. Version 2.1 applies."
    assert defang(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "http://malware.example.com/payload",
        "https://login.example.org/auth/reset.php?next=account.html&id=7",
        "Contacted portal.example.net today",
        "Source 192.0.2.10.",
        "Sender analyst.one@example.com",
        "ex\u0430mple.com",
        "b\u00fccher.example",
        "xn--bcher-kva.example",
        "https://login.example.org/redirect?url=https://evil.example.net/x",
        "http://a.example.com/?next=http://b.example.net/?u=https://c.example.org/z.",
        "https://a.example.com/?u=hxxp[://]b[.]example[.]net",
        "192.0.2.10.nip.io",
        "1.2.3.4.example.com",
        "010.000.000.001",
        "a[.]b.example.com",
    ],
)
def test_ac10_defang_is_idempotent(text):
    once = defang(text)
    assert once != text
    assert defang(once) == once
    assert "[[" not in once and "]]" not in once


def test_ac10_defang_keeps_markup_type():
    result = defang(Markup("Contacted portal.example.net"))
    assert isinstance(result, Markup)
    assert result == "Contacted portal[.]example[.]net"
    assert isinstance(defang("portal.example.net"), str)
    assert not isinstance(defang("portal.example.net"), Markup)


def test_defang_converts_non_text_values_to_text():
    assert defang(3.14) == "3.14"
    assert defang(True) == "True"
    assert defang(42) == "42"
    assert defang(["a.example.com", 1]) == "['a[.]example[.]com', 1]"


def test_ac27_defang_internationalized_and_lookalike_domains():
    assert defang("ex\u0430mple.com") == "ex\u0430mple[.]com"  # Cyrillic a
    assert defang("b\u00fccher.example") == "b\u00fccher[.]example"
    assert defang("xn--bcher-kva.example") == "xn--bcher-kva[.]example"


def test_defang_mixed_indicators_in_one_text():
    text = "Go to https://a.example.com from 192.0.2.1 or mail x@example.net now."
    assert defang(text) == (
        "Go to hxxps[://]a[.]example[.]com from 192[.]0[.]2[.]1 "
        "or mail x[@]example[.]net now."
    )


def test_ac10_nested_urls_have_every_scheme_rewritten():
    assert defang("https://login.example.org/redirect?url=https://evil.example.net/x") == (
        "hxxps[://]login[.]example[.]org/redirect?url=hxxps[://]evil[.]example[.]net/x"
    )
    assert defang("http://a.example.com/?next=http://b.example.net/?u=https://c.example.org/z.") == (
        "hxxp[://]a[.]example[.]com/?next=hxxp[://]b[.]example[.]net/?u=hxxps[://]c[.]example[.]org/z."
    )
    assert defang("HTTP://a.example.com/?u=HTTPS://b.example.net") == (
        "hxxp[://]a[.]example[.]com/?u=hxxps[://]b[.]example[.]net"
    )


def test_ac10_already_bracketed_dots_are_left_alone():
    # A URL that already holds defanged text: no double brackets, same on a second pass.
    once = defang("https://a.example.com/?u=hxxp[://]b[.]example[.]net")
    assert once == "hxxps[://]a[.]example[.]com/?u=hxxp[://]b[.]example[.]net"
    assert defang(once) == once
    # The filter followed by defang_values (two passes) gives the same text.
    twice = defang(defang("Go https://a.example.com/x?u=https://b.example.net mail x.y@example.org"))
    assert twice == defang("Go https://a.example.com/x?u=https://b.example.net mail x.y@example.org")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("192.0.2.10.nip.io", "192[.]0[.]2[.]10[.]nip[.]io"),
        ("1.2.3.4.example.com", "1[.]2[.]3[.]4[.]example[.]com"),
        ("Host 198.51.100.7.example.net down", "Host 198[.]51[.]100[.]7[.]example[.]net down"),
        # A sentence period after an address is still kept.
        ("Source 192.0.2.10.", "Source 192[.]0[.]2[.]10."),
        ("Source 192.0.2.10. Then", "Source 192[.]0[.]2[.]10. Then"),
    ],
)
def test_ac07_host_names_that_begin_with_an_address(text, expected):
    assert defang(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("010.000.000.001", "010[.]000[.]000[.]001"),
        ("192.168.001.001", "192[.]168[.]001[.]001"),
        ("255.255.255.255", "255[.]255[.]255[.]255"),
        ("0.0.0.0", "0[.]0[.]0[.]0"),
    ],
)
def test_ac07_octets_accept_leading_zeros(text, expected):
    assert defang(text) == expected


@pytest.mark.parametrize("text", ["256.1.1.1", "1.2.3.256", "1.1.1.1000", "0001.1.1.1"])
def test_ac07_out_of_range_octets_are_not_addresses(text):
    assert defang(text) == text


def test_defang_leading_dot_and_underscore_labels_are_still_defanged():
    assert defang("see .example.com") == "see .example[.]com"
    assert defang("_a.evil.example.net") == "_a[.]evil[.]example[.]net"
    assert defang("x.example.com,y.example.net,z.example.org") == (
        "x[.]example[.]com,y[.]example[.]net,z[.]example[.]org"
    )


def test_defang_long_text_is_processed_in_chunks_without_splitting_matches():
    sentence = "Contact a.example.com or 192.0.2.1 at https://x.example.net/p?u=http://y.example.org. "
    text = sentence * 600  # about 50 KB, several chunks
    assert len(text) > 3 * 8192
    assert defang(text) == defang(sentence) * 600
    # No whitespace at all: one chunk, still correct.
    packed = "a.example.com," * 3000
    assert defang(packed) == "a[.]example[.]com," * 3000


# ---------------------------------------------------------------------------
# Completeness (fix run 2)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, expected",
    [
        ("192.0.2.10-evil.com", "192[.]0[.]2[.]10-evil[.]com"),
        ("1.2.3.4-static.isp.net", "1[.]2[.]3[.]4-static[.]isp[.]net"),
        ("1.2.3.4a.com", "1[.]2[.]3[.]4a[.]com"),
        ("192.0.2.10b\u00fccher.example", "192[.]0[.]2[.]10b\u00fccher[.]example"),
        ("Host 192.0.2.10-evil.com down", "Host 192[.]0[.]2[.]10-evil[.]com down"),
        # An address followed by a hyphen without a domain is still an address.
        ("From 192.0.2.10-", "From 192[.]0[.]2[.]10-"),
    ],
)
def test_ac07_host_names_that_start_with_an_address_are_one_domain(text, expected):
    assert defang(text) == expected
    assert defang(expected) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Click here.https://evil.com/a", "Click here.hxxps[://]evil[.]com/a"),
        ("Done.http://intranet:8080/x", "Done.hxxp[://]intranet:8080/x"),
        ("x@evil.https://evil.net/p", "x@evil.hxxps[://]evil[.]net/p"),
        ("evil.com.https://x.example.net", "evil[.]com.hxxps[://]x[.]example[.]net"),
        ("see evil.example.comhttp://a.example.net", "see evil[.]example.comhxxp[://]a[.]example[.]net"),
        ("192.0.2.10http://x.example.net/", "192[.]0[.]2[.]10hxxp[://]x[.]example[.]net/"),
        ("(portal.example.net)https://a.example.org", "(portal[.]example[.]net)hxxps[://]a[.]example[.]org"),
    ],
)
def test_urls_glued_to_text_keep_no_live_scheme(text, expected):
    assert defang(text) == expected
    assert defang(expected) == expected
    assert not re.search(r"(?i)https?://", defang(text))


def test_ac10_inner_scheme_is_rewritten_without_a_word_boundary():
    assert defang("https://a.example.com/redirhttp://evil.example.net") == (
        "hxxps[://]a[.]example[.]com/redirhxxp[://]evil[.]example[.]net"
    )


@pytest.mark.parametrize(
    "text, expected",
    [
        ("see...192.0.2.10", "see...192[.]0[.]2[.]10"),
        (".192.0.2.10", ".192[.]0[.]2[.]10"),
        ("10.0.0.1..10.0.0.9", "10[.]0[.]0[.]1..10[.]0[.]0[.]9"),
        ("a;192.0.2.10", "a;192[.]0[.]2[.]10"),
    ],
)
def test_ac07_an_address_after_a_dot_is_defanged(text, expected):
    assert defang(text) == expected
    assert defang(expected) == expected


@pytest.mark.parametrize("text", ["1.2.3.4.5", "999.1.1.1", "1.1.1.1.1.1", "256.1.1.1"])
def test_ac07_dotted_numbers_that_are_not_addresses_are_unchanged(text):
    assert defang(text) == text


@pytest.mark.parametrize(
    "text, expected",
    [
        # A decomposed accent (e + combining acute).
        ("cafe\u0301.com", "cafe\u0301[.]com"),
        # Devanagari (vowel signs and a virama are combining marks).
        ("\u0939\u093f\u0928\u094d\u0926\u0940.com", "\u0939\u093f\u0928\u094d\u0926\u0940[.]com"),
        ("example.\u092d\u093e\u0930\u0924", "example[.]\u092d\u093e\u0930\u0924"),
        # Thai (tone marks are combining marks).
        ("\u0e17\u0e35\u0e48\u0e19\u0e35\u0e48.com", "\u0e17\u0e35\u0e48\u0e19\u0e35\u0e48[.]com"),
        ("Visit cafe\u0301.example.com now", "Visit cafe\u0301[.]example[.]com now"),
        ("mail cafe\u0301@example.com", "mail cafe\u0301[@]example[.]com"),
    ],
)
def test_ac27_combining_marks_are_part_of_a_label(text, expected):
    assert defang(text) == expected
    assert defang(expected) == expected


def test_ac27_supplementary_plane_characters_do_not_hide_a_domain():
    emoji, brahmi_mark = "\U0001F600", "\U00011001"
    assert defang(f"{emoji}evil.example.com") == f"{emoji}evil[.]example[.]com"
    assert defang(f"see evil.example.com{emoji}") == f"see evil[.]example[.]com{emoji}"
    assert defang(f"k{brahmi_mark}a.example.com") == f"k{brahmi_mark}a[.]example[.]com"
    assert defang(f"k{brahmi_mark}a@example.com") == f"k{brahmi_mark}a[@]example[.]com"
    once = defang(f"{emoji}evil.example.com")
    assert defang(once) == once


@pytest.mark.parametrize(
    "text, expected",
    [
        # A lone bracket next to a dot does not protect the dot.
        ("http://a.example.com/x[.y.z]", "hxxp[://]a[.]example[.]com/x[[.]y[.]z]"),
        ("http://a.example.com/x.]y", "hxxp[://]a[.]example[.]com/x[.]]y"),
        # A complete "[.]" is left alone.
        ("http://a.example.com/x[.]y", "hxxp[://]a[.]example[.]com/x[.]y"),
    ],
)
def test_only_a_complete_bracketed_dot_is_left_alone(text, expected):
    assert defang(text) == expected
    assert defang(expected) == expected


def test_defang_chunks_without_whitespace_are_cut_at_non_indicator_characters():
    packed = "alpha.example.com," * 2000  # 36 KB, no whitespace
    assert defang(packed) == "alpha[.]example[.]com," * 2000
    unit = 'x@example.net;192.0.2.1|https://a.example.org/p?q=1"'  # '"' ends a URL
    assert defang(unit * 800) == defang(unit) * 800
    # No cut character at all: one piece, still correct.
    solid = "a.example.com/" * 4000
    assert defang(solid) == "a[.]example[.]com/" * 4000


# ---------------------------------------------------------------------------
# Fuzz-style checks (deterministic seed)
# ---------------------------------------------------------------------------

_FUZZ_URLS = [
    "http://malware.example.com/payload",
    "https://login.example.org/auth/reset.php?next=account.html&id=7",
    "HTTP://UPPER.EXAMPLE.COM/A",
    "https://login.example.org/redirect?url=https://evil.example.net/x",
    "http://intranet:8080/x",
    "https://192.0.2.10:8080/p.php",
]
_FUZZ_DOMAINS = [
    "evil.example.com",
    "portal.example.net",
    "a-b.example.co.uk",
    "xn--bcher-kva.example",
    "b\u00fccher.example",
    "cafe\u0301.example.com",
    "\u0939\u093f\u0928\u094d\u0926\u0940.example.com",
    "example.\u092d\u093e\u0930\u0924",
    "report.pdf",
]
_FUZZ_ADDRESSES = ["192.0.2.10", "198.51.100.7", "010.000.000.001", "255.255.255.255", "10.0.0.1"]
_FUZZ_EMAILS = ["analyst.one@example.com", "x@example.net", "caf\u00e9@example.org"]
_FUZZ_WORDS = ["Click", "here", "Done", "alert", "Sender", "user", "signed", "in"]
_FUZZ_INDICATORS = _FUZZ_URLS + _FUZZ_DOMAINS + _FUZZ_ADDRESSES + _FUZZ_EMAILS
_FUZZ_SAFE_SEPARATORS = [" ", ", ", "; ", " (", ") ", "\n", " - ", ": ", " / "]
_FUZZ_GLUE = ["", "", "", ".", "..", "...", "-", "_", "x", "1", "/", "@", ",", " ", "(", ")", "%", "+", "=", "?", ":"]
_FUZZ_JUNK = [
    ".", "-", "@", ":", "/", "[", "]", "x", "1", "\u0301", "com", "hxxp", "http://", "https://", "://",
    "[.]", "[@]", "[://]", "..", "a.b", "1.2", "..",
]
_SAMPLES = 3000
_LIVE_SCHEME = re.compile(r"(?i)https?://")


def _fuzz_text(rng, separators, fragments, count_range):
    parts = []
    for _ in range(rng.randint(*count_range)):
        parts.append(rng.choice(fragments))
        parts.append(rng.choice(separators))
    return "".join(parts)


def test_fuzz_separated_indicators_leave_nothing_live():
    rng = random.Random(20261116)
    fragments = _FUZZ_INDICATORS + _FUZZ_WORDS
    for _ in range(_SAMPLES):
        text = _fuzz_text(rng, _FUZZ_SAFE_SEPARATORS, fragments, (1, 8))
        once = defang(text)
        assert defang(once) == once, text
        assert not _LIVE_SCHEME.search(once), (text, once)
        # Nothing but separators and prose remains once the defanged forms are removed.
        stripped = re.sub(r"\[\.\]|\[@\]|\[://\]", "\x00", once)
        assert "." not in stripped, (text, once)
        assert "@" not in stripped, (text, once)
        assert "://" not in stripped, (text, once)


def test_fuzz_indicators_glued_to_other_text_keep_no_live_scheme():
    rng = random.Random(20261117)
    fragments = _FUZZ_INDICATORS + _FUZZ_WORDS
    for _ in range(_SAMPLES):
        text = _fuzz_text(rng, _FUZZ_GLUE, fragments, (2, 7))
        once = defang(text)
        assert defang(once) == once, text
        assert not _LIVE_SCHEME.search(once), (text, once)


def test_fuzz_arbitrary_fragments_are_idempotent():
    rng = random.Random(20261118)
    fragments = _FUZZ_INDICATORS + _FUZZ_WORDS + _FUZZ_JUNK
    for _ in range(_SAMPLES):
        text = _fuzz_text(rng, ["", "", " ", "."], fragments, (2, 9))
        once = defang(text)
        assert defang(once) == once, text


# Hostile shapes: each is about 200 KB. The work must stay linear in the input
# size (the reviewer's shape took 14 s for 58 KB before the domain rule was
# anchored at the start of each dotted chain).
_HOSTILE_SHAPES = {
    "label63_digit_end": ("a-" * 31 + "1.", 200_000),
    "single_label_dots": ("a.", 200_000),
    "digit_dots": ("1.", 200_000),
    "hyphens": ("a-", 200_000),
    "ats": ("a@", 200_000),
    "label63_letter_end": ("a" * 62 + "b.", 200_000),
    "mixed": ("ab.1.", 200_000),
    "double_dots": ("a..", 200_000),
    "scheme_dot": ("http://.", 200_000),
    "address_dots": ("192.0.2.10.", 200_000),
    "underscore_labels": ("_a.", 200_000),
    "email_local_run": ("a.b%c+d-", 200_000),
    "punycode_labels": ("xn--a.", 200_000),
    "address_hyphens": ("1.1.1.1-", 200_000),
    "combining_marks": ("e\u0301.", 200_000),
    "devanagari_labels": ("\u0939\u093f\u0928\u094d.", 200_000),
    "glued_schemes": ("a.https://", 200_000),
    "bracketed_dots": ("[.]a.", 200_000),
    "commas": ("x,", 200_000),
    "tld_marks": ("a.\u0e17\u0e35\u0e48", 200_000),
}


@pytest.mark.parametrize("name", sorted(_HOSTILE_SHAPES))
def test_defang_handles_hostile_input_in_bounded_time(name):
    unit, size = _HOSTILE_SHAPES[name]
    hostile = unit * (size // len(unit))

    started = time.perf_counter()
    defang(hostile)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0, f"{name}: {elapsed:.2f}s for {len(hostile)} characters"
