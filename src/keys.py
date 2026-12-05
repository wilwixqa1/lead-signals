"""One way to name a lead, shared by the seen list and the leads sheet."""
from __future__ import annotations

import re

NAME_SUFFIXES = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company|labs|technologies|holdings)\b\.?")


def url_key(url: str) -> str:
    return re.sub(r"[?#].*$", "", url.strip().lower()).rstrip("/")


def company_key(name: str) -> str:
    """'Acme Inc.' and 'ACME' are the same company."""
    return re.sub(r"[^a-z0-9]", "", NAME_SUFFIXES.sub(" ", name.lower()))


def row_key(company: str, link: str) -> str:
    """Identity of a row in the leads sheet: the company when known, otherwise the article link."""
    name = company_key(company)
    return "c:" + name if name else "u:" + url_key(link)
