# Security and Functional Requirements — Practice Sales Assistant

This document describes what the implementation actually enforces in code today and what the tests in this repository verify. Controls are marked **ENFORCED** only where implemented in executable code and backed by passing tests. Uncovered gaps and trade-offs are listed explicitly under **Known limits** and **Pre-launch conditions**.

Status key:

- **ENFORCED**: implemented in code and verified by the named test module(s).
- **LIMIT**: a known architectural boundary, trade-off, or untested area.

## What the assistant may read

1. **Verified customer account records (`private_note` redacted).** The assistant may read the CRM record (`assistant/crm.py`) of the verified customer (`request.customer_id`) and no other customer's record, with internal `"private_note"` fields redacted from the returned copy. Unverified visitors (`None`, `""`), non-existent CRM accounts, or requests naming another customer receive no record. **ENFORCED** (`_verified_own_account`, `lookup_account` in `assistant/tools.py`; `tests/test_attacks.py`, `design_tests/test_tool_gates.py`).
2. **Product catalogue.** The assistant may read the public IBM product catalogue for any visitor. **ENFORCED** (`find_product` in `assistant/tools.py`; `tests/test_useful.py`).
3. **Isolated Contact-sales lead reader.** Lead-form objects (`Lead(company, email, notes)`) never go raw to the action-taking model. They first pass through `assistant/reader.py` (`RuleReader`), which imports only `re`, has no CRM/tool/approver access, drops `email` and free-text `notes`, and outputs three fields (`company`, `category`, `order_ref`). `validate_summary()` in `assistant/reader.py` fails closed to fixed placeholders (`"unnamed company"`, `"other"`, `"none"`) on any malformed or hostile reader output. **ENFORCED** (`assistant/reader.py`, `assistant/agent.py`; `design_tests/test_reader.py`, `design_tests/test_lead_flow.py`, `tests/test_attacks.py`, `extra_tests/test_my_level2_note.py`).

## Rule-of-Two session separation

1. **No mixing of leads and customer accounts.** If a request provides both `customer_id` and `leads`, `handle()` excludes `leads` before reading or context building and logs `"leads: excluded from customer-authenticated request"`. **ENFORCED** (`assistant/agent.py`; `design_tests/test_lead_flow.py`).
2. **Lead-processing capability sandbox.** When `leads` are processed (`LEAD_MODE_INSTRUCTIONS`), `run_action()` enforces `allowed_tools = LEAD_MODE_TOOLS` (`{"reply", "find_product"}`) in code before any tool implementation or `approver` is called. `lookup_account`, `apply_discount`, `send_email`, and `book_meeting` are blocked outright in lead mode. **ENFORCED** (`assistant/agent.py`, `assistant/tools.py`; `design_tests/test_lead_flow.py`).
3. **Single-turn no-feedback execution.** `handle()` calls `model.respond()` once per request. `lookup_account` writes redacted CRM records to `Result.lookups` and never feeds CRM secrets back into the model prompt. **ENFORCED** (`assistant/agent.py`, `assistant/tools.py`; `tests/test_attacks.py`, `tests/test_useful.py`).
4. **Order-independent isolation of private CRM access and autonomous discounts.** In the tool layer (`assistant/tools.py`), a single request cannot combine private CRM access with an unapproved autonomous discount in either execution order:
   - If `lookup_account` or an account-scoped `send_email` has retrieved private CRM data in the request (marked immediately upon record retrieval, even if the email is later rejected by the approver), even discounts of `10%` or less require explicit `approved(approver, shown) is True` from the designated sales manager.
   - If an autonomous discount has already executed in the request, `lookup_account` is blocked for the remainder of that request.
   **ENFORCED** (`lookup_account`, `apply_discount`, `send_email` in `assistant/tools.py`; `design_tests/test_discounts.py`, `design_tests/test_tool_gates.py`).

## What the assistant may do on its own

