"""Unit tests for the ``defang`` utility.

Only synthetic indicators are used: ``example.com`` / ``example.net`` /
``example.org`` domains and documentation IPv4 ranges (192.0.2.0/24,
198.51.100.0/24).
"""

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
}


@pytest.mark.parametrize("name", sorted(_HOSTILE_SHAPES))
def test_defang_handles_hostile_input_in_bounded_time(name):
    unit, size = _HOSTILE_SHAPES[name]
    hostile = unit * (size // len(unit))

    started = time.perf_counter()
    defang(hostile)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0, f"{name}: {elapsed:.2f}s for {len(hostile)} characters"
