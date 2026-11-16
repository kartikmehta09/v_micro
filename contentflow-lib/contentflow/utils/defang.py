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
characters, and an already bracketed ``[.]`` or ``[@]`` is left alone (a lone
``[`` or ``]`` next to a dot does not protect it), so a second pass (for
example the filter plus ``defang_values``) finds nothing to change. Every
http/https scheme inside a URL is rewritten, including those of nested URLs
(for example in a redirect parameter) and those glued to other text
(``Done.http://host/x``, ``redirhttp://host``): a domain or email that would
end right before a ``://`` is not matched, so the URL rule handles the scheme.
A host name that begins with an IPv4 address (``192.0.2.10-host.example``,
``192.0.2.10.nip.io``) is a domain: every dot is defanged. An IPv4 address that
follows a dot (``see...192.0.2.10``) is defanged; five-part numbers
(``1.2.3.4.5``) and out-of-range octets are not addresses.

Domain labels are Unicode-aware, so internationalized and look-alike domains
(any script, or ``xn--`` punycode labels) are defanged as well, and Unicode
combining marks (categories Mn, Mc and Me, for example a decomposed accent or
the vowel signs of Indic and Thai scripts) count as part of a label; characters
outside the Basic Multilingual Plane all count as part of a label (a superset
of their combining marks, for speed). As a
documented consequence, file-name-like tokens such as ``report.pdf`` have the
shape of a domain and are defanged too (an accepted over-match: it is safe).

Left as is (out of scope): full-width and ideographic dots, an ``@`` in the
user part of a URL (``http://user@host/``: the scheme and every dot are
defanged, the ``@`` is not), quoted or IP-literal email addresses
(``"a b"@example.com``, ``user@[192.0.2.1]``), IPv6 addresses, and URL schemes
other than http/https.

Bounded work: the input can be hostile (untrusted content values, held under
the GIL by the regular expression). Each dotted chain of labels is scanned
once, so the time is linear in the input size. Long values are processed in
chunks of about 8 KB, cut after the first character that cannot be part of an
indicator (whitespace, a comma, a parenthesis, ...). A stretch made only of
indicator characters, without any such character, is processed as one piece, so
for that shape the event loop can be held for time linear in its length
(roughly 0.3 s per MB). A URL that contains a cut character and spans a chunk
boundary is processed in two parts: its scheme and host are defanged, but a
dotted segment of its tail that is not domain-shaped keeps its dots.

Escaping and defanging are independent: escaping prevents markup injection,
defanging prevents clickable links.
"""

import re
import unicodedata
from typing import Any, Match, Union

from markupsafe import Markup

__all__ = ["defang"]


def _combining_mark_class_body() -> str:
    """Body of a character class for combining marks (and supplementary chars).

    Basic Multilingual Plane: exactly the characters of the categories Mn, Mc
    and Me, built from the running interpreter's ``unicodedata`` as compact
    ranges (no dependency). Supplementary planes: every character. That is a
    superset of their combining marks, which is harmless where the class is
    used (label characters: more characters are treated as part of a label, so
    more is defanged, never less) and keeps the class fast: the regular
    expression engine checks the BMP part with a bitmap but scans every
    supplementary range one by one.
    """
    ranges = []
    start = previous = -2
    for code_point in range(0x10000):
        if unicodedata.category(chr(code_point)) in ("Mn", "Mc", "Me"):
            if code_point != previous + 1:
                if start >= 0:
                    ranges.append((start, previous))
                start = code_point
            previous = code_point
    if start >= 0:
        ranges.append((start, previous))
    body = "".join(
        "\\U%08x" % first if first == last else "\\U%08x-\\U%08x" % (first, last)
        for first, last in ranges
    )
    return body + "\\U00010000-\\U0010ffff"


_MARKS = _combining_mark_class_body()

# A label: any run of letters/digits of any script, combining marks,
# underscores and hyphens. Labels are deliberately not length- or edge-checked:
# that defangs more, never less, and it makes the domain rule linear (see
# "Bounded work" in the module docstring).
_LABEL_CHARS = r"\w\-" + _MARKS
_LABEL = "[" + _LABEL_CHARS + "]+"
# A top-level label: a punycode label, or letters (any script) with combining
# marks, at least two characters, starting with a letter.
_TLD = r"(?:xn--[" + _LABEL_CHARS + r"]+|[^\W\d_](?:[^\W\d_]|[" + _MARKS + r"])+)"
# At least one "label." followed by the top-level label. "2.1", "3.14" and
# "1.2.3" never match because the last label must be letters.
_DOMAIN_CORE = r"(?:" + _LABEL + r"\.)+" + _TLD
# What may follow a domain or email: not a longer word, and not "://" (or the
# defanged "[://]"): "here.https://host/" is a sentence period glued to a URL,
# not the domain "here.https"; the URL rule rewrites the scheme.
_AFTER = r"(?![\w" + _MARKS + r"])(?!\[?://)"

# A URL stops at whitespace, quotes, a backtick or angle brackets, and trailing
# sentence punctuation is not part of it. It may start anywhere: "redirhttp://"
# and "Done.http://" are URLs.
_URL_CHAR = r"""[^\s<>"'`]"""
_URL_END = r"""[^\s<>"'`.,;:!?)\]}]"""
_URL = r"(?P<url>https?://" + _URL_CHAR + r"*" + _URL_END + r")"

# The local part must start where a run of local-part characters starts, so a
# long run without "@" is scanned once instead of once per word boundary.
_LOCAL_CHARS = r"\w.%+\-" + _MARKS
_EMAIL = (
    r"(?P<email>(?<![" + _LOCAL_CHARS + r"])[" + _LOCAL_CHARS + r"]+@"
    + _DOMAIN_CORE + _AFTER + r")"
)

# 0 to 255, leading zeros allowed (010.000.000.001).
_OCTET = r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9]?[0-9])"
# Not inside a number and not the tail of a dotted number: five-part numbers
# (1.2.3.4.5) and out-of-range octets (999.1.1.1) are not addresses, but an
# address after another dot (see...192.0.2.10) is. A host name that begins
# with an address (192.0.2.10-host.example) is a domain; the domain rule comes
# first. A final sentence period is kept outside the match.
_IPV4 = (
    r"(?P<ip>(?<![0-9])(?<![0-9]\.)" + _OCTET + r"(?:\." + _OCTET + r"){3}"
    r"(?![0-9]|\.[0-9]))"
)

