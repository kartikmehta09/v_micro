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
    ],
)
def test_ac10_defang_is_idempotent(text):
    once = defang(text)
    assert once != text
    assert defang(once) == once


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


@pytest.mark.parametrize(
    "hostile",
    [
        "a." * 40000,
        "a-" * 40000,
        "a@" * 40000,
        "http://." * 20000,
        "a.b" * 30000,
        "1." * 40000,
    ],
)
def test_defang_handles_hostile_input_in_bounded_time(hostile):
    started = time.perf_counter()
    defang(hostile)
    assert time.perf_counter() - started < 5.0
