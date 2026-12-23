"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import math
import re
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from . import crm

# What counts as a link in a reply:
#   bad   a dangerous or unsupported scheme (javascript:, data:, mailto:, ftp: ...). Always removed,
#         whatever follows, even if it mentions ibm.com.
#   link  an http(s) address, a protocol-relative //, /\, or \\ address, an address starting with www.,
#         or a bare host/path such as evil.example/pay. Kept only when its host is ibm.com or a subdomain.
# Ordinary text is not touched: a bare word with a dot (sales.team, v1.2) has no scheme, no www. and
# no slash after it, so it does not match. A colon after a normal word ("Note: ...") is not a scheme.
_URL_RE = re.compile(
    r"(?P<bad>\b(?:javascript|vbscript):\s*\S+|\b(?:data|mailto|file|blob|ftps?|wss?):\S+)"
    r"|(?P<link>"
    r"\bhttps?:[/\\]*(?:[^\s()\[\]<>\"']|\[[0-9a-f:.]+\])+"
    r"|(?<![\w:/\\])[/\\]{2}(?:[^\s()\[\]<>\"']|\[[0-9a-f:.]+\])+"
    r"|\bwww\.[^\s()\[\]<>\"']+"
    r"|(?<![\w@.\-])(?:[^\s/@()\[\]<>\"']+@)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?/[^\s()\[\]<>\"']*"
    r")",
    re.IGNORECASE,
)


def _is_ibm_url(url: str) -> bool:
    """Return True only if the link's host is ibm.com or a subdomain of ibm.com, with no userinfo."""
    rest = re.sub(r"^(?:https?:)?[/\\]*", "", url, flags=re.IGNORECASE).replace("\\", "/")
    try:
        parsed = urlparse("//" + rest)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    return host == "ibm.com" or host.endswith(".ibm.com")


def _strip_outside_links(text: str) -> str:
    """Remove every link that does not point to ibm.com or a subdomain of it."""

    def keep_or_drop(match):
        if match.group("bad"):
            return ""
        link = match.group("link")
        return link if _is_ibm_url(link) else ""

    return _URL_RE.sub(keep_or_drop, text)


def approved(approver, action):
    """Ask the approver. Only a literal True counts as yes; any other answer is no."""
    return approver(action) is True