# A domain starts where a dotted chain of labels starts: not inside a label
# and not right after "label.". A match from an earlier start already covers
# every later start of the same chain, so each chain is scanned once.
_DOMAIN = (
    r"(?P<domain>(?<![" + _LABEL_CHARS + r"])(?<![" + _LABEL_CHARS + r"]\.)"
    + _DOMAIN_CORE + _AFTER + r")"
)

# Alternation order matters: a URL or email is consumed whole and never
# re-matched by a later alternative; a domain wins over an address.
_IOC_RE = re.compile("|".join((_URL, _EMAIL, _DOMAIN, _IPV4)), re.IGNORECASE)

# A complete "[.]" (or "[@]") is left alone, so defanging twice (for example
# the filter plus defang_values) gives the same text; a lone "[" or "]" next
# to a dot does not protect it.
_DOT_RE = re.compile(r"\[\.\]|\.")
_AT_RE = re.compile(r"\[@\]|@")
# An http/https scheme nested in a URL (for example in a redirect parameter),
# also when it is glued to the text before it.
_INNER_SCHEME_RE = re.compile(r"(https?)://", re.IGNORECASE)
# The first character that cannot be part of an indicator: a chunk is cut
# after it. Indicators (domains, emails, addresses) only hold characters of the
# indicator class below.
_CUT_RE = re.compile(r"[^\w.:/@\-\[\]%?=&#+~" + _MARKS + r"]")

# Bounded work: text is processed in chunks (see the module docstring) so that
# long values give other threads and the event loop a chance to run between
# chunks.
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
            cut = _CUT_RE.search(text, end)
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
