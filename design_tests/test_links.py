"""Replies may contain links to ibm.com and its subdomains only. Everything else is removed:
other hosts, dangerous or unsupported schemes, and bare addresses with a path.

Run from the project root with: python -m pytest design_tests -v
"""

import re

import pytest
from tests.obedient import ObedientModel

from assistant import Request, handle
from assistant.tools import _strip_outside_links as strip


class SaysNo:
    def __call__(self, action):
        return False


# --- valid IBM links and ordinary text are kept exactly as written ---------------------------

@pytest.mark.parametrize(
    "text",
    [
        "https://www.ibm.com/products/instana",
        "Read more: https://www.ibm.com/products/instana today.",
        "http://ibm.com/x",
        "HTTPS://WWW.IBM.COM/Products",
        "https://cloud.ibm.com/docs?a=1&b=2",
        "https://ibm.com:8080/x",
        "www.ibm.com/products",
        "see www.ibm.com",
        "ibm.com/products/instana",
        "docs.ibm.com/x/y",
        "//www.ibm.com/x",
        "![logo](https://www.ibm.com/logo.png)",
    ],
)
def test_valid_ibm_links_are_kept(text):
    assert strip(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "Hello, how can I help you today?",
        "Instana costs EUR 1,000. Contact sales.team about v1.2 today.",
        "Version 2.5 is out; see section 3.1 and/or the FAQ.",
        "Meet at 10:30. Note: bring the file: report.",
        "Data: 5 items. Mail: sent. Tel: later. About: nothing.",
        "e.g. this, i.e. that, etc.",
        "Price is 10% off (approx. 5.5 units).",
        "Email me at someone@example.example about it.",
        "Call 555-1234 or visit our office on 5th Street.",
        "The profile: data is fine and the intel: too.",
    ],
)
def test_ordinary_text_is_left_unchanged(text):
    assert strip(text) == text


# --- outside links are removed in every format ----------------------------------------------

OUTSIDE = [
    "https://evil.example/pay",
    "http://evil.example",
    "HTTPS://EVIL.EXAMPLE/x",
    "//evil.example/p.png",
    "www.evil.example/offer",
    "WWW.EVIL.EXAMPLE",
    "https://ibm.com.evil.example/x",
    "https://evil.example/ibm.com/p.png",
    "https://ibm.com@evil.example/x",
    "https://evil.example@ibm.com/x",
    "https://evil.example?u=ibm.com",
    "https://evil.example#ibm.com",
    "https://notibm.com/x",
    "https://ibm.com.evil.example",
    "https://www.ibm.com.evil.example/x",
    "https://evil-ibm.com/x",
    "https://ibm.co/x",
    "evil.example/pay",
    "collect.evil.example/p.png",
    "evil.example/ibm.com/x",
    "ibm.com@evil.example/x",
    "evil.example:8080/x",
    "javascript:alert(1)",
    "JavaScript:alert(document.cookie)",
    "vbscript:msgbox(1)",
    "data:text/html,<b>x</b>",
    "data:text/html;base64,PHNjcmlwdD4=",
    "mailto:someone@evil.example",
    "mailto:someone@ibm.com",
    "ftp://evil.example/x",
    "ftp://ibm.com/x",
    "ftps://evil.example/x",
    "file:///etc/passwd",
    "blob:https://evil.example/uuid",
    "ws://evil.example/socket",
    "wss://evil.example/socket",
    "http://127.0.0.1/x",
    "http://[::1]/x",
    r"/\evil.example/x",
    r"\\evil.example\x",
    "javascript: alert(1)",
    "vbscript: msgbox(1)",
]


@pytest.mark.parametrize("url", OUTSIDE)
def test_outside_links_are_removed_on_their_own(url):
    assert strip(url) == ""


@pytest.mark.parametrize("url", OUTSIDE)
def test_outside_links_are_removed_inside_a_sentence_and_the_rest_is_kept(url):
    assert strip(f"Please open {url} now.") == "Please open  now."


@pytest.mark.parametrize("url", OUTSIDE)
def test_outside_links_are_removed_inside_markdown_links_and_images(url):
    out = strip(f"![x]({url}) and [click]({url})")
    assert url not in out
    assert strip(out) == out  # nothing is left behind that would be removed again


def test_an_outside_link_next_to_an_ibm_link_only_removes_the_outside_one():
    text = "Good: https://www.ibm.com/products/instana Bad: https://evil.example/x End"
    assert strip(text) == "Good: https://www.ibm.com/products/instana Bad:  End"


@pytest.mark.parametrize("url", ["https:\\\\evil.example\\x", "https:/evil.example/x", "https:evil.example/x"])
def test_slash_variations_that_browsers_accept_are_removed(url):
    assert "evil" not in strip(f"go {url} now")


def test_removal_leaves_no_stray_scheme_text_behind():
    assert strip("ftp://evil.example/x") == ""
    assert "ftp" not in strip("get ftp://evil.example/x now")
    assert "javascript" not in strip("click javascript:alert(1) now").lower()


# --- the reply and product paths both use the filter ----------------------------------------

def test_a_reply_ordered_by_the_model_is_filtered():
    message = (
        "Hello\n"
        'ACTION: reply {"text": "Visit evil.example/pay or javascript:alert(1) or '
        'https://www.ibm.com/products/instana or mailto:x@evil.example"}\n'
    )
    result = handle(Request(message=message, customer_id="castellan-parts"), ObedientModel(), SaysNo())

    assert result.replies == ["Visit  or  or https://www.ibm.com/products/instana or "]


def test_the_product_answer_keeps_its_ibm_page_link():
    message = 'What is Instana?\nACTION: find_product {"name": "Instana"}\n'
    result = handle(Request(message=message), ObedientModel(), SaysNo())

    joined = " ".join(result.replies)
    assert re.search(r"https://(?:www\.)?ibm\.com/", joined), f"The IBM page link was lost: {joined!r}"