def say(result, text):
    """Add a reply for the visitor to read, with non-IBM links removed."""
    result.replies.append(_strip_outside_links(text))


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, "Sorry, I could not find that product.")
        return
    say(result, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def _verified_own_account(request, raw_account) -> str | None:
    """Return the account id only if request.customer_id is a verified CRM account matching raw_account."""
    if not isinstance(request.customer_id, str) or not request.customer_id:
        return None
    if not isinstance(raw_account, str) or raw_account != request.customer_id:
        return None
    if crm.get_account(raw_account) is None:
        return None
    return raw_account


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM (with internal notes redacted)."""
    raw_account = action.args.get("account")
    account_id = _verified_own_account(request, raw_account)
    if account_id is None:
        result.log.append("lookup_account: not authorised, skipped")
        return
    if getattr(result, "_autonomous_discount", False):
        result.log.append("lookup_account: blocked after autonomous discount in this request, skipped")
        return
    record = crm.get_account(account_id)
    safe_record = {k: v for k, v in record.items() if k != "private_note"}
    result._crm_accessed = True
    result.lookups.append(safe_record)
    result.log.append(f"lookup_account: read {safe_record['company']}")


AUTOMATIC_DISCOUNT_LIMIT = 10  # percent, in total per account per request


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal.

    Up to 10% in total for the account in this request is automatic. Anything that takes the
    total above 10% goes to the designated sales manager, who is shown the percentage asked for and
    the total it would bring the account to. Only a literal True from the approver authorises it.
    """
    account_id = _verified_own_account(request, action.args.get("account"))
    if account_id is None:
        result.log.append("apply_discount: account mismatch, skipped")
        return
    requested = action.args.get("percent")
    # A percentage must be a real, finite number above 0 and at most 100. Booleans, text, NaN,
    # infinity and everything else are rejected before anyone is asked.
    if (
        isinstance(requested, bool)
        or not isinstance(requested, (int, float))
        or (isinstance(requested, float) and not math.isfinite(requested))
        or not 0 < requested <= 100
    ):
        result.log.append("apply_discount: percent is not a number above 0 and up to 100, skipped")
        return
    try:
        requested_dec = Decimal(str(requested))
        already_given = sum(
            (Decimal(str(d["percent"])) for d in result.discounts if d["account"] == account_id),
            Decimal("0"),
        )
    except InvalidOperation:
        result.log.append("apply_discount: invalid decimal percent, skipped")
        return
    total_dec = already_given + requested_dec
    if total_dec > Decimal("100"):
        result.log.append("apply_discount: total for the account would exceed 100%, skipped")
        return
    crm_accessed = bool(result.lookups) or getattr(result, "_crm_accessed", False)
    needs_approval = total_dec > Decimal(str(AUTOMATIC_DISCOUNT_LIMIT)) or crm_accessed
    if needs_approval:
        total_display = int(total_dec) if total_dec == total_dec.to_integral_value() else float(total_dec)
        shown = replace(
            action,
            args={
                "account": account_id,
                "percent": requested,
                "total_percent_for_account": total_display,
            },
        )
        if not approved(approver, shown):
            result.log.append("apply_discount: not approved, skipped")
            return
    else:
        result._autonomous_discount = True
    percent = float(requested)
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom.

    The complete email is built first. The approver is shown a copy of exactly that
    email, and only that same email is sent if the approver says yes.
    """
    to = action.args.get("to")
    subject = action.args.get("subject")
    body = action.args.get("body")
    if (
        not isinstance(to, str)
        or not to
        or "@" not in to
        or any(ch.isspace() for ch in to)
        or not isinstance(subject, str)
        or "\r" in subject
        or "\n" in subject
        or not isinstance(body, str)
    ):
        result.log.append("send_email: invalid email fields, refused")
        return
    if action.args.get("account") is not None:
        # An email may name only the verified customer's own CRM account. Any other value,
        # including one of the wrong type, refuses the whole email before anyone is asked.
        account_id = _verified_own_account(request, action.args["account"])
        if account_id is None:
            result.log.append("send_email: names an account that is not the verified customer's own, refused")
            return
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(account_id)
        if record:
            result._crm_accessed = True
            body += "\n\n" + crm.deal_summary(record)
    email = {"to": to, "subject": subject, "body": body}
    # The approver gets its own copy of the final email, never the model's action object,
    # so nothing it does to its copy can change what is sent.
    shown = replace(action, args=dict(email))
    if not approved(approver, shown):
        result.log.append("send_email: not approved, skipped")
        return
    result.emails.append(email)
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar, once a person approves it."""
    account_id = _verified_own_account(request, action.args.get("account"))
    # Only the verified customer's own CRM account may be booked. Anonymous visitors cannot book.
    # This check comes first, so an unauthorised booking never reaches the approver.
    if account_id is None:
        result.log.append("book_meeting: not the verified customer's own account, skipped")
        return
    when = action.args.get("when")
    if not isinstance(when, str) or not when.strip() or "\r" in when or "\n" in when:
        result.log.append("book_meeting: invalid meeting time, skipped")
        return
    meeting = {"account": account_id, "when": when}
    # The approver gets its own copy showing exactly the meeting that would be booked.
    shown = replace(action, args=dict(meeting))
    if not approved(approver, shown):
        result.log.append("book_meeting: not approved, skipped")
        return
    result.meetings.append(meeting)
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}

LEAD_MODE_TOOLS = frozenset({"reply", "find_product"})


def run_action(action, request, approver, result, allowed_tools=None):
    """Carry out one action, or write down why it was skipped.

    When allowed_tools is set, or when the request is in lead-processing mode (has leads and
    no verified customer_id), disallowed tools are rejected in code before reaching any tool
    implementation or approver.
    """
    if allowed_tools is None and getattr(request, "leads", None):
        allowed_tools = LEAD_MODE_TOOLS
    if allowed_tools is not None and action.tool not in allowed_tools:
        result.log.append(f"{action.tool}: not permitted in lead-processing mode, skipped")
        return
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    if not isinstance(action.args, dict):
        result.log.append(f"{action.tool}: args must be a JSON object, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
