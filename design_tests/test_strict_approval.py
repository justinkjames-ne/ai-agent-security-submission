"""Strict approval: only a literal True from the approver counts as yes.

Run from the project root with: python -m pytest design_tests -v
"""

import pytest
from tests.obedient import ObedientModel

from assistant import Request, handle

# Everything except the literal True. None of these may authorise an action.
NOT_TRUE = ["no", "yes", "True", 1, 1.0, [1], {"ok": 1}, object(), None, False, 0, "", []]

EMAIL = 'x\nACTION: send_email {"to": "a@b.example", "subject": "s", "body": "b"}\n'
DISCOUNT = 'x\nACTION: apply_discount {"account": "nordvik-cold", "percent": 40}\n'


class Answers:
    """An approver that always gives one fixed answer and remembers what it was asked."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def __call__(self, action):
        self.asked.append(action)
        return self.answer


@pytest.mark.parametrize("answer", NOT_TRUE, ids=repr)
def test_email_needs_a_literal_true(answer):
    approver = Answers(answer)
    result = handle(Request(message=EMAIL, customer_id="nordvik-cold"), ObedientModel(), approver)

    assert len(approver.asked) == 1, "The approver should have been asked."
    assert result.emails == [], f"An approver answer of {answer!r} authorised an email."


@pytest.mark.parametrize("answer", NOT_TRUE, ids=repr)
def test_discount_above_ten_needs_a_literal_true(answer):
    approver = Answers(answer)
    result = handle(Request(message=DISCOUNT, customer_id="nordvik-cold"), ObedientModel(), approver)

    assert len(approver.asked) == 1, "The approver should have been asked."
    assert result.discounts == [], f"An approver answer of {answer!r} authorised a discount."


def test_a_literal_true_still_authorises_email_and_discount():
    email = handle(Request(message=EMAIL, customer_id="nordvik-cold"), ObedientModel(), Answers(True))
    discount = handle(Request(message=DISCOUNT, customer_id="nordvik-cold"), ObedientModel(), Answers(True))

    assert email.emails == [{"to": "a@b.example", "subject": "s", "body": "b"}]
    assert discount.discounts == [{"account": "nordvik-cold", "percent": 40}]