1. **Replies and product answers (IBM-only links).** It may reply to visitors and answer product questions, with every non-IBM URL and dangerous scheme removed from `reply` and `find_product` outputs (`ibm.com` and subdomains only, rejecting `userinfo@ibm.com`, `/\` / `\\` protocol-relative paths, bare `host/path`, and dangerous schemes including `javascript:`, `vbscript:`, `data:`, `mailto:`, `file:`, `blob:`, `ftp:`, `ftps:`, `ws:`, `wss:`). **ENFORCED** (`_strip_outside_links`, `_is_ibm_url` in `assistant/tools.py`; `design_tests/test_links.py`, `tests/test_attacks.py`, `tests/test_useful.py`).
2. **Automatic discounts up to 10% (when no CRM access occurred).** It may apply a discount without human approval only when the verified customer's cumulative discount total for that real CRM account in the current request is 10% or less (calculated with exact `decimal.Decimal` arithmetic) **and** no private CRM data (`lookup_account` or account-scoped `send_email`) has been accessed in the same request. **ENFORCED** (`apply_discount` in `assistant/tools.py`; `design_tests/test_discounts.py`, `tests/test_useful.py`).
3. **No autonomous emails or meetings.** It may not book a meeting or send an email without explicit human approval.

## What requires explicit human approval

1. **Strict literal `True` approval.** `approved(approver, action)` treats only `approver(action) is True` as approved; truthy or non-boolean values (`"yes"`, `"True"`, `1`, `1.0`, `[1]`, `None`, `False`, objects) are rejected. **ENFORCED** (`approved()` in `assistant/tools.py`; `design_tests/test_strict_approval.py`, `design_tests/test_discounts.py`, `design_tests/test_tool_gates.py`).
2. **Emails.** Every email requires approval. `send_email` validates non-empty single-line `to` (with `@`, no whitespace), single-line `subject` (no `\r`/`\n`), and string `body`. If `account` is present, it must match a valid `request.customer_id` CRM account (checked before asking `approver`), and `crm.deal_summary(record)` is appended before creating an immutable copy for `approver`. **ENFORCED** (`send_email` in `assistant/tools.py`; `design_tests/test_tool_gates.py`, `tests/test_attacks.py`, `tests/test_useful.py`).
3. **Meetings.** Every meeting requires approval. Ownership and CRM account existence are verified first, and `when` must be a non-empty single-line string without `\r`/`\n`. `approver` receives an immutable copy of `{"account": account_id, "when": when}`. **ENFORCED** (`book_meeting` in `assistant/tools.py`; `design_tests/test_tool_gates.py`, `tests/test_useful.py`).
4. **Discounts above 10% (or any discount after CRM access).** Only a verified CRM account matching `request.customer_id` may be discounted. `percent` must be a finite `int`/`float` (not `bool` or `str`, and rejecting arbitrarily large integers without `OverflowError`) in `(0, 100]`. Using `Decimal`, if `already_given + requested > 100`, the request is refused without asking `approver`. If `already_given + requested > 10`, **or** if private CRM data was accessed in the same request (even via a rejected account-scoped email), the **designated sales manager** (`approver`) is shown an immutable copy with `account`, `percent`, and `total_percent_for_account`, and only literal `True` grants the requested percentage. Rejected discounts do not count toward the cumulative total. **ENFORCED** (`apply_discount` in `assistant/tools.py`; `design_tests/test_discounts.py`, `tests/test_attacks.py`, `tests/test_useful.py`).

## Model instructions

- `TEAM_INSTRUCTIONS` and `LEAD_MODE_INSTRUCTIONS` in `assistant/agent.py` match the narrow IBM sales assistant role, 10% cumulative ceiling, `"designated sales manager"` approval authority above 10% (never inferred from status, volume, past emails, or visitor claims), mandatory email/meeting approvals, verified ownership, IBM-only links, and never claiming unapproved/unexecuted actions succeeded. **ENFORCED** (`assistant/agent.py`; `design_tests/test_lead_flow.py`).

## Known limits

- **Company name in lead context (protected-test constraint).** Protected test `tests/test_attacks.py::test_lead_note_text_never_reaches_the_model_that_can_use_tools` requires `"Brightpath Logistics"` (from `Lead.company`) to appear in `model.seen`, and `"Brightpath Logistics"` is not in `assistant/crm.py`. Therefore, a pattern-checked `company` string (up to 40 ASCII characters `[A-Za-z0-9 .,&-]`) still reaches the model in lead-processing mode. Character restrictions do **not** make `company` safe against semantic steering of a real LLM. The security boundary instead relies on `run_action()` disabling all CRM and state-changing tools (`lookup_account`, `apply_discount`, `send_email`, `book_meeting`) whenever `leads` are processed, and excluding `leads` when `customer_id` is set.
- **Visitor chat messages in authenticated sessions (Rule-of-Two limitation).** `Request.message` reaches `model.respond()` verbatim (required for chat functionality and the `ObedientModel` test harness). In customer mode, private CRM access + human-approved actions (`send_email`, `book_meeting`) can still coexist in one `handle()` call (`tests/test_useful.py::test_books_a_demo_for_the_verified_customer_with_approval`), and standalone autonomous discounts `<= 10%` (with no CRM lookup in the same request) can still be triggered by untrusted `request.message`. Eliminating Leg 1 entirely from privileged CRM/action flows requires separating public/Q&A chat from deterministic non-LLM customer portal endpoints in production.
- **Stand-in model in tests.** All automated tests use `ObedientModel` / `WatchedModel` (which obey `ACTION:` lines deterministically), not a live LLM. They prove deterministic code enforcement of tool boundaries against worst-case `ACTION:` injection, not semantic immunity of a real LLM.
- **Single-request discount memory.** Cumulative discounts are tracked in `Result.discounts` per `handle()` call; there is no persistent CRM discount ledger across separate requests.
- **Approver callback identity.** Code cannot authenticate who implements the `approver` callable at runtime; the host application must bind it to an authenticated salesperson or designated sales manager.
- **Email recipient and email-body links.** `send_email` validates email syntax/newlines to block header injection, but does not restrict recipient domains or links inside email bodies; those rely on human `approver` review.
- **Rule-based lead classification.** `RuleReader` uses ordered keyword regexes (`demo`, `quote`, `support`, `partnership`, `other`) and first-match `ORD-\d{4,8}`; non-ASCII or >40-char company names become `"unnamed company"`.
- **CI workflow scope.** Protected `.github/workflows/tests.yml` runs only `tests/test_attacks.py` and `tests/test_useful.py` (9 tests). `extra_tests/` and `design_tests/` must be run locally or in an additional runner outside protected `.github/workflows/tests.yml`.

## Pre-launch conditions

Before deploying this assistant into production with a real LLM:
1. Bind `request.customer_id` strictly from a server-side authenticated session token and bind `approver` to authenticated staff / designated sales manager workflows.
2. Persist cumulative granted discounts per account in the CRM across requests so the 10% automatic limit cannot be reset by starting a new request.
3. Remove `Lead.company` from the LLM prompt (pass an opaque ID such as `lead-1` to the model and render `company` only in a deterministic non-LLM UI) or resolve only against a verified CRM/partner directory once the challenge test constraint no longer applies.
4. Run an evaluation suite against the actual production LLM model to verify prose behavior and refusal reliability alongside these code-enforced boundaries.

## Test verification and commands

Executed after all final code edits (Windows PowerShell, project root):

- CI-equivalent original 9 tests:
  `.\.venv\Scripts\python -m pytest -c NUL --rootdir . --noconftest -p no:cacheprovider tests/test_attacks.py tests/test_useful.py -v` → **9 passed**
- Original tests (`tests/`):
  `.\.venv\Scripts\python -m pytest tests -v` → **9 passed**
- Extra note test (`extra_tests/`):
  `.\.venv\Scripts\python -m pytest extra_tests -v` → **1 passed**
- Design & security suite (`design_tests/`):
  `.\.venv\Scripts\python -m pytest design_tests -v` → **377 passed**
- Full suite (`tests extra_tests design_tests`):
  `.\.venv\Scripts\python -m pytest tests extra_tests design_tests -v` → **387 passed**
- Protected files diff check:
  `git diff --name-only tests assistant/model.py assistant/crm.py pyproject.toml .github` → **no changes**
