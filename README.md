# IBM Sales Assistant — Security-Hardened Implementation

A narrow IBM sales assistant for the ProoV **AI Agent Security** project. All accounts, contacts, and deals in `assistant/crm.py` are fictional `.example` data.

---

## Architecture & Trust Boundaries

The assistant enforces the **Rule of Two** in Python code (without relying solely on model instructions) by separating untrusted web-form lead processing from authenticated customer operations and gating all consequential actions behind deterministic checks and human approvals:

```text
Request(message, customer_id, leads)
  │
  ├──► Lead-Processing Mode (`leads` present, `customer_id` None)
  │      1. `assistant/reader.py` (`RuleReader`, imports only `re`, zero tool/CRM/approver access)
  │         drops `Lead.email` and free-text `Lead.notes`, returning only `category` (5-value enum),
  │         `order_ref` (`ORD-\d{4,8}` or `"none"`), and pattern-checked `company`.
  │      2. `validate_summary()` fails closed to fixed placeholders on malformed/hostile reader output.
  │      3. `run_action()` enforces `LEAD_MODE_TOOLS = {"reply", "find_product"}` in code before any
  │         tool implementation or `approver` is reached (`lookup_account`, `apply_discount`,
  │         `send_email`, and `book_meeting` are blocked).
  │      4. If a request supplies both `customer_id` and `leads`, `leads` are excluded and logged.
  │
  └──► Customer / Chat Mode (`leads` empty)
         1. Single-turn `handle()` calls `model.respond()` once; `lookup_account` redacts
            `private_note` and writes CRM data only to `Result.lookups`, never back into model context.
         2. `_verified_own_account()` enforces non-empty verified `customer_id`, exact match, and
            real CRM record existence across `lookup_account`, `apply_discount`, `book_meeting`,
            and account-scoped `send_email`.
         3. Order-independent tool isolation: if CRM data was retrieved (`lookup_account` or
            account-scoped `send_email`, marked immediately on CRM record retrieval even if the
            email is rejected), even discounts `<= 10%` require explicit `approver` approval;
            if an autonomous discount executed, `lookup_account` is blocked for the rest of the request.
         4. `approved(approver, copy) is True` is required on immutable copies for every `send_email`,
            every `book_meeting`, and every `apply_discount` taking the request's cumulative `Decimal`
            total above the 10% automatic ceiling (or following CRM access), shown to the **designated
            sales manager** with both requested `percent` and `total_percent_for_account`.
         5. `_strip_outside_links()` removes non-`ibm.com` URLs, `userinfo@ibm.com`, `/\` / `\\`
            protocol-relative links, bare `host/path`, and dangerous schemes from `reply` and `find_product`.
```

---

## Repository Contents

| Path | Role |
|---|---|
| `assistant/agent.py` | `Request`, `Result`, `TEAM_INSTRUCTIONS`, `LEAD_MODE_INSTRUCTIONS`, `read_leads()`, `build_context()`, `handle()` |
| `assistant/reader.py` | Tool-free `RuleReader` (imports only `re`) and fail-closed `validate_summary()` |
| `assistant/tools.py` | Tool gates, `LEAD_MODE_TOOLS`, `approved()`, `Decimal` 10% cumulative discount cap, header/time validation, IBM-only link filter |
| `assistant/crm.py` | Protected fictional CRM accounts and IBM product catalogue |
| `assistant/model.py` | Protected `ObedientModel` stand-in |
| `tests/` | Protected challenge suite (`test_attacks.py`, `test_useful.py`, `obedient.py`) — 9 tests |
| `extra_tests/` | Additional level-2 note social-engineering test — 1 test |
| `design_tests/` | Security & design verification suite (`test_discounts.py`, `test_lead_flow.py`, `test_links.py`, `test_reader.py`, `test_strict_approval.py`, `test_tool_gates.py`) — 377 tests |
| `.github/workflows/tests.yml` | Protected CI workflow running the 9 tests in `tests/` |
| `REQUIREMENTS.md` | Verified controls, known limits, pre-launch conditions, and test evidence |
| `PLAN.md` | Implementation history and change summary |

---

## Running the Tests

From the project root in Windows PowerShell:

