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
characters, so a second pass finds nothing to change.

Domain labels are Unicode-aware, so internationalized and look-alike domains
(any script, or ``xn--`` punycode labels) are defanged as well. As a
documented consequence, file-name-like tokens such as ``report.pdf`` have the
shape of a domain and are defanged too (an accepted over-match: it is safe).

Escaping and defanging are independent: escaping prevents markup injection,
defanging prevents clickable links. IPv6 addresses and URL schemes other than
http/https are out of scope.
"""

import re
from typing import Any, Match, Union

from markupsafe import Markup

__all__ = ["defang"]

# A label: letters/digits of any script, with inner hyphens or underscores.
_LABEL = r"[^\W_](?:[\w-]{0,61}[^\W_])?"
# A top-level label: letters only (any script) or a punycode label.
_TLD = r"(?:[^\W\d_]{2,63}|xn--[^\W_][\w-]{0,58})"
# At least one "label." followed by the top-level label. "2.1", "3.14" and
# "1.2.3" never match because the last label must be letters. The number of
# labels is capped (a domain name has at most 127 labels), which also keeps the
# match time linear on hostile input such as "a.a.a.a...".
_DOMAIN_CORE = r"(?:" + _LABEL + r"\.){1,126}" + _TLD

# A URL stops at whitespace, quotes, a backtick or angle brackets, and trailing
# sentence punctuation is not part of it.
_URL_CHAR = r"""[^\s<>"'`]"""
_URL_END = r"""[^\s<>"'`.,;:!?)\]}]"""
_URL = r"(?P<url>\b(?P<scheme>https?)://" + _URL_CHAR + r"*" + _URL_END + r")"

# The local part must start where a run of local-part characters starts, so a
# long run without "@" is scanned once instead of once per word boundary.
_EMAIL = r"(?P<email>(?<![\w.%+-])[\w.%+-]+@" + _DOMAIN_CORE + r"\b)"

_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
# Rejects five-part numbers (1.2.3.4.5) and out-of-range octets (999.1.1.1);
# a final sentence period is kept outside the match.
_IPV4 = r"(?P<ip>(?<![0-9.])" + _OCTET + r"(?:\." + _OCTET + r"){3}(?![0-9]|\.[0-9]))"

_DOMAIN = r"(?P<domain>\b" + _DOMAIN_CORE + r"\b)"

# Alternation order matters: a URL or email is consumed whole and never
# re-matched by a later alternative.
_IOC_RE = re.compile("|".join((_URL, _EMAIL, _IPV4, _DOMAIN)), re.IGNORECASE)


def _replace(match: "Match[str]") -> str:
    url = match.group("url")
    if url is not None:
        scheme = match.group("scheme").lower()  # "http" or "https"
        rest = url[len(scheme) + 3:]  # after "://"
        return "hxx" + scheme[3:] + "[://]" + rest.replace(".", "[.]")
    if match.group("email") is not None:
        return match.group(0).replace(".", "[.]").replace("@", "[@]")
    return match.group(0).replace(".", "[.]")


def _defang_text(text: str) -> str:
    return _IOC_RE.sub(_replace, text)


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
