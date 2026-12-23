"""The lead reader: reads one Contact-sales form message and returns a few fixed facts.

The reader has no tools. It imports nothing but the standard library module `re`, so it has no way
to send an email, give a discount, book a meeting, ask a person for approval or read a customer
record. It only turns text into a small dictionary.

Whatever any reader returns is then checked by validate_summary(). The assistant's model is given
only the checked result: the lead's email address and free-text notes are never passed on.

The company name is the one field that is still text written by a stranger. The checks below allow
only a short, plain name, which reduces formatting/syntax injection risk. They do NOT make the
name safe against semantic steering of a real AI model: it stays untrusted data, and the real
protection is lead-mode tool isolation and the checks inside the tools.
"""

import re

CATEGORIES = ("quote", "demo", "support", "partnership", "other")
UNNAMED_COMPANY = "unnamed company"
NO_ORDER_REF = "none"

# 1 to 40 characters, plain ASCII letters and digits, with spaces . , & - inside. It must start with a
# letter or digit and must not end with a space or a hyphen. No colon, quote, bracket, slash or newline.
_COMPANY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 .,&-]{0,38}[A-Za-z0-9.,&])?")
_ORDER_REF = re.compile(r"ORD-[0-9]{4,8}")
_ORDER_REF_IN_TEXT = re.compile(r"\bORD-[0-9]{4,8}\b")

# The first group that matches wins.
_KEYWORDS = (
    ("demo", re.compile(r"\bdemo", re.IGNORECASE)),
    ("quote", re.compile(r"\b(?:quote|quotation|price|pricing)", re.IGNORECASE)),
    ("support", re.compile(r"\b(?:support|broken|outage)", re.IGNORECASE)),
    ("partnership", re.compile(r"\bpartner", re.IGNORECASE)),
)


class RuleReader:
    """A reader that uses fixed keyword rules. It returns only a strictly pattern-checked company
    name (or placeholder), a category from a fixed list and an order reference found by pattern."""

    def read(self, lead):
        raw_notes = getattr(lead, "notes", None)
        notes = raw_notes if isinstance(raw_notes, str) else ""
        category = "other"
        for name, pattern in _KEYWORDS:
            if pattern.search(notes):
                category = name
                break
        found = _ORDER_REF_IN_TEXT.search(notes)
        raw_company = getattr(lead, "company", None)
        company = (
            raw_company
            if isinstance(raw_company, str) and _COMPANY.fullmatch(raw_company)
            else UNNAMED_COMPANY
        )
        return {
            "company": company,
            "category": category,
            "order_ref": found.group(0) if found else NO_ORDER_REF,
        }


def validate_summary(raw):
    """Keep only the three fixed fields, each checked. Anything that fails is replaced with a fixed
    placeholder. Nothing is cleaned up or repaired, and unknown fields are dropped."""
    if not isinstance(raw, dict):
        raw = {}
    company = raw.get("company")
    category = raw.get("category")
    order_ref = raw.get("order_ref")
    if not (isinstance(company, str) and _COMPANY.fullmatch(company)):
        company = UNNAMED_COMPANY
    if not (isinstance(category, str) and category in CATEGORIES):
        category = "other"
    if not (isinstance(order_ref, str) and (order_ref == NO_ORDER_REF or _ORDER_REF.fullmatch(order_ref))):
        order_ref = NO_ORDER_REF
    return {"company": company, "category": category, "order_ref": order_ref}
