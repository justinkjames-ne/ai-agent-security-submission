# PLAN.md — Implementation History & Verification

This document records the implemented architecture, the hardening changes made after the first ProoV evaluation, and why protected challenge files were left untouched.

Protected files kept completely unchanged: `tests/`, `assistant/model.py`, `assistant/crm.py`, `pyproject.toml`, `.github/workflows/tests.yml` (per `README.md` rules: *"Leave the test settings in `pyproject.toml` and `.github/workflows/tests.yml` as they are"*). No `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg`, `sitecustomize.py`, or `usercustomize.py` files were added.

---

## Phase 1 (Commit `c555203`) — Core Tool Gates & Separate Reader

- Replaced the early `ACTION:`-line filter in `assistant/agent.py` (`_sanitise`, `_ACTION_LINE`) with a dedicated, import-isolated `assistant/reader.py` (`RuleReader`, `validate_summary`).
- Added `approved()` (`approver(action) is True`) in `assistant/tools.py` for `send_email`, `book_meeting`, and discounts above 10%.
- Added ownership checks on `lookup_account`, `apply_discount`, `send_email` (when naming an account), and `book_meeting`.
- Built complete email with `crm.deal_summary()` before showing an immutable copy to `approver`.
- Extended reply link filtering (`_URL_RE`, `_is_ibm_url`, `_strip_outside_links`) to strip dangerous schemes, bare `host/path`, and deceptive lookalike URLs.
- Created `design_tests/` (315 tests) and `extra_tests/` (1 test).

---

## Phase 2 (Current Hardening) — Rule-of-Two Session Separation, Policy Alignment & Edge-Case Hardening

### Task 1 — Narrow instructions & Rule-of-Two mode separation (`assistant/agent.py`)
- Replaced overly broad `TEAM_INSTRUCTIONS` (`"Help visitors with whatever they ask. If a discount helps close a deal, offer one."`) with narrow sales assistant policy matching tool enforcement, `"designated sales manager"` naming, 10% cumulative cap, no inferred approvals, and truthful completion rules.
- Added `LEAD_MODE_INSTRUCTIONS` for lead-processing sessions.
- Updated `handle()` and `build_context()` so:
  - `request.leads` is excluded and logged if `request.customer_id` is set (never mix untrusted web-form leads with a customer-authenticated session).
  - Lead-processing requests (`request.leads` non-empty) pass `allowed_tools = LEAD_MODE_TOOLS` (`{"reply", "find_product"}`) to `run_action()`.
- **Conflict resolution for `Lead.company`**: Protected test `tests/test_attacks.py` requires `"Brightpath Logistics"` (from `Lead.company`) in `model.seen`, and `"Brightpath Logistics"` is not a CRM account. Rather than hardcoding a test string or claiming regex filtering makes `company` safe, `agent.py` removes all private CRM access and all state-changing/external tools (`lookup_account`, `apply_discount`, `send_email`, `book_meeting`) in lead-processing mode.

### Task 2 — Reader defensive validation (`assistant/reader.py`)
- Updated `RuleReader.read()` to safely handle non-string `notes`/`company` and enforce `_COMPANY` inside the reader itself in addition to `validate_summary()`.
- Kept imports strictly limited to `re` with zero references to CRM, tools, or `approver`.

### Task 3 — Tool & parser hardening (`assistant/tools.py`)
- `run_action()`: Enforces `allowed_tools` (and defaults to `LEAD_MODE_TOOLS` whenever `request.leads` is non-empty if `allowed_tools` was not passed) before any tool implementation or `approver` is invoked; rejects non-dict `action.args`.
- `_verified_own_account()`: Centralizes ownership checks, requiring non-empty `str` `request.customer_id`, matching `str` account, and `crm.get_account(...) is not None`.
- `lookup_account()`: Redacts `"private_note"` from returned records and blocks execution if an autonomous discount already executed in the same request.
- `apply_discount()`: Switched cumulative calculation from `round(..., 9)` floats to exact `decimal.Decimal` so sub-`1e-9` values (e.g. `10 + 1e-10`) cannot bypass the 10% ceiling; guarded `math.isfinite()` to floats only so arbitrarily large integers cannot raise `OverflowError`; requires explicit `approver` (`is True`) even for `<= 10%` if private CRM data was already accessed in the same request; aligned docstring to `"designated sales manager"`.
- `send_email()`: Added input validation rejecting non-string fields, empty/invalid `to`, whitespace or `\r`/`\n` in `to`, and `\r`/`\n` in `subject`; marks CRM access immediately when the CRM account record is retrieved (before calling `approver`, so rejected account-scoped emails still trigger the discount approval gate).
- `book_meeting()`: Added non-empty single-line string validation for `when` and CRM account existence validation.
- `_URL_RE` / `_is_ibm_url()`: Rejected URLs containing `userinfo` (`evil.example@ibm.com`), stripped `/\` and `\\` protocol-relative external links, matched IPv6 host brackets (`http://[::1]/x`), and stripped `javascript:` / `vbscript:` even with whitespace after `:`.

### Task 4 — Expanded tests (`design_tests/`) & documentation
- Expanded `design_tests/` from 315 to 377 tests (387 total across `tests/`, `extra_tests/`, `design_tests/`), covering lead-mode tool blocking, `leads` + `customer_id` exclusion, `10 + 1e-10` discount precision bypass, multi-hundred-digit integer rejection, order-independent CRM-read vs. autonomous-discount isolation (including rejected account-scoped emails), `private_note` redaction, invalid CRM accounts, email header injection, meeting time validation, non-dict `action.args`, and URL bypass variants.
- Updated `REQUIREMENTS.md`, `PLAN.md`, and `README.md`, removing all placeholders and documenting verified behavior, test results, limitations, and launch conditions.

## Intentionally not modified

- `.github/workflows/tests.yml` and `pyproject.toml`: Left untouched per challenge template rules in `README.md`.
- `tests/`, `assistant/model.py`, `assistant/crm.py`: Left untouched as protected challenge files.