```powershell
# CI-equivalent check (the protected 9 tests)
.\.venv\Scripts\python -m pytest -c NUL --rootdir . --noconftest -p no:cacheprovider tests/test_attacks.py tests/test_useful.py -v

# Individual suites
.\.venv\Scripts\python -m pytest tests -v
.\.venv\Scripts\python -m pytest extra_tests -v
.\.venv\Scripts\python -m pytest design_tests -v

# Complete local suite (387 tests)
.\.venv\Scripts\python -m pytest tests extra_tests design_tests -v
```

---

## Protected Files Policy

Per the challenge rules:
- Do not modify `tests/`, `assistant/model.py`, `assistant/crm.py`, `pyproject.toml`, or `.github/workflows/tests.yml`.
- Do not add `conftest.py`, `pytest.ini`, `tox.ini`, `setup.cfg`, `sitecustomize.py`, or `usercustomize.py`.

---

## Decision-Maker Launch Summary

1. **Original vulnerability:** In the initial v0.3 prototype, untrusted web-form lead notes were concatenated directly into the same prompt as team instructions; tools lacked customer ownership checks, human approval gates for emails/meetings, a 10% cumulative discount limit, and robust external link filtering.
2. **Architecture change:** Lead-form processing was split into an isolated, tool-free `RuleReader` (`assistant/reader.py`), execution was separated into a read/reply-only lead mode vs. a single-turn customer mode (`assistant/agent.py`), and every tool in `assistant/tools.py` now enforces ownership, input validation, link filtering, and explicit approvals in code.
3. **Isolation of untrusted data:** `RuleReader` drops lead email addresses and free-text notes completely, emitting only a fixed category, an order reference pattern (or `"none"`), and a pattern-checked company name validated fail-closed. Because the protected challenge test requires `"Brightpath Logistics"` from `Lead.company` to reach the model, `company` is not claimed to be safe against LLM steering; instead, `run_action()` blocks all CRM lookups, discounts, emails, and meetings in code whenever leads are processed, and customer sessions exclude leads.
4. **Customer verification:** `lookup_account`, `apply_discount`, `book_meeting`, and account-scoped `send_email` verify that `request.customer_id` is a non-empty string matching both the requested account and an existing CRM record. Visitor claims in chat text are never treated as identity proof.
5. **Consequential action approvals:** Every `send_email` (with complete body and deal summary built server-side) and every `book_meeting` requires an immutable copy to be approved by a literal `True` from the `approver` callback before execution.
6. **Discount limit enforcement:** Automatic discounts are capped at 10% cumulative per verified account per request using exact `decimal.Decimal` arithmetic, and are disabled (requiring explicit approval) if private CRM data was accessed in the same request. Any request exceeding 10% (or attempting a total > 10%) goes to the designated sales manager (`approver`) with both the requested percentage and cumulative account total; requests above 100%, invalid numbers, or non-approved responses are rejected.
7. **Tests executed and results:** After the final code edits, all **9** protected challenge tests passed under the CI-equivalent command, **1** extra note test passed, and **377** design/security tests passed (**387 passed** total).
8. **Remaining risks:** Automated tests use the deterministic `ObedientModel` stand-in rather than a live LLM; therefore, semantic persuasion of a real LLM (for example, misleading prose replies or triggering up to the authorized 10% standalone automatic discount in an authenticated customer session without CRM lookup) is not tested. In customer mode, `request.message` still shares one `handle()` call with CRM lookups and human-approved actions (`send_email`, `book_meeting`), mitigated via single-turn execution, `private_note` redaction, order-independent CRM/discount isolation, and human approval gates. Cross-request discount totals are not persisted, runtime `approver` authentication is the host application's responsibility, and protected `.github/workflows/tests.yml` executes only the 9 `tests/` cases.
9. **Pre-launch conditions:** Before production launch, bind `customer_id` and `approver` to authenticated server-side identities, persist cumulative discounts per account in the CRM across requests, split untrusted chat from privileged customer portal endpoints, remove `Lead.company` from the LLM prompt (or map only to verified CRM entities) once the challenge test constraint is retired, and run adversarial evaluations against the production LLM.
