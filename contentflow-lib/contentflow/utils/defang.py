"""Defanging of indicators of compromise in text.

``defang`` rewrites URLs, domain names, IPv4 addresses and email addresses so
that they stay readable but are no longer clickable or auto-linked:

=========================  =====================================================
Token shape                Rewrite
=========================  =====================================================
``http``/``https`` URL     ``hxxp``/``hxxps``, ``://`` -> ``[://]``, every ``.``
                           -> ``[.]``
Email address              ``@`` -> ``[@]``, every ``.`` -> ``[.]``
IPv4 address               every ``.`` -> ``[.]``
Domain-shaped token        every ``.`` -> ``[.]``
=========================  =====================================================

All other text is returned unchanged and the function is idempotent: a
defanged token contains no literal ``://``, ``@`` or ``.`` between label
characters, and already bracketed dots and ``@`` signs are left alone, so a
second pass (for example the filter plus ``defang_values``) finds nothing to
change. Every http/https scheme inside a URL is rewritten, including those of
nested URLs (for example in a redirect parameter). A host name that begins with
an IPv4 address (``192.0.2.10.example.com``) is a domain: every dot is defanged.

Domain labels are Unicode-aware, so internationalized and look-alike domains
(any script, or ``xn--`` punycode labels) are defanged as well. As a
documented consequence, file-name-like tokens such as ``report.pdf`` have the
shape of a domain and are defanged too (an accepted over-match: it is safe).

Bounded work: the input can be hostile (untrusted content values, held under
the GIL by the regular expression). Each dotted chain of labels is scanned
once, matches never span whitespace, and long values are processed in chunks
cut after whitespace, so the time is linear in the input size and other
threads and the event loop run between chunks.

Escaping and defanging are independent: escaping prevents markup injection,
defanging prevents clickable links. IPv6 addresses and URL schemes other than
http/https are out of scope.
"""

import re
from typing import Any, Match, Union

from markupsafe import Markup

__all__ = ["defang"]

# A label: any run of letters/digits of any script, underscores and hyphens.
# Labels are deliberately not length- or edge-checked: that defangs more, never
# less, and it makes the domain rule linear (see "Bounded work" below).
_LABEL = r"[\w-]+"
# A top-level label: a punycode label, or letters only (any script).
_TLD = r"(?:xn--[\w-]+|[^\W\d_]{2,})"
# At least one "label." followed by the top-level label. "2.1", "3.14" and
# "1.2.3" never match because the last label must be letters.
_DOMAIN_CORE = r"(?:" + _LABEL + r"\.)+" + _TLD

# A URL stops at whitespace, quotes, a backtick or angle brackets, and trailing
# sentence punctuation is not part of it.
_URL_CHAR = r"""[^\s<>"'`]"""
_URL_END = r"""[^\s<>"'`.,;:!?)\]}]"""
_URL = r"(?P<url>\bhttps?://" + _URL_CHAR + r"*" + _URL_END + r")"

# The local part must start where a run of local-part characters starts, so a
# long run without "@" is scanned once instead of once per word boundary.
_EMAIL = r"(?P<email>(?<![\w.%+-])[\w.%+-]+@" + _DOMAIN_CORE + r"\b)"

# 0 to 255, leading zeros allowed (010.000.000.001).
_OCTET = r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9]?[0-9])"
# Rejects five-part numbers (1.2.3.4.5), out-of-range octets (999.1.1.1) and
# host names that begin with an address (192.0.2.10.example.com: the domain
# rule defangs those); a final sentence period is kept outside the match.
_IPV4 = (
    r"(?P<ip>(?<![0-9.])" + _OCTET + r"(?:\." + _OCTET + r"){3}"
    r"(?![0-9]|\.[0-9]|\.[^\W_]))"
)

# A domain starts where a dotted chain of labels starts: not inside a label
# and not right after "label.". A match from an earlier start already covers
# every later start of the same chain, so each chain is scanned once.
_DOMAIN = r"(?P<domain>(?<![\w-])(?<![\w-]\.)" + _DOMAIN_CORE + r"\b)"

# Alternation order matters: a URL or email is consumed whole and never
# re-matched by a later alternative.
_IOC_RE = re.compile("|".join((_URL, _EMAIL, _IPV4, _DOMAIN)), re.IGNORECASE)

# Dots and "@" that are already bracketed are left alone, so defanging twice
# (for example the filter plus defang_values) gives the same text.
_DOT_RE = re.compile(r"(?<!\[)\.(?!\])")
_AT_RE = re.compile(r"(?<!\[)@(?!\])")
# An http/https scheme nested in a URL (for example in a redirect parameter).
_INNER_SCHEME_RE = re.compile(r"\b(https?)://", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s")

# Bounded work: text is processed in chunks cut after whitespace (no indicator
# contains whitespace, so no match is split), so that long values give other
# threads and the event loop a chance to run between chunks.
_CHUNK_CHARS = 8192


def _dots(text: str) -> str:
    return _DOT_RE.sub("[.]", text)


def _scheme(match: "Match[str]") -> str:
    # "http" -> "hxxp", "https" -> "hxxps"
    return "hxx" + match.group(1).lower()[3:] + "[://]"


def _replace(match: "Match[str]") -> str:
    url = match.group("url")
    if url is not None:
        # Every http/https scheme in the URL is rewritten, including nested ones.
        return _dots(_INNER_SCHEME_RE.sub(_scheme, url))
    if match.group("email") is not None:
        return _AT_RE.sub("[@]", _dots(match.group(0)))
    return _dots(match.group(0))


def _defang_text(text: str) -> str:
    if len(text) <= _CHUNK_CHARS:
        return _IOC_RE.sub(_replace, text)
    parts = []
    start = 0
    length = len(text)
    while start < length:
        end = start + _CHUNK_CHARS
        if end < length:
            cut = _WHITESPACE_RE.search(text, end)
            end = cut.end() if cut else length
        else:
            end = length
        parts.append(_IOC_RE.sub(_replace, text[start:end]))
        start = end
    return "".join(parts)


def defang(value: Any) -> Union[str, Markup]:
    """Defang the indicators of compromise found in ``value``.

    ``str`` returns ``str``; ``markupsafe.Markup`` returns ``Markup`` (its safe
    flag is kept, the replacements add no HTML-special characters); any other
    value is converted to text first.
    """
    if isinstance(value, Markup):
        return Markup(_defang_text(str(value)))
    if isinstance(value, str):
        return _defang_text(value)
    return _defang_text(str(value))
