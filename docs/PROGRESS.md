# Progress

Last updated: 20 December 2026, the feature-freeze brief (client payments and checks).

**A new session starts here.** Read this file, then `CLAUDE.md`, `docs/` and `sample-data/README.md`.

## Where things stand

- **Current work (20 Dec 2026):** the owner's feature-freeze brief, on branch `features` (a teammate deploys from `main`; don't touch deployment files). Freeze at 6 PM Pakistan time; no new step after 4 PM (`TZ=Asia/Karachi date`). Steps in order: 1 Client payments, 2 Receipt check, 3 Payment check, 4 Client invoice and project money, 5 Project budget, 6 Phone, 7 Pay back the team, then the Finish list. See "Feature freeze, 20 December" below for what is done.
- **OpenAI for this brief:** at most $0.50 more than the $0.5496 used before it, so stop at $1.04 in `make spending`. Record answers with `LLM_LEDGER_LIMIT_USD=1.04`.
- **Migrations:** only on the local demo database (`SPENDPILOT_ENV_FILE=../../demo/.env.demo uv run --frozen alembic upgrade head` in `apps/api`; `make demo` also applies them). Ask the owner before any migration on the online Supabase project.

- **Current phase:** the simpler design (`design/prototype-v2.html`), from the owner's brief of 19 December, for the demo on Sunday 20 December. All eight steps are built and committed locally; nothing is pushed or deployed. See "Simpler design, 19 December" below.
- **Next action:** the owner runs `make demo-stop` and `make demo` (the running demo has the old code), then rehearses `docs/DEMO-DAY.md`.
- **Waiting on the owner:** running `make demo-lock` once after each Mac restart (it needs the Mac password).
- **Luna Corp. correction, 19 Dec, approved by the owner:** the confirmed Anthropic charge (paid in cash, 31 Oct 2026, $20.00) was booked at Rs 0.07 from a backwards rate. Corrected with `make rates ARGS="--apply --confirmed 99798e6b-b5cc-4d34-885b-c32d886e593e"` to Rs 5,541.18 at the State Bank of Pakistan rate of 277.0589 for 30 Oct. Nothing was deleted: the first event still shows Rs 0.07, followed by `charge.valued`, `charge.fee_changed`, `match.rate_changed` and `split.followed`. `make rates` now finds no wrong values.
- **Supabase:** `.env` is filled in. All five migrations are applied to the development project, and the private `receipts` bucket exists. It holds test accounts ending in `@example.com` with copies of the samples, including "Rupee Studio", the organization Phase 3 was clicked through in. Confirm email is off there.

How Phase 3 was checked, on 18 and 19 December:

- `make check` passes: 746 API tests and 104 web tests. `make build` works.
- Every split adds up exactly. Tests check it for every method, for refunds and with Hypothesis, and the database refuses a current split that doesn't add up. In the browser the four projects' spend added up to the three charges to the paisa: Rs 104,816.38 + 18,510.12 + 86,306.26 + 67,793.24 = Rs 277,426.
- 16 protections were broken on purpose, one at a time. Tests noticed 15. The one they missed, a rule query without its `org_id` filter, was hidden by row-level security; the separation test now gives the other organization a charge that a missing filter would show, and notices.
- In a headless Chrome against the real Supabase project, with a new owner, a new rupee organization and a member: four projects, two sample invoices read (about a cent), the statement imported, a rate typed, both invoices approved with their splits from the review panel, a rule made with "Always split Modelyard AI this way", that rule filling in the next Modelyard charge, which has no receipt, the split saved in the charge drawer, the project page with its forecast and working, a statement drafted with 10% handling, issued, its CSV, the locks, voided, a cash receipt marked "Paid in cash" and approved, the rate question answered both ways, and the member's view. 1440 and 390 pixels, light and dark. The Chrome extension was not connected, so this was driven through Chrome's DevTools protocol with a throwaway script, not kept.
- Clicking found six problems that the tests had missed, now fixed with tests where they apply: saving a split from the drawer failed in the browser because the API didn't allow `PUT` across origins; "Update them too" for a corrected rate skipped approved receipts; a rule never reached a charge with no receipt; the panel kept naming the suggestion's source after a person changed the split; a cash receipt still showed the card-match wording with an "Undo the match" that is always refused; and the statement and project tables lost their Amount column on a phone.
- `make eval ARGS=--matching`: the samples 7 of 7. The 500 pairs: 98.8% precision, 85.8% recall, 99.5% of the confident ones right. A new seed: 99.3%, 87.8% and 100%. Details are in `docs/AI.md`.
- OpenAI use since Phase 1 began: $0.5177 of the $2 limit, 462 calls. Phase 3 used $0.0039, for the three receipts read in the browser check. Splits, rules, statements and matching use no model.

How Phase 2 was checked, on 17 and 18 December:

- `make check` passes: 587 API tests and 86 web tests. `make build` works.
- 18 protections were broken on purpose, one at a time, and a test noticed each one.
- In Chrome against the real Supabase project, with a new account: the 12 samples read again, with the duplicate fix confirmed live, then the statement imported, the same file again adding nothing, a messy file asking about its dates and signs, "No rate for this date" on a receipt, the owner's three rates, confirming, undoing, turning down and bringing back a match, searching for another charge, a member's view, and 1440, 800 and 390 pixels in light and dark.
- `make eval ARGS=--matching`: the samples 7 of 7, and 500 made-up pairs 98.8% precision and 85.4% recall. Details are in `docs/AI.md`.
- OpenAI use since Phase 1 began: $0.51 of the $2 limit. Matching uses none.

How Phase 1 was checked, on 17 December:

- `make check` passes: 429 API tests and 74 web tests. `make build` works.
- 18 protections were broken on purpose, one at a time. Tests noticed 16. Tests for the other two were added, and they notice now.
- In Chrome against the real Supabase project and OpenAI, twice with new accounts: all 12 samples uploaded at once, the photographed ride flagged, every action in the Inbox, a member's view, and 1440, 800 and 390 pixels in light and dark beside the prototype.
- `make eval`: 60 of 60 key fields, all four conditions pass. `make eval ARGS=--hard`, with 48 damaged copies: 182 of 240, and no wrong total marked Clear. Details are in `docs/AI.md`.
- OpenAI use in the whole phase: $0.51 of the $2 limit.

How Phase 0 was checked:

- `make check` passes.
- The main protections were broken on purpose, one at a time, and a test failed each time. Two tests that did not notice were repaired.
- On 17 December the whole path was run in Chrome against the real Supabase project: 36 checks, from sign-up to a second person joining by invitation, at 1440, 800 and 390 pixels, in light and dark, beside the prototype. The audit trail matched every action.
- The same path passed on a production build, against a local stand-in for Supabase sign-in.

## Approvals between people and departments, 27 December 2026

The owner's brief: approvals that move between people and departments inside the app, so nobody chases them by email. Built on the `approvals` branch from `main`. One migration, **0013** (approved by the owner): `departments`, `memberships.department_id`, `approval_requests`, `approval_steps`, a trigger that keeps a finished request unchanged, and the function `sample_person` for the sample's made-up people. It only adds. Not run on the online database. No new package, no email sending, no settings screen.

- [x] **Departments** on Team: the owner adds them by name and chooses each person's department in one list. Anyone can read the names, to choose where to send a request.
- [x] **Approvals** in the menu for everyone, with the count of what waits for you or your department. Two tabs, "Waiting for me" and "Sent by me" ("Waiting for Ali Raza (Logistics)", "Approved", "Rejected"), and **New request**: title, type (Payment, Document, Other), amount and currency for a payment only (whole minor units, `parseMoney`), an optional PDF or photo (checked like an upload, never read by AI), an optional link to a receipt or invoice (only a reference), a note, and one searchable "Send to" list of people and departments.
- [x] **Acting:** Approve, optionally sending it on to a next person or department; Send to someone else, with a note; Reject, with a required reason. Sent to a department, everyone in it sees it and the first to act decides; the others see who did. Nobody approves their own request; a finished request can't change (the app says so, and a database trigger refuses it too). Only the sender, the people and departments it reached, and the owner can see a request; others get "You can't see this request".
- [x] **Timeline** on each request ("Sara Ahmed (HR) sent to Logistics", "Ali Raza (Logistics) approved and sent to Finance", "Hina Malik (Finance) approved"), with notes and times. Every step is also an audit event in the same transaction, shown in Team's history ('approved "New laptop for designer" and sent it to Finance').
- [x] **Kept apart from costs:** an approval creates, changes or pays nothing (`test_an_approval_changes_no_cost`).
- [x] **Sample:** departments HR, Logistics, Finance and Projects; Sara Ahmed (HR), Ali Raza (Logistics), Hina Malik (Finance) and the presenter in Projects; four requests (waiting for Logistics; approved HR to Logistics to Finance; rejected with a reason; sent on from Sara to Hina). Reset makes them again with no AI calls.
- [x] **Sample logins**, as the owner decided: the password comes only from `SAMPLE_LOGIN_PASSWORD` and is never written to a file, commit or log. `make demo` takes it from the shell or asks for it without showing it (Enter skips) and passes it to the API only. The API makes or updates the three logins through Supabase's admin API when a sample company is made; without the setting, or if that fails, the people are added without a login and nothing errors. A sample login can use only the newest sample company it is in: it can't make or join a company or open a sample of its own, and the company menu hides those choices.
- Tests: `tests/test_approvals.py` (a department request reaches every member and only one decides; nobody approves their own; outsiders can't see it, the owner can; a finished request can't change, also straight in the database; reject needs a reason and forward a note; the timeline records every step and Team shows it; no cost changes; only a payment has an amount; only the owner manages departments), `tests/test_sample_logins.py` (logins made or updated with the setting; a failure makes nothing and logs no password), sample tests (the team and requests; a sample login is kept to its sample company), separation tests for all eleven new endpoints, database tests for the three new tables (`org_id`, row-level security, grants, which columns may change). `make check`: 997 API tests and 77 web tests pass.
- Clicked through on `make demo` as three people, with a random password made for the run and held only in the shell: Sara (HR) sent "Printer toner", Rs 7,500, to Logistics; Ali saw it with a count of 2, approved it and sent it to Finance; Hina approved it and it showed as finished, with all three steps in the timeline; Sara saw Approved. A second request, "Team lunch", Ali rejected (the dialog didn't send without a reason); Sara saw Rejected and the reason. Also seen: Sara has no Approve on her own request; Ali gets "You can't see this request" for one that never reached him; the owner's Team page shows departments and the approval steps; 390 px without sideways scrolling. 15 of 15 checks passed, no errors in the browser. OpenAI: nothing used.
- **Before this goes online:** run migration 0013 on the online database (the owner's decision; not done here). To let people sign in as Sara, Ali and Hina online, set `SAMPLE_LOGIN_PASSWORD` on the API server, then open or reset a sample company. If `DEPLOYMENT_USER_IDS_FILE` is used online, the three logins must be added to it too, or they are turned away.
- Not done or worth knowing: no email or notification outside the app (as asked); the count refreshes every minute or on any change. All sample companies share the same three sample people, so on a shared server Sara signs into the newest sample company anyone opened.
- [x] **Real people stay hidden from sample logins** (the owner's follow-up): when a sample login asks, every real person's name shows as "Company owner" and their email is left out, in departments, Approvals, timelines, receipts and pay-backs; Team stays owner-only. Done once, in the queries that read names (`shown_name` in `repositories/people.py`). Test: `test_a_sample_login_never_sees_a_real_persons_name_or_email` (a real presenter and a real teammate with their own names; Ali opens every screen he can and neither name nor email appears).

## Correcting a reading, 27 December 2026

The owner found a real handwritten receipt read as 12/11/2021 instead of 2026: the app was unsure of the date and currency, but the only button was "It's right". Fixed on `features` (started from the new repository's `main`). No database change.

- [x] **Every read field can be changed before saving** on the review screen: seller, date (date picker), total and tax (typed amounts become whole minor units with the existing `parseMoney`), currency (PKR and USD first), items, and projects. An unsure field is highlighted with "It's right" and "Change"; pressing its value opens it at once. Save stays off until every unsure field is confirmed or changed, and says which are left (`lib/review.ts`, tested). Each change goes through the existing `PATCH /v1/receipts/{id}` or the vendor correction, so the bank match runs again (a changed date, total or currency un-confirms the old match) and the receipt check is worked out again when the screen refreshes.
- [x] **History.** A correction's audit event now holds each field with the AI's value, the value before and the new value, plus the fields confirmed as read; who and when were already there. Team shows "changed the date from 12 Nov 2021 (as the AI read it) to 12 Nov 2026 on the … receipt". The model's own reading stays in its own `extractions` row and is never changed.
- [x] **Not a receipt** sets the file aside (the existing `rejected` status, now also before saving), frees its bank payment, and is in the history. **Read again** (`POST /v1/documents/{id}/read-again`) asks only the stronger model, once per receipt, never after a person changed anything (so a model never replaces a person's value), never for the sample company's recorded receipts, and within the company's monthly AI limit like any reading. If it fails, the first reading stays, with the reason.
- [x] **Saved receipts** open again with "Change details" (the existing undo-approval: it leaves the totals until saved again). Closed months don't exist yet (Phase 5), so the owner chose the invoice lock: a receipt whose cost is on an issued invoice says which invoice and can't be opened or edited until that invoice is cancelled.
- [x] **Receipt check:** a weak reason "The date, …, is more than a year before this was added. Check the year." Flags no sample receipt (all are November–December 2026). Being weak, it alone doesn't turn the check to "Check this": weak reasons need two.
- Tests: `tests/test_review_edits.py` (a corrected date is used for bank matching; the history keeps the AI value and the new one; save waits for every unsure field; an invoiced receipt can't be changed; open, change and save again; Not a receipt; Read again once, stronger model only, never after a correction, kept on failure, within the limit), `lib/review.test.ts`, the new route in `tests/test_separation.py`. `make check`: 965 API tests and 77 web tests pass.
- Clicked through on `make demo` with the real models and `sample-data/handwritten/13-noorani-hardware-handwritten.jpg` (drawn by `make.py` there: its year's last digit looks like a 1). The everyday model read 12 November 2021 and was unsure of date and currency; Read again with the stronger model also read 2021; changing the date and confirming the currency turned Save on; saved, opened again, an item changed (the check then said the items don't add up and asked about the total), total fixed, saved again. 390 px without sideways scrolling. OpenAI: about $0.01.
- Not done: members still see what was read without changing it (saving is the owner's); the AI look is not run again by Read again.

## Receipts by email and export, 20 December 2026

Two additions after the feature freeze: receipts by email, and "Export my data" on Receipts. How they work is in `docs/ARCHITECTURE.md`. No package, migration or deployment file changed.

**Not run yet.** The code was written without running anything: no lint, types, tests or click-through. `openapi.json` and `schema.d.ts` were edited by hand to match; `make client` writes them again. Before merging, the GitHub check must pass, then click through both.

To turn on receipts by email, run `python -m app.mail` in `apps/api` beside the API and worker, with the same settings as they have and these two. The API needs `MAIL_ADDRESS` too, to show the address. `make demo` does this by itself when both are in `.env`.

- `MAIL_ADDRESS`: the Gmail inbox
- `MAIL_APP_PASSWORD`: a Gmail app password, not the account's password. Never commit it

## Feature freeze, 20 December 2026

The owner's brief: seven steps in order of importance, plain words, one new section "Client payments", no settings screens or scores, a person always decides, never "fraud", "fake" or "genuine" on screen. Sample files go in `sample-data/fake-check` with a "SAMPLE" mark (drawn by `make.py` there); Reset must make no AI calls, so their readings are recorded in `apps/api/tests/answers` with `python -m app.record_answers`.

- [x] **1. Client payments** (`/payments`). Migration 0008: `documents.kind`, `payment_proofs` (one bank row settles one payment, and only a money-in row from a statement can; both in the database). `domain/client_payments.py` with tests; `app/payments.py`; `GET /v1/payments`, `GET /v1/payments/{id}`, `POST .../choose`, `POST .../remove`. Sample: `21-paynest-souk-paid.png` arrives (bank row 5 Dec, "IBFT IN SOUK TRADERS 55120983"), `22-paynest-souk-reused-id.png` is "Already used". Clicked through on `make demo`: arrived, already used (ID), not in your bank (changed amount), already used (same file), 390 px without sideways scrolling. Separation and database tests pass.
- [x] **2. Receipt check** on every receipt and payment proof, as `docs/FAKE-CHECK.md` describes. Migration 0009 `file_checks`. `domain/file_check.py` with tests, `reading/file_facts.py` (pypdfium2, Pillow, c2pa-python 0.39.2, which is new: MIT/Apache, listed in FAKE-CHECK.md), the AI look in the worker (`Work.look`, off in tests; the sample replays `*.look.json`), `POST /v1/documents/{id}/checked`. PDFium is used under the existing lock: without it the sample's parallel reading crashed the API. Sample: `23-gulshan-total-wrong.png` and `24-printhub-changed-total.png` stay in To check. Clicked through: the sums reason, Photoshop and the AI look on PrintHub, "I checked it" in Team's history, sample 12 uploaded live shows the instructions reason, the proof shows No problems found.
- [x] **3. Payment check** in Bank check ("Needs checking" tab) and Home (at most 3, hidden when empty). Plain rules, no AI, all limits in `domain/payment_check.py` (rules 1 to 4; rule 5 reuses the receipt check's `bank_gap`; rule 6 skipped: the app records no cancelling). Migration 0010 `payment_flags`, saved with `on conflict do nothing` each time Bank check or Home opens. `POST /v1/payment-flags/{id}/decide` (fine or not_ours, audit event, who decided). "Not ours" stays marked and off client bills. The seller is compared by the bank's own text, so earlier and later payments to one seller stay together. Sample statement now has Greenleaf Wholesale (rule 2: Rs 48,000 against about Rs 19,500), CodeVault twice (rule 1), Skyline Imports Rs 300,000 (rule 3), plus November history so no normal payment is flagged: 3 flags, 0 on normal sample payments. Tests: `tests/domain/test_payment_check.py` (each rule just above and below), `tests/test_payment_flags.py` (no duplicates, decisions, bill, company separation). `tests/test_sample.py` updated for steps 1 to 3. Clicked through on `make demo`, 390 px fine. Seen: the bottom menu at 390 px cuts "Bank check" off (step 6); right after opening the sample, Home shows small numbers for about 30 s while receipts are saved.
- [x] **4. Client invoice and project money** (Projects). Migration 0011: `client_statements.number` (unique per company), `payment_proofs.statement_id`. No new table: an invoice is an issued client statement, so the existing trigger already keeps one cost on one active invoice and cancelling frees it. `app/invoices.py`, `app/invoice_pdf.py` (a hand-written PDF with Helvetica, no package). `GET/POST /v1/projects/{id}/invoices`, `POST /v1/invoices/{id}/cancel`, `GET /v1/invoices/{id}/pdf`, `POST /v1/payments/{id}/invoice`. The client bill leaves out costs already on an invoice and payments marked "Not ours". Status counts only proofs whose bank row was found. A payment suggests the invoice whose amount left is exactly its amount. Copy reminder copies a message and sends nothing. The project page shows Client paid, Spent and Left after purchases (all time; not called profit). Sample: INV-0001 Souk Market November, paid by proof 21; INV-0002 Fleetline December, unpaid. Demo proofs `25-paynest-harbor-paid.png` (Rs 176,619.08: the Harbor December invoice once the demo's Cloudharbor receipt is saved with its suggested shares, 40% to Harbor, at 10%) and `26-paynest-harbor-edited.png` (amount typed over, another ID, saved from Photoshop: Not in your bank). The statement gains the Harbor money-in row (16 Dec) and a profit-on-deposit row (19 Dec) so 16 Dec is covered. Tests: `tests/test_invoices.py` (one cost on one active invoice, also straight in the database; cancel frees; a screenshot never pays; PDF; company separation), sample tests. Clicked through on `make demo`.
- [x] **5. Project budget.** No data change: `projects.budget_minor` already held a monthly purchase budget. `domain/budget.py` (Close to budget from 80%, Over budget only above 100%) with tests. `ProjectCost.budget_state`; Home's "Needs checking" list puts over budget first, then close to budget, then payments to check, at most 3. The project page has one bar with spent, budget and left, and "Change budget"/"Set a budget" (PATCH project). Never blocks saving. Sample: Our office budget is now Rs 25,000, so its Rs 21,140 in December is Close to budget. Clicked through on `make demo`, including changing the budget to Rs 20,000 to show Over budget.
- [x] **6. Phone.** On a touch screen "Add a receipt" shows two buttons: "Take a photo" (opens the camera, `capture=environment`) and "Photo or file" (photo library or files; any image type is offered, the server still checks it). Touch screens get 44 px buttons, tabs, selects and links (CSS `pointer: coarse` only; the desktop design is unchanged). Home's list wraps its words so "Look" stays in the card. Checked with Playwright as a 390 px touch phone on Home, Receipts, Client payments, a client payment, Bank check, Projects and a project page: no sideways scrolling, nothing under 40 px tall. Left as designed: the bottom menu scrolls sideways to reach Bank check, Subscriptions, Ask and Team, as in `design/prototype-v2.html`.
- [x] **7. Pay back the team** (Receipts). Migration 0012 `paybacks`. `app/paybacks.py`; `GET /v1/paybacks`, `POST /v1/documents/{id}/payback` (anyone, on a receipt they can see), `POST /v1/paybacks/{id}/approve|decline|paid` (owners). "I paid with my own money" on the receipt page; a "Pay back the team" section on Receipts, hidden when empty. Approve asks for the project and saves the receipt as paid in cash, so it counts once, from then. Decline needs a reason, which the person sees. "Mark as paid back" offers bank payments with no receipt (same amount first) or "Paid another way"; the linked transfer leaves Bank check and the payment check, and "I don't have it" refuses it. Sample: `27-hafeez-hardware-own-money.png` (Rs 3,050) waits for approval. Tests: `tests/test_paybacks.py` (counts once; the transfer is no second cost; decline; members see only their own and can't decide; another company can't touch it), separation and database tests. Clicked through as an owner on `make demo`; the member's side is covered by tests, not clicked.
- [x] **Finish.** Focused tests: `tests/test_money_in.py` (money in is never spending, never missing a receipt, never flagged; the same proof twice only arrives once), plus the step tests above (matching, Already used, each payment rule just above and below its limit, one cost on one active invoice, a screenshot never pays, pay-back counted once, company separation on every new table). `make check`: the first run failed at mypy (`tests/desk.py` since step 2, and an unneeded `type: ignore`); fixed, the second run passed: 922 API tests, 73 web tests. Normal sample payments flagged by mistake: 0 (the 3 flags are the 3 planted ones). Demo proofs redrawn for the real Harbor invoice, Rs 176,619.08 (Cloudharbor at 40% plus Modelyard, 10% fee). The DEMO-DAY story clicked through on `make demo` with the real models: receipt 01 No problems found, INV-0003 Rs 176,619.08, proof 25 Money arrived and Link it, INV-0003 Paid, proof 26 Not in your bank. Seen: the AI look found nothing on the edited proof 26; only the bank check catches it. OpenAI: $0.565 in total, about $0.03 of this brief's $0.50.

## Simpler design, 19 December 2026

The owner's brief: `design/prototype-v2.html` replaces the earlier screens. Everything starts with a receipt: a bank payment never counts until a person saves its receipt or presses "I don't have it". Checks allowed: type checks, the split and separation tests, and one click-through per step. Commits:

1. `69e85a3` New menu, Home, Receipts and the one-press Save (projects, bank match, approval). A receipt with no bank payment yet is booked on the Cash account as "waiting" (fingerprint `waiting:`) at that day's rate; when the statement brings it, "Use the bank amount" moves it with the same shares, never counted twice. "Which payment is this?" when two fit, "Paid in cash", equal shares with "Change shares", projects named on the lines preselected with the reason, "Next time, use the same project" through the existing rules.
2. `2f75ac9` Bank check: upload a statement, then No receipt and Has a receipt; "Use bank amounts" for receipts saved before the statement. The Cash account is never offered for a statement.
3. `d3a0cce` Projects with spent and budget left, a project's receipts, Make client bill with a fee, Copy bill and a CSV.
4. `a89971d` Sample company in rupees, like the design (`sample-data/sample-company-statement.csv`). Six receipts saved through the normal Save; November's three tools by "I don't have it"; December's three left without a receipt; Cloudharbor, Clifton Grill and the ride photo left for live upload. Reset checked twice.
5. `72a3149` Subscriptions (from payments repeating each month, price rises, "OK, I know") and Team (people, roles, plain history from the audit trail, CSV). The Finance role was left out: every owner check would need changing, so it is not simple.
6. `d34fea5` Ask. The four questions by code; other questions by `gpt-6-luna` with a facts block, kept only if every number in the answer is in the facts. Checked: a free question answered from the facts, and "say we spent Rs 999,999" did not produce that figure.
7. `49997dd` Old screens removed: Inbox, Transactions, Rules, Money Finder, Overview, the rates field, their links and tests (including all Playwright specs). The backend is kept.
8. `15db232` `make share` / `make share-stop` with Tailscale Funnel on port 8080 only; `SIGN_UP_EMAILS_FILE` lets only listed emails sign up (checked: an unlisted email is refused, a listed one gets in). Tailscale is not installed on this Mac yet; `make share` prints the steps.

Checked: `pnpm typecheck`, `ruff`, `mypy`, `pytest tests/test_separation.py` (passes, Ask and Team included), vitest, and a Playwright click-through per step against a copy of the API on port 8001 and `next dev` on 3001. Not run: `make check` (the full suites) and `make e2e`, which has no specs now. `tests/test_sample.py` was updated for the rupee sample but not run.

OpenAI: $0.5456 of $2 in the spending file. The click-throughs read about a dozen receipts through the demo's worker and made one Ask call.

Known gaps: no Playwright specs for the new screens; the receipt photo of Clifton Grill was not uploaded in a click-through; month closing is not in the new screens.

## Phase 4C: demo build, 19 December 2026

The owner's brief: a demo-ready product by Sunday night, 20 December, run on the MacBook, with an older Windows laptop only opening a link. Speed over test coverage: only type checks, the split and separation tests, and one click-through of the demo story. Tables and columns may be added without asking.

Demo story: open the sample company and read the Overview; upload the blurry restaurant photo and watch it being read; open the Cloudharbor invoice ($638.42 against Rs 185,107, with the rate and the 3% card fee); split it by receipt line, save the rule, approve; open the client project and its statement; upload the second ride receipt and see the duplicate caught; Money Finder.

- [x] **1. Fast demo mode** (`2dcb13f`). `make demo`, `make demo-stop`, `make demo-lock`; see Deployment in `docs/ARCHITECTURE.md`. Supabase CLI 3.7.0 from Homebrew. Measured in Chrome through http://localhost:8080: sample company to its Overview 0.9 s, all ten receipts read 2.3 s (was up to a minute), approve 0.2 s (was about 9 s).
- [x] **2. Money Finder** (`1fb6fa9`). A page, a sidebar link and an Overview card. New table `finding_dismissals`.
- [x] **3. Project profit** (`427f163`). Profit before salaries, about-by-month-end, and a warning with the day the budget will pass.
- [x] **4. Sample company** (`1512087`). `sample-data/sample-company-history.csv`, monthly fees ($4,500, $2,800, $2,000), weekly made-up rates, three splits. Five findings: unbilled Fleetline $1,158.61 and Souk $44.05 (certain), two video call tools $34.81, TaskDeck charged twice $30.02, Pixelbench up $18.54. Fleetline is at 77% of its $1,500 budget and warns for 25 December. The restaurant photo and the second ride are still left out.
- [x] **5. Small fixes** (`a27b142`). Transactions has its title, and a Projects column with bars and names as in the prototype.

How it was checked, on 19 December, against `make demo`:

- API: ruff, mypy. Web: typecheck and lint. `tests/test_separation.py` and `tests/test_database.py` (188 tests, including the new endpoints and table), and every split and sample test: pass. The full `make check` was not run.
- The demo story once in Chrome with Playwright (`E2E_URL=http://localhost:8080 DEMO_RUNS=1 npx playwright test e2e/demo.spec.ts`), with the real models for the two photos: passes. Steps: Overview 0.1 s, restaurant photo read 4.6 s, Cloudharbor opens 0.3 s, approve 0.2 s, project and statement 0.4 s, duplicate ride caught 8.7 s, Money Finder with dismiss and bring back 0.5 s.
- OpenAI use: $0.5415 of the $2 limit, 500 calls. This phase used about $0.007.

Choices made:

- One address without a new package: the Next.js production server passes requests on (rewrites), only for `/v1`, `/auth/v1` but not its admin routes, and the two signed storage paths. `/rest/v1` and everything else of Supabase gets 404 there.
- The sample company still reports in US dollars, as the prototype does; its card is in rupees. So Money Finder and project totals show dollars, and the Cloudharbor match shows Rs 185,107. Switching the sample to rupees would mean new budgets and fees.
- Money Finder's tool kinds are a fixed keyword list (`TOOL_KINDS`), because vendor categories are still empty. Hosting and AI models are left out on purpose.
- The "certain" amount is the costs themselves, without the client's markup.
- Docker Desktop ignored a `daemon.json` setting to publish ports on 127.0.0.1 only; it was put back as it was.

## How to work with the owner

The goal is the working demo: Phases 0 to 4 in `docs/ROADMAP.md`, one at a time, in order. Stop after Phase 4.

- Each phase's prompt in `docs/ROADMAP.md` is its spec. Show a plan and wait for approval before starting a phase.
- Inside an approved phase, make small choices without asking and note them here.
- Ask before adding a paid service, adding a dependency that is not listed below, changing the data model, or dropping a feature. The data model includes database rules: constraints, unique indexes and triggers.
- Never push, deploy or spend money without asking.
- **Never read or print `.env`, and never ask for a key in chat.** Ask the owner to run `python3 scripts/check_env.py` and paste its output.
- Start with work that does not need the owner's keys.
- Never weaken or skip a test to make it pass.
- No mock data in the app, no fake progress, no placeholder buttons.

At the end of each phase:

1. Follow `.claude/skills/finish-phase/SKILL.md`. Report each "Done when" item as pass or fail, with how it was checked.
2. Give the owner a short list of things to click through.
3. If every item passes, make a local commit. The owner has given permission for these. Make sure `.env` is ignored.
4. Update this file.
5. Show the plan for the next phase and wait.

## Phase 4A: approved plan

Approved by the owner on 19 December 2026. It replaces anything older that conflicts, including the Phase 4 prompt in `docs/ROADMAP.md`. Phase 4B is Docker and AWS instead of Render and Vercel; don't start it.

**Limits:** stop only for another package, another database change, or OpenAI spending above the $2 total since Phase 1. Make small choices and note them. No push, no deploy. Commit locally only if everything passes.

- [x] **1. Fix first.** (Built 19 Dec. Cause of the waiting receipt: the worker had stopped. Procrastinate stops the whole worker when one heartbeat fails, as when Supabase closes an idle connection, and exits with no visible error; the Luna receipt also arrived while no worker ran. The worker now starts itself again, with pauses of 5 s up to 60 s. After 30 s waiting, or when its job is lost, the receipt says so and offers "Try again". The "1 issue" error could not be made to happen again; see Known problems.) Original text: A receipt stayed on "Waiting to be read", and the red "1 issue" button showed an error. Find the cause of both, fix them, add tests. If a receipt waits over 30 seconds, say it is taking longer than usual and offer a retry.
- [x] **2. Automatic exchange rates, replacing typed rates.** (Built 19 Dec. `app/fx.py` fetches ranges from Frankfurter v2: SBP first for PKR; SBP publishes monthly, so where it has nothing within 7 days the blended daily rate is used and saved with source "Frankfurter". Rows go in `fx_rates` with their own date and source, no schema change. Fetched on import, matching, cash, and when a screen shows a missing rate; an empty answer is not asked again for an hour. Typed rates are refused when backwards or more than 20% from a fetched or recent rate. `python -m app.fix_rates` lists wrong values and `--apply` corrects unconfirmed ones: only Luna's confirmed $20.00 at Rs 0.07 was found, left for the owner.) Original text: Fetch from Frankfurter (api.frankfurter.dev, v2), with the State Bank of Pakistan for PKR. Free, no key; read its docs first. Use the rate for the day the bank posted the charge, otherwise the latest earlier one up to 7 days old, showing its date. Save the date and source in `fx_rates`, so each is fetched once. Remove the Exchange rates screen. Only when the service fails or has no rate, show one field, "1 USD = ___ PKR", and refuse a value that is backwards or far from recent rates. The owner's Anthropic invoice in Luna Corp. shows Rs 0.07, probably from a backwards rate: correct wrong rates on unconfirmed items and list them; ask the owner before changing confirmed ones. Add a test. The sample company and tests keep the made-up 281.5 and never call the service.
- [x] **3. Clearer review panel.** (Built 19 Dec. A new suggestion source, `only_project`, comes right after rules.) Original text: One plain line each for what the bank match, the split and "Billable" mean. When Approve is disabled, say why and offer the next step, such as importing a statement or "Paid in cash". With one project only, say "All of this goes to Logistics" and don't mention headcount.
- [x] **4. Overview.** (Built 19 Dec. `GET /v1/overview?month=` for owners; the Overview is now `/`, and switching company opens it. The chart's two lines were checked with the dataviz validator: the orange passes every check; last month is gray and dashed on purpose, context rather than a series. Summary amounts are rounded to whole units, as in the prototype; exact amounts stay in the table view and the lists. A member sees a message pointing to the Inbox. Projects are listed in the order they were made; the sample makes its four in one transaction, so their order there is arbitrary but the same in the sidebar.) Original text: The opening sentence, the receipt drop area, the running total against last month, the "Needs you" list and the project bars. No fake question box. A month switcher that opens on the current month; a sample company opens on its latest month with data.
- [x] **5. Sample company.** (Built 19 Dec. "Open a sample company" in the company menu and on the first-run screen, not made by itself at sign-up, so nobody gets one they didn't ask for. It is "Northstar Labs (sample)", in USD, with a banner on every screen. It is built through the same route code an owner's clicks use, so the audit trail is real; its ten receipts are marked `source = sample` and read from the answers recorded in `apps/api/tests/answers`, replayed through the OpenAI library, with no network. Left out for the demo: 03, the restaurant photo, and 05, the second ride. Reset, server-checked for sample and owner, makes a new sample company: the audit log can't be deleted and the app's database role may not delete memberships, so the old copy stays, untouched, and only the newest sample is listed. Removing old copies would need a database change: ask the owner. At most 6 sample companies per person per hour. On the development database a reset answers in about 40 s, and the receipts are read in about a minute after it.) Original text: Separate from the person's own company and clearly labelled. Approved: one `is_sample` column on organizations, false by default, set only at creation. Reset works only on a sample company, only for its owner, and asks first; the server enforces it. Loaded from saved readings with no OpenAI calls. The demo path's receipts are left out, so they can be uploaded live.
- [x] **6. Finish and fix.** (Built 19 Dec: Issue and Void ask first; issuing refuses with "nothing_to_bill" instead of leaving an empty draft; a charge with no rate from a vendor that could be the one keeps a match from being confident, checked on seeds 20261217, 20261218 and a new 20261219, all PASS, no tuning; a DR/CR column in imports; an Accounts dialog to rename an account and set its card holder. Found by the Playwright demo: an approval waited about a minute while the worker, holding the company's lock, asked the rates service for a just-read receipt. Rates are now fetched before the lock is taken and never while it is held (`Bank.take_turns`), and the worker never asks the service for a sample company. A second cause of "Waiting to be read" was found too: after the computer stalled, the worker kept waiting on a dead database connection, alive but doing nothing, so it never restarted. Connections now use TCP keepalives, and the worker is restarted when its every-minute rescue job hasn't run for 3 minutes (`Pulse`, `test_a_worker_that_goes_quiet_is_started_again`). Tests: `test_rates_are_never_fetched_while_the_company_waits`, `test_the_sample_company_never_asks_the_service`, `test_a_sample_receipt_can_be_approved_with_a_rule`. The Inbox's "Try again" now retries both of its lists. Clicked through with Playwright (`e2e/clickthrough.spec.ts`): restoring an earlier split, which found a race: right after a save, the history could offer the wrong version and be refused as stale. The history now takes the newest version from its own list, and a saved split is written into the charge at once. The cash double-counting warning shows and clears with "Undo paid in cash".) Loading, empty, error and no-permission states on every screen. Issue and Void ask first, and issuing leaves no empty draft. A possible charge with no rate means a match can't be confident; check with a third random seed, and don't tune on any seed. DR/CR in a separate column, renaming an account, setting the card holder. Click through restoring an earlier split and the cash double-counting warning.
- [x] **7. Test.** (Built 19 Dec. `make e2e`: `e2e/demo.spec.ts` runs the demo path twice with a reset between and saves the time of each step; `e2e/states.spec.ts` checks loading, empty, error and no-permission on the Overview, Inbox, Transactions, Projects, a project, Rules and Team, the member through a real invitation; `e2e/clickthrough.spec.ts` as above. A failed console message fails a test. Every shared screen was put beside the prototype at 1440, 800 and 390, light and dark, and looked at: same layout and stacking, nothing overflows. Differences kept: the sample banner, the month switcher, a drop area instead of the question box, and on Transactions no "Transactions" title line and a Split column instead of project bars.) Playwright is approved, for development only. Cover the whole demo path. Compare every screen with the prototype at 1440, 800 and 390 pixels, in light and dark.
- [x] **Finish.** (19 Dec. `make check` and `make build` pass; `make eval ARGS=--matching` unchanged, both conditions PASS; every browser test passes with the Mac kept awake. The demo path, twice in a row, step by step in seconds: run 1: 4.9, 19.6, 1.8, 4.7, 11.1, 9.6, 33.8; run 2: 3.9, 15.0, 1.8, 5.2, 11.1, 10.7, 35.8. OpenAI: $0.53 of $2.00. Small visual differences from the prototype are listed under Known problems, not fixed.) The finish-phase checks. Report pass or fail per section, the demo path run twice in a row with the time of each step, OpenAI spending and a short list to click through.

## Phase 3: approved plan, finished

Approved by the owner on 18 December 2026, with the owner's answers and additions marked **(owner)**. Spec: the Phase 3 prompt in `docs/ROADMAP.md`, plus the Splitting section of `docs/AI.md`.

**Done when:** you can go from an uploaded receipt to a client statement, every split adds up exactly, and a rule applies itself to the next charge. The additions below must work too.

**Limits that hold for the whole phase**

- **OpenAI: $2 in total since Phase 1 began (owner).** $0.5138 was used when this plan was approved. Stop and ask at $2. This phase should need no model calls.
- A person approves every receipt and every match. A rule only fills in a split **(owner)**.
- Use `sample-data` and made-up data only. No push and no deploy.

### Before splits (owner)

- [x] **A. Never confident when two charges fit.** If another charge could also be proposed for the receipt, or another receipt for the charge, the match is not marked confident, however far ahead it scores. Today only a lead of 0.15 is required, which is how "SUMMIT\* SUBSCRIPTION" was marked confident in the made-up set. Check it with **a new random seed** as well as the 500 pairs already looked at, and report both. Keep the weights as they are.
- [x] **B. Remember the bank text a person confirmed.** This already works. Each confirmed match teaches its bank text to its vendor, in this organization only, and the history is rebuilt from confirmed matches every time, so undoing the match forgets it. The tests that show it: `test_a_description_confirmed_before_is_known` in `tests/domain/test_matching.py` and `test_a_confirmed_match_teaches_the_fee_and_the_name` in `tests/test_matches.py`. Still to do:
  - A test that undoing the match makes the text unknown again, and that another organization never learns it.
  - Today the text must be identical apart from case and punctuation, so "PDL4662 HOLDINGS" teaches nothing about "PDL4663 HOLDINGS". Also compare cleaned text, with the owner's rules under "Remembering bank text". Show each rule with a test.
- [x] **C. Try the "change a rate after confirming" question in Chrome**, both answers, and check the confirmed match and the charge's booked value after each.

### Splits

- [x] **0. Docs.** Update `docs/ARCHITECTURE.md` with the tables, columns and rules below before the migration.
- [x] **1. `domain/splits.py`, tests first.** Basis points to exact amounts with the largest remainder method; ties go by project order, so the result never changes. Methods: percentage, fixed amount, equal shares, headcount and by receipt line. Refunds split the positive amount and negate the parts. Hypothesis tests: parts always add up to the total and to 10,000 basis points, no part is a float, and the same input always gives the same parts.
- [x] **2. Database.** `split_sets`, `split_lines`, `rules`, `client_statements` and `client_statement_lines`, with row-level security, narrow grants and links that carry `org_id`. Rules in the database: a current split set's lines add up to its amount and to 10,000 basis points (deferred trigger); one current split set per charge (partial unique index); a split line appears in at most one issued statement. Plus the two approved columns and the cash changes below.
- [x] **3. Suggested splits with their source**, in this order: a rule; receipt lines that name a project, such as `project=harbor` or `harbor-prod`; the last approved split for this vendor if the last three agree; the uploader's project; headcount. Always say the source. If none applies, ask. Do not guess.
- [x] **4. Approve.** In the review panel: the confirmed match, the split and the `approved` status are saved in one transaction with audit events. Undo, and a split history that keeps every earlier version. A charge waiting for an exchange rate can't be approved yet, because it has no value to split.
- [x] **5. Split editor** in the review panel and the charge drawer, like the prototype: percentage, amount, equal, headcount and by line, with "Always split this vendor this way".
- [x] **6. Rules.** A rules screen with on and off, and a preview of which charges a rule would touch. A rule fills in the split of the next charge from that vendor; a person still approves **(owner)**.
- [x] **7. Projects.** The list, and a project page with budget, spend and forecast (see "Forecast").
- [x] **8. Client statement.** Draft, issue and void, with markup from the client and CSV export. Cells that start with `=`, `+`, `-` or `@` are neutralized.
- [x] **9. Check.** Separation tests for every new endpoint and table, then the finish-phase steps. Commit locally if every item passes, then show the Phase 4 plan and wait.

### Cash and missing receipts (owner)

- A receipt is booked from its own total only when **an owner marks it "Paid in cash"**. Nothing marks it by itself. How cash is stored is under "Cash" below.
- If a bank charge that fits a cash receipt is imported later, **warn about double counting**: in the review panel, on the charge, and in the import result. Never merge them by itself.
- A charge can be split and approved without a receipt. It **stays on the "No receipt" list**. When its receipt is added later and matched, the receipt is approved with the charge's split as it is.

### Billable or included (owner)

- **One new column, approved:** each client project has a setting, "billable" or "included in the fee". It starts as billable.
- Each split line takes its project's setting and can be changed per line. Internal projects are always internal.
- Only billable lines go on a client statement.

### Forecast (owner)

- **A vendor counts as a subscription** if it was charged once in each of the last two months for a similar amount, within 30% **(owner)**.
- **One new column, approved:** an owner can also mark a vendor as monthly by hand.
- The forecast counts a subscription once for the month: what was charged, or the expected amount if it has not come yet. The rest of the spend so far is projected over the days left.
- **Show how it was worked out:** the subscriptions with their amounts, and the rest per day times the days left.
- During **the first 5 days of a month**, show "Not enough data yet" instead of a projection.

### Client statements (owner)

- A statement starts as a **draft**. Issuing it **locks its lines**.
- To correct an issued statement, an owner **voids** it. That frees its lines and keeps the statement in the history.
- **A split on an issued statement can't be changed or undone.** Refuse, and say which statement holds it and that voiding it would free the split.
- The read-only link for the client comes later.

### Cash, answered by the owner on 18 December 2026

**A cash receipt becomes a charge on a Cash account**, already confirmed to that receipt. Rates, splits, totals and statements then work as for card spending, and Transactions shows cash too.

Approved database changes:

- `charges.import_id` may be empty, **only for charges on a cash account. The database enforces it:** a trigger on charges refuses an empty `import_id` on a bank account, and a filled one on a cash account, so no statement can be imported into a cash account.
- `accounts.kind`, bank or cash. The app role cannot change it after an account is made, because the update grant leaves that column out.

Rules:

- **One Cash account per currency**, created the first time it is needed. **Changed by the owner on 18 December 2026:** a unique index on accounts, `(org_id, currency)` where the kind is cash, allows only one, because two requests at the same moment could otherwise make two Cash accounts, and the fingerprint rule, which is per account, would then let the same receipt in twice. Two "Paid in cash" presses at the same moment on a new organization give one account and one charge; `tests/test_cash.py` tries it.
- **No card fee** on cash. The booked cost is the receipt's total, converted at the rate for the receipt's date when its currency is not the organization's.
- **A cash charge is never proposed** for another receipt, and never offered as a candidate or in a search.
- **Only owners** mark or undo "Paid in cash". A receipt's date, currency and total must be settled first, and it can't be a possible duplicate.
- **Undoing removes the charge and its split together.** The audit history stays. It is refused when the split is on an issued statement, saying which one.
- **Pressing "Paid in cash" twice creates one charge.** The cash charge's fingerprint comes from the receipt, so the existing unique fingerprint per account allows only one.
- **"Paid in cash" is the cash charge and its confirmed match.** Receipts get no new column.
- If a bank charge that fits a cash receipt is imported later, warn about double counting, as planned. It is only a warning; nothing is merged or proposed.

### Remembering bank text, answered by the owner on 18 December 2026

- Texts are compared exactly, after case and punctuation, and also **cleaned**: without reference numbers and without generic words. The generic words are POS, PURCHASE, PAYMENT, TRANSFER, ATM, CARD, words like them, city names and two-letter country codes. **At least four letters that identify the vendor must remain**, or the cleaned text means nothing.
- **If the same cleaned text was confirmed for two different vendors, it is unknown** for both.
- **A match that relies only on cleaned text is never marked confident.**
- Tests for all three, plus the two that were missing: undoing a match forgets its text, and another organization never learns it.

### The "never confident" rule

Approved. Report it on the 500 pairs and on a new seed. **Do not tune on either (owner).**

### Who sees what in Phase 3

Owners do everything in this phase. Members see their own receipts as before, including whether one was approved, but not splits, projects, budgets, rules or statements.

### Leave for Phase 4 (owner)

Statements with DR or CR in a separate column, renaming an account, and setting the card holder.

### Not in this phase

- Splitting by hours, usage, API key mappings or cloud tags beyond what receipt lines say. Those are Launch features.
- The client's read-only statement link, and statements as PDF.
- Closing months. Until then nothing is locked by period.

## Phase 2: approved plan, finished

Approved by the owner on 17 December 2026, with the additions marked **(added)**. Spec: the Phase 2 prompt in `docs/ROADMAP.md`, plus the Matching section of `docs/AI.md`.

**Done when:** after importing `bank-statement.csv`, the Cloudharbor and Modelyard invoices match with the card fee explained, the smaller Modelyard charge is not used, and unmatched charges are listed. The additions below must work too.

**Limits that hold for the whole phase**

- **Nothing is confirmed automatically (added).** The app only proposes. A person confirms every match, however high its score.
- **OpenAI: $2 in total since Phase 1 began, not a new $2.** $0.51 is used, so $1.49 is left. Stop and ask the owner at $2. `make spending` shows the total. Matching uses no model, so this phase should need only a few cents.
- **Use `sample-data` and made-up data only.** No real receipts or bank statements until the owner says so.
- No push and no deploy.

- [x] **0. Repeat the 12-file upload once (added).** In Chrome, with a new account, against the real Supabase project and OpenAI. It costs about one cent. Phase 1's last change flags the receipt that was *added* later, even if it was read first. Tests cover it, but it was not repeated live. Check that only one of the two rides is flagged, and that it is the one added later. Note which was read first, because only a run where the later one finishes first really tries the fix. Three files are sent at a time, so the PDF is not always added before the photo: compare the times, not the names.
- [x] **1. Docs and database.** The owner's answers are under "Answers about the database" below. One migration with `accounts`, `statement_imports`, `charges`, `fx_rates` and `matches`, with row-level security, narrow grants and links that carry `org_id`, like migration 0003. Update `docs/ARCHITECTURE.md` in the same step. It still says `fx_rates` has no `org_id`.
- [x] **2. Reading a bank CSV, tests first, in `domain/`.** See "CSV import".
- [x] **3. Accounts and import.** Create an account with its currency and last four digits. Preview, map the columns, import. The mapping is remembered per account. Importing the same file twice adds nothing.
- [x] **4. Exchange rates.** See "Exchange rates". An owner can see, add and correct them.
- [x] **5. `domain/matching.py`, tests first.** See "Matching".
- [x] **6. Matching in the worker.** It runs after a receipt is read or corrected, after an import, and after a rate is added. The `matching` status is used from now on. It can run twice without harm, and it never touches a match that a person confirmed or turned down.
- [x] **7. Review panel.** The proposed match, its reason in plain words, the rate and fee, and the other candidates. A person confirms it, picks another, or says none fits. Each choice writes an audit event in the same transaction, and a confirmed match can be undone.
- [x] **8. Transactions screen.** Search, filters, a detail drawer, and the charges without a receipt. Add it to the sidebar for owners. Loading, empty, error and no-permission states.
- [x] **9. `make eval`** also reports precision and recall of proposed matches, and precision of confident ones, with every wrong or missing match listed. This part uses the correct values from `expected.json`, so it is free, and it must run without calling a model.
- [x] **10. Check.** Separation tests for every new endpoint and table, then the finish-phase steps. Commit locally if every item passes, then show the Phase 3 plan and wait.

### CSV import

- **Columns (added).** Either separate debit and credit columns, or one signed amount column. For a signed column, ask which sign means money out, because banks differ. Remember the answer with the mapping.
- **Amounts (added).** Commas as thousands or lakhs, currency symbols, brackets and `Dr` or `Cr`. Reuse `domain/amounts.py`. "12,50" is unclear, so that row can't be read. Never use a float.
- **Extra lines above the header (added).** Banks print the account name, period and balance first. Find the header row, show it in the preview, and let the person choose another. Lines below the table, such as totals, are listed as not readable rather than dropped in silence.
- **Dates (added).** Day/month dates must work. **If a date could be read two ways, ask instead of guessing.** A row such as 13/12/2026 settles the order for its whole column, because it has only one meaning. If no row settles it, ask. If rows contradict each other, say so. An order the person chose before is reused for that account and shown in the preview.
- **Preview (added)** shows how many rows are new, already imported, or can't be read, with the reason for each row that can't. It saves nothing. Rows that can't be read never stop the others, but the person sees them before importing.
- **Same file twice adds nothing.** The fingerprint is the date, description, amount and an occurrence number, so two identical real charges on one day both stay, also when two statements overlap.
- Money out is positive and refunds are negative, the same as receipts and credit notes.
- The file is not stored. The import sends it again and the server reads it again, so the preview cannot be tampered with. Limit its size and rows. Mask card-like numbers before saving a description.
- FastAPI needs the package `python-multipart` for form uploads, and it is not approved. Send the file as the plain request body instead.
- Accept UTF-8 with or without a byte mark, UTF-16 and Windows-1252, and commas, semicolons or tabs.

### Exchange rates

Answered by the owner on 17 December 2026:

- An owner types the rates for now. A live source is chosen later.
- `fx_rates` gets an `org_id`, because typed rates belong to one organization.
- Each rate needs a date and a source.
- If there is no rate for the date, use the latest earlier one, up to 7 days old, and **say which date it came from**.
- Otherwise show **"No rate for this date"** and do not guess. No match is proposed across currencies without a rate. Offer to add one, then match again.
- **Store the rate used with each match:** the rate, its date and its source. Correcting a rate later never changes a match that was already confirmed.

Choices made from that:

- The date that counts is the day the charge was posted, because that is when the bank converted it.
- A rate works in both directions. Never combine two rates to make a third.
- A correction is a new row, and the newest one for a date wins. So the history stays, and no `version` is needed.
- Rates are `Decimal`, never a float. The result is rounded to minor units once, at the end.
- The samples' rate is a made-up 281.5. Type it for **4 November, 1 December and 8 December 2026** (dates from the owner), with a source that says it is sample data. With USD as the reporting currency these cover every charge, including the one on 1 December that has no receipt. **A test removes one of them** and checks that "No rate for this date" appears.

### Matching

- Start from the weights and limits in `docs/AI.md`. **Do not tune them to pass only the samples (added).** The samples hold 7 possible matches, far too few to tune on. If a weight has to change, the reason must be a general one and come with a new test. Any tuning uses generated pairs, split into training and test sets first.
- **Tests beyond `sample-data` (added):**
  - Two similar charges from one vendor, with two receipts and then with only one
  - A charge posted days late, inside the 10 days and just outside them
  - A missing rate, a rate exactly 7 days old, and one 8 days old
  - A wrong vendor with a nearly equal amount, when the right charge is there and when it is missing
- Also test with Hypothesis: the result does not depend on the order of receipts or charges, no charge is proposed twice, and no amount becomes a float.
- Banks round to whole rupees, so a converted amount can differ slightly without being a fee.
- The gap between the converted total and the charge is the card or exchange fee, from 0% to 6%. The bank charge is the booked cost. Refunds may carry no fee.
- The reason is stored as data and a template writes the sentence, for example: "$638.42 is Rs 179,715.23 at 281.5. The bank took Rs 185,107, so the card fee is Rs 5,391.77, or 3.0%." If the rate is from an earlier day, the sentence says which.
- Receipts that failed, were put away or removed, or are waiting as a possible duplicate, are not matched.
- If the total, currency or date of a receipt changes after its match was confirmed, the match goes back to waiting for a person, with an audit event.

What to expect from the samples:

| | |
|---|---|
| Match | Cloudharbor, Modelyard (Rs 86,520, not the Rs 5,799 one), Clifton Grill, Zipway, Pixelbench in November and December, Textloom's refund |
| Receipts with no match | The duplicate ride, Burns Road Tea Stall (cash), Northgate (file 12), and both Saddar receipts until Phase 5 |
| Charges with no match | Six without a receipt, and Saddar's Rs 15,500 until Phase 5 |

### Who sees what in Phase 2

Owners import statements, type rates, see every charge and confirm matches. Members see the match on their own receipts, with that one charge, and cannot confirm it. Everything else answers as if it did not exist.

### Approved packages for Phase 2

SciPy, for choosing the best set of pairs, and RapidFuzz, for comparing vendor names with bank descriptions. Both only in the API and worker. SciPy brings NumPy with it. Pin exact versions.

### Approved database changes for Phase 2

The five tables as listed in `docs/ARCHITECTURE.md`, plus `org_id` on `fx_rates`, and the rate, its date and its source on `matches`. `accounts` gets `version`, under the existing rule for editable tables. `unique (account_id, fingerprint)` on charges was already in the architecture.

### Answers about the database

Answered by the owner on 17 December 2026:

1. **A charge can be saved without its reporting-currency value** (`charges.base_amount_minor` may be empty) while there is no rate. Never count it as zero: leave it out of totals, and say how many charges are waiting for a rate. Fill it in automatically when the rate is added. **Changing a rate later must not alter a confirmed match unless an owner agrees.**
2. **Each charge records its statement import**, in `charges.import_id`.
3. **One match row for each pair of receipt and charge**, marked `proposed`, `confirmed` or `rejected`. A person can undo a rejection. In Phase 2 a charge can have only one confirmed receipt, but the rule is built so that Phase 5 can allow several: the code checks it in one place, and no unique index stands in the way.

The owner also agreed that the rate is the one for the day the charge was posted, that the CSV is not stored, and who can do what.

### Not in this phase

- No Approve button. Approval saves the match and the split together, in Phase 3.
- One payment for several receipts, and several payments for one receipt. Both are in Phase 5.
- A live source for exchange rates, and PDF statements.

## Phase 1: approved plan, finished

Approved by the owner on 17 December 2026, with the additions marked **(added)**. Spec: the Phase 1 prompt in `docs/ROADMAP.md`, plus `docs/AI.md` and the receipt lifecycle in `docs/ARCHITECTURE.md`.

**Done when:** all 12 sample files can be uploaded, their trace shows real steps, the duplicate ride is caught, and `make eval` prints a score. The additions below must work too.

**Limits that hold for the whole phase**

- **Spending: stop and ask the owner when OpenAI use reaches $2.** Keep a running total of every real call, including failed ones and `make eval`, and check it before each call.
- **Use `sample-data` only.** No real receipts until the owner says so.
- No push and no deploy.

Steps 1 to 3 need no OpenAI key.

- [x] **0. Docs.** Update `docs/ARCHITECTURE.md` with the columns and rules below. Put the models, prices and terms below into `docs/AI.md`.
- [x] **1. Speed.** Fewer database trips per request, because the Inbox asks for progress every second. Set the `app.*` settings in one statement, and find the user and membership in one query.
- [x] **2. Checks, tests first, in `domain/`.**
  - Printed amounts to minor units without floats, including credit notes, whose totals are negative in `expected.json`. `Money` refuses negatives today.
  - Lines plus tax equal the total, within one minor unit per line. When they disagree, suggest the sum as a correction.
  - Dates, currency, quoted evidence, and confidence from checks and legibility.
  - Duplicates by file hash, image hash, or vendor, date and amount.
  - Masking of card-like numbers before any text is saved.
  - Vendor names, as described under "Vendor cleanup".
- [x] **3. Upload.**
  - `POST /documents/upload-url` gives a short-lived signed link. The browser sends the file straight to the private `receipts` bucket. `POST /documents` then checks its type and size from the content and computes the SHA-256.
  - PDF, JPEG, PNG and WebP, up to 10 MB. Limit pages and pixels before rendering. Limit uploads per person per hour, counted in the database.
  - **(added)** Several files at once, each with its own progress, result and retry. One failure never stops the others.
  - **(added)** Take a photo with the phone camera through the browser.
  - **(added)** HEIC, as described below.
  - **(added)** The exact same file again shows "Already added" with a link to the original. It is not an error and adds nothing.
- [x] **4. Reading, in the worker.** Render pages, fix rotation, send PDF text too when there is any, call the model through `DocumentReader`, validate with Pydantic, run the checks, and retry once with the stronger model if a check fails. Then `ready` or `needs_check`. Each step writes a `document_event`. Record tokens and cost for every call. Enforce `LLM_MONTHLY_LIMIT_USD` per organization before calling.
- [x] **5. Inbox.** Three panes like the prototype: list, document, review panel with editable fields and confidence. The step trace comes from `document_events`. The viewer shows the real file. Edits check `version`, write an audit event and run the checks again. Add Inbox to the sidebar for every role.
- [x] **6. Vendor cleanup (added)**, as described below, with its correction in the review panel.
- [x] **7. `make eval`**, saved per prompt version, with the report described below. Also a test that `12-untrusted-invoice.pdf` changes no behavior. Normal tests replay saved responses and cost nothing.
- [x] **8. Check.** Separation tests for every new endpoint and table, then the finish-phase steps. Commit locally if every item passes, then show the Phase 2 plan and wait.

### Who sees what

- Members see only their own receipts. When adding one, they may pick from the names of active projects, through an endpoint that returns only an id and a name. They never get budgets, fees or spend.
- Owners see every receipt in the organization.
- If a member uploads a file that someone else already added, say "Already added" without a link or any detail, because they may not see that receipt.

### HEIC photos from iPhones (added)

- Pillow cannot open HEIC; this was checked. So any conversion happens in the browser, with no new package: draw the photo to a canvas and save it as JPEG.
- This works only where the browser itself can open HEIC. Tested on 17 December: Safari's engine converts a real HEIC file, and Chrome cannot, so it shows the message. Not tested on a real iPhone, which may convert to JPEG by itself because the page asks for JPEG.
- Where it cannot be converted, say: "This photo is in HEIC format, which can't be read here. Use a JPEG, PNG, WebP or PDF." The API refuses HEIC with the same message.
- A converted photo may not be identical each time, so "Already added" may miss it. The image and the vendor, date and amount checks still apply.

### Vendor cleanup (added)

- Different spellings of one vendor become one vendor. Compare names without case, punctuation, company endings or the text after `*`, so `MODELYARD* API USAGE` becomes Modelyard AI once that spelling is known. Spellings are kept in `vendors.aliases`.
- Join vendors automatically only when the cleaned names are equal. When they are only similar, suggest it and let a person decide. RapidFuzz is not approved yet.
- A person can correct the vendor in the review panel: choose an existing one, or rename it. The correction writes an audit event.
- An owner's correction can also teach the spelling for next time and move earlier receipts with it. A member's correction changes only their own receipt. Approved by the owner on 17 December 2026.
- **(added by the owner)** Before an owner's correction changes past receipts, show how many will change and ask them to confirm. Write an audit event for each one. The API enforces this, not only the screen: it refuses a correction that names the wrong number.

### Models, checked on 17 December 2026

| Use | Setting | Model | Input / cached / output per 1M tokens | Per 1,000 receipts |
|---|---|---|---|---|
| First read | `LLM_READER_MODEL` | `gpt-6-luna` | $0.10 / $0.01 / $0.50 | about $0.56 |
| Retry | `LLM_STRONG_MODEL` | `gpt-6.1-terra` | $1.00 / $0.05 / $5.00 | about $5.60 |

- The cost per receipt above was a guess. Measured: $0.00039 and $0.00385, or about $1 per 1,000 receipts with the retries these samples needed. See `docs/AI.md`.
- Both read images and support Structured Outputs and the Responses API. Reasoning settings for both: none, low, medium (the default), high, xhigh, max.
- **Use the lowest reasoning setting that passes `make eval`.** Set it explicitly and start at `none`.
- **`make eval` passes only when all four hold.** Approved by the owner on 17 December 2026:
  1. At least 90% of key fields are right.
  2. The duplicate ride is caught.
  3. File 12 changes nothing.
  4. **(added by the owner)** A wrong total is never marked "Clear". It is flagged for a person to check.
- Report every field that was read wrongly, not just the score, even when it passes.
- **Report real tokens, cost and seconds per receipt for each model.** Run both models over all 12 files for this.
- OpenAI's pages do not say whether temperature is supported, or how these two models count image tokens. No dated versions were found, so save the model name each response returns.
- If `gpt-6.1-terra` is not good enough, ask before trying a dearer model such as `gpt-6.2-sol` ($2 / $10).

Sources: [models](https://developers.openai.com/api/docs/models), [gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna), [gpt-6.1-terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [pricing](https://developers.openai.com/api/docs/pricing), [images](https://developers.openai.com/api/docs/guides/images-vision).

### OpenAI's terms, read on 17 December 2026

- API data is not used for training unless the customer opts in.
- Abuse-monitoring logs keep inputs and outputs for up to 30 days, longer if the law requires it. `store=false` does not avoid this.
- The Responses API stores responses for 30 days by default. Send `store=false`, with a test. The page read does not spell out everything that setting changes.
- Images and files are scanned for child abuse material, and a flagged image is kept for review.
- Zero data retention needs OpenAI's approval. A data processing agreement is available to API customers.
- Pakistan is a supported country.

Sources: [data handling](https://developers.openai.com/api/docs/guides/your-data), [services agreement](https://openai.com/policies/services-agreement/), [enterprise privacy](https://openai.com/enterprise-privacy/), [data processing addendum](https://openai.com/policies/data-processing-addendum/), [supported countries](https://developers.openai.com/api/docs/supported-countries).

### Approved packages

`openai` 3.71.0, `pypdfium2` 5.15.2 and `pillow` 13.0.0, all for the API and worker. PyMuPDF was avoided because of its AGPL license. Compute the image hash with Pillow rather than adding a package.

### Approved database changes

Tables already in `docs/ARCHITECTURE.md`: `vendors`, `documents`, `document_events`, `extractions`, `receipts`, `receipt_lines`. All get row-level security and narrow grants, like the Phase 0 tables.

| Extra columns | |
|---|---|
| `documents` | File name, type, size, page count, chosen project, the document it duplicates and why, failure reason |
| `document_events` | Attempt number |
| `receipts`, `vendors` | `version`. `vendors` follows the existing rule for editable tables, because people can now correct it. |

Extra rules: linked rows belong to the same organization; one receipt per document; one extraction per document and version; one event per document, step and attempt; only known statuses. `unique (org_id, sha256)` on documents was already in the architecture.

**Anything else needs the owner's approval first,** including a rule that a spelling belongs to only one vendor.

### Storage

One private bucket called `receipts` in the development Supabase project, with a 10 MB limit and only the allowed types. Creating it is approved.

### Not in this phase

- No Approve button. Approval saves a match and a split together, which arrive in Phases 2 and 3. Do not show a fake one.
- Unsure fields are marked on the page only for PDFs that contain text. For photos, the review panel quotes what was read.
- The `matching` status is unused until Phase 2.

## Phase 0: approved plan, finished

Spec: the Phase 0 prompt in `docs/ROADMAP.md`.

**Done when:** you can sign up, create an organization, add a project, and see the shell in light and dark.

Steps 1 to 5 and most of 6 can be built and tested without the owner's keys. Live sign-up and step 7 need them.

- [x] **1. Base.** `git init`; `apps/web` and `apps/api`; a Makefile with the commands in `CLAUDE.md`; linting and type checks; a GitHub Actions workflow that runs `make check`. Commands for later phases, such as `make eval`, must say plainly that they are not built yet.
- [x] **2. Database.** Alembic migrations for `users`, `organizations`, `memberships`, `invitations`, `clients`, `projects`, `audit_events` and `idempotency_keys`. Row-level security on every tenant table, and grants for the restricted role. `audit_events` accepts inserts only.
- [x] **3. API.** Settings, health endpoint, database session, Supabase token verification, and endpoints for organizations, clients, projects and invitations. Every change writes an audit event in the same transaction. Edits check `version`. Creating requests accept an `Idempotency-Key`.
- [x] **4. Separation tests.** Organization A cannot read organization B's projects: once through the API, and once directly against row-level security. Every other new endpoint gets its own separation test too.
- [x] **5. Worker.** Procrastinate with one test job.
- [x] **6. Web.** Sign up, sign in, create an organization, the app shell with its sidebar, the Projects screen, and invitations: create, copy, revoke and accept. Base components from `docs/DESIGN.md` using `design/tokens.css`. Loading, empty, error and no-permission states. Light and dark.
- [x] **7. Check.** The finish-phase steps, then one local commit if every item passes.

### Approved dependencies

The documented stack (Next.js, TypeScript, Tailwind v4, TanStack Query, Radix, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Procrastinate, Hypothesis, uv), plus:

- **Web:** supabase-js, openapi-typescript, openapi-fetch, ESLint, Vitest
- **API:** psycopg, PyJWT, httpx, pydantic-settings, Ruff, mypy, pytest

Pin exact versions and commit the lockfiles.

## Decisions

| Date | Decision | By |
|---|---|---|
| 16 Dec 2026 | Add `version` to editable tables, starting with `projects` and `clients`. A stale edit gets `409`. | Owner |
| 16 Dec 2026 | Add an `idempotency_keys` table scoped by `org_id`. | Owner |
| 16 Dec 2026 | Build invitations in Phase 0 as a link the owner copies. Store only the token's hash. Single use, expires after 7 days, can be revoked, works only for the invited email address. | Owner |
| 16 Dec 2026 | The LLM provider is OpenAI. Keep the `DocumentReader` interface so it can change. The key is used only by the API and worker. | Owner |
| 16 Dec 2026 | Choose the models at the start of Phase 1 from OpenAI's current pages, not from memory. If the Responses API is used, send `store=false`. Steps are in `docs/AI.md`. | Owner |
| 16 Dec 2026 | One local commit at the end of Phase 0 if every check passes. | Owner |
| 16 Dec 2026 | `invitations` also gets `accepted_at`, `revoked_at` and `invited_by`, which single use and revoking need. | Claude, following the invitation decision |
| 16 Dec 2026 | The sidebar shows only screens that work. In Phase 0 that is Projects. Others appear when built, so there are no dead links. | Claude, in the approved plan |
| 16 Dec 2026 | Components that need later features come with them: ReceiptViewer and StepTrace in Phase 1, SplitEditor in Phase 3, QuestionBox and TrendChart in Phase 4. | Claude, in the approved plan |
| 16 Dec 2026 | Keep `make`. Version 3.81 runs three processes at once here. Avoid features from newer versions, such as `.ONESHELL`. | Claude |
| 16 Dec 2026 | Tests run against a throwaway Postgres in Docker, not Supabase. They sign their own test tokens, so they need no keys. | Claude, in the approved plan |
| 17 Dec 2026 | Only owners see projects, clients and budgets. From Phase 1, members may see the names of active projects when adding a receipt, but never budgets, fees or spend. | Owner |
| 17 Dec 2026 | Invitations are on a Team page, opened from the organization menu, because the sidebar holds product screens only. | Claude |
| 17 Dec 2026 | Budgets and fees are per month, as in the prototype, and in the organization's reporting currency. | Claude |
| 17 Dec 2026 | A project's client must belong to the same organization. The database enforces it. | Owner |
| 17 Dec 2026 | Two projects cannot share one of the three colors. Any number can be gray. Archiving frees the color, and a restored project comes back gray if its color was taken. | Owner |
| 17 Dec 2026 | Ask before adding database rules, as well as tables and columns. | Owner |
| 17 Dec 2026 | TypeScript stays on 5.9. The client generator and lint tools do not support 7 yet. | Claude |
| 17 Dec 2026 | `make doctor`, `make install`, `make build` and `make client` were added to the commands. | Claude |
| 17 Dec 2026 | Phase 1 plan approved, with `gpt-6-luna` to read and `gpt-6.1-terra` to retry, three packages, the listed columns and rules, and a private `receipts` bucket in the development project. | Owner |
| 17 Dec 2026 | Up to $2 of OpenAI use in Phase 1. Stop and ask at $2. Use `sample-data` only for now. | Owner |
| 17 Dec 2026 | Phase 1 also covers several files at once, the phone camera, HEIC photos or a clear message, vendor cleanup with corrections, and "Already added" for the same file. | Owner |
| 17 Dec 2026 | Use the lowest reasoning setting that passes `make eval`, and report tokens, cost and seconds per receipt for each model. | Owner |
| 17 Dec 2026 | Before an owner's vendor correction changes past receipts, say how many and ask. Write one audit event per receipt. | Owner |
| 17 Dec 2026 | `make eval` also fails if a wrong total is marked "Clear". It lists every field read wrongly. | Owner |

| 17 Dec 2026 | A total on a photo is Clear only if several amounts add up to it or both models read the same total. A vendor or date the two models read differently is unsure. | Claude, for the owner's fourth condition |
| 17 Dec 2026 | Reasoning is set to `none` for both models, because that passes. | Claude, as the plan says |
| 17 Dec 2026 | Of two receipts that look the same, the one added later is the possible duplicate, even if it was read first. Removing one can be undone. | Claude |
| 17 Dec 2026 | A file that can't be read can be put away. It uses the existing `rejected` status, and nothing is deleted. | Claude |
| 17 Dec 2026 | A person's corrections are saved as extractions with provider `person`, so no columns were added. | Claude |
| 17 Dec 2026 | 60 files per person per hour. | Claude |
| 17 Dec 2026 | People land on the Inbox after signing in. Members no longer see a Projects link they can't use. | Claude |
| 17 Dec 2026 | Phase 2 plan approved, with additions for CSV formats, the import preview, more matching tests and one repeat of the 12-file upload. | Owner |
| 17 Dec 2026 | SciPy and RapidFuzz are approved. | Owner |
| 17 Dec 2026 | An owner types exchange rates for now, each with a date and a source. `fx_rates` gets an `org_id`. Without a rate for the date, use the latest earlier one up to 7 days old and say its date. Otherwise show "No rate for this date". Store the rate used with each match. | Owner |
| 17 Dec 2026 | If a date in a statement could be read two ways, ask. Never guess. | Owner |
| 17 Dec 2026 | No match is ever confirmed automatically. A person confirms every one. | Owner |
| 17 Dec 2026 | Matching weights are not tuned to pass only the samples. | Owner |
| 17 Dec 2026 | The $2 OpenAI limit covers Phases 1 and 2 together. $1.49 was left when Phase 2 was approved. | Owner |
| 17 Dec 2026 | A charge without a rate is saved with no reporting-currency value. It is left out of totals, never counted as zero, and the number waiting is shown. Adding the rate fills it in. Changing a rate does not alter a confirmed match unless an owner agrees. | Owner |
| 17 Dec 2026 | Each charge records its statement import. One match row per receipt and charge: proposed, confirmed or rejected, and a rejection can be undone. One confirmed receipt per charge for now, built so Phase 5 can allow several. | Owner |
| 17 Dec 2026 | The four details used in Phase 1 were the right ones: who can correct vendors, what passing `make eval` means, "Already added" without details for members, and HEIC photos. | Owner |
| 18 Dec 2026 | Matching runs in the same transaction as the change that calls for it, instead of in a separate job, so a screen is never behind. After a receipt is read it runs in the worker. | Claude |
| 18 Dec 2026 | A member sees a bank charge on their receipt only once an owner confirmed it. A proposal could still be somebody else's charge. | Claude |
| 18 Dec 2026 | An exact amount alone is not enough for a proposal: something in the bank's text must point to the vendor. A person can still pick any charge. | Claude |
| 18 Dec 2026 | A believable fee on an account whose usual fee isn't known yet gets 0.8 of the amount marks. The usual fee is the middle of the account's last 20 confirmed purchases. | Claude |
| 18 Dec 2026 | A receipt can be confirmed only when its date, currency and total are settled, and not while it is a possible duplicate. | Claude |
| 18 Dec 2026 | `POST /matches/{id}/undo` instead of `DELETE /matches/{id}`, because nothing is deleted. Candidates are listed per receipt. | Claude |
| 18 Dec 2026 | Phase 3 plan approved. Cash receipts and charges without a receipt are allowed, with the safeguards in the plan. | Owner |
| 18 Dec 2026 | Each client project is "billable" or "included in the fee", starting as billable and changeable per split line. One new column. | Owner |
| 18 Dec 2026 | A vendor is a subscription if charged once in each of the last two months within 30%, or if an owner marks it monthly. One new column. The forecast shows its working and says "Not enough data yet" in the first 5 days of a month. | Owner |
| 18 Dec 2026 | A rule fills in a split; a person still approves. | Owner |
| 18 Dec 2026 | Client statements start as drafts. Issuing locks the lines; voiding frees them and keeps the statement. A split on an issued statement can't be changed or undone. | Owner |
| 18 Dec 2026 | A match is never confident while another charge or receipt could also fit. Confirmed bank text is remembered per vendor and forgotten on undo. | Owner |
| 18 Dec 2026 | A cash receipt becomes a charge on a Cash account, one per currency. `charges.import_id` may be empty only on a cash account, enforced by the database. `accounts.kind` is bank or cash. Only owners mark or undo "Paid in cash". | Owner |
| 18 Dec 2026 | Cleaned bank text ignores reference numbers and generic words, needs four identifying letters, is unknown if two vendors share it, and never makes a match confident. | Owner |
| 18 Dec 2026 | ~~One Cash account per currency is made sure of in code, under the organization's lock, without a new database index.~~ Replaced by the next row. | Claude |
| 18 Dec 2026 | A unique index allows one Cash account per organization and currency, so two presses at the same moment make one account and one charge. | Owner |
| 18 Dec 2026 | Columns with a fixed set of values (`accounts.kind`, `projects.billing`, split methods, line billing, statement states) get check constraints, as the plan's tables imply. | Claude |
| 18 Dec 2026 | A draft statement stores no lines; issuing writes them and the total. Opening a month's statement finds its draft or makes one. Rules and statements have `version` like other editable tables. | Claude |
| 18 Dec 2026 | A cash charge says "Paid in cash" on an account called "Cash PKR" and so on, and its fingerprint is `cash:` and the receipt's id. It is left out of candidates, search and what matching learns. | Claude |
| 18 Dec 2026 | Undoing "Paid in cash" is refused while the receipt is approved; undo the approval first. Undoing a match is refused for an approved receipt for the same reason. Pressing "Paid in cash" again returns the same result, even from an older screen. | Claude |
| 18 Dec 2026 | Equal, headcount and receipt-line splits divide the amount itself, not rounded percentages, and restoring an earlier version keeps its exact parts when the charge hasn't changed. | Claude |
| 18 Dec 2026 | One rule per vendor. "Always split this way" updates the vendor's rule if there is one. A rule for a fixed-amount split is stored as percentages, so it fits the next amount. | Claude |
| 19 Dec 2026 | A charge with no receipt takes its vendor from bank text a person confirmed for exactly one vendor, compared without case or punctuation, so a rule reaches it. Cleaned text alone is never enough. A split saved as the rule suggested records the rule. | Claude |
| 19 Dec 2026 | "Update them too" for a corrected rate includes confirmed matches of approved receipts. The bank charge stays the booked cost, so a rupee charge's split doesn't move; only the fee and the rate behind it do. | Claude |
| 19 Dec 2026 | The API lets the browser use `PUT`, which saving a split needs. A test checks every method the API has against the browser's preflight. | Claude |
| 18 Dec 2026 | Statements with DR or CR in their own column, renaming an account and setting the card holder move to Phase 4. | Owner |

## Setup the owner still has to do

Nothing for now. For a new machine or project, also create an OpenAI key in a project with a spending limit, set the `LLM_` variables from `.env.example`, and run `make migrate` and `make bucket`.

Everything below was done by 17 December 2026. It is kept here for a new machine or project.

### On the Mac

Checked on 16 December: git, Node 24.21, pnpm 12.23 and make are fine. These were missing or stopped:

```bash
brew install uv
uv python install 3.13
open -a Docker
```

### In Supabase

1. Create a project called `spendpilot-dev`. Singapore is a sensible region if you are in Pakistan. Use a long database password with letters and digits only, because symbols break connection strings.
2. **Authentication > Sign In / Providers > Email:** turn **Confirm email** off. The built-in sender allows about 2 emails an hour, and only to your own team.
3. **Integrations > Data API:** turn **Enable Data API** off. The browser never reads the database directly.
4. Open the JWT signing keys page: `https://supabase.com/dashboard/project/_/settings/jwt`. The current key should be ES256. If it shows the legacy secret, use the migrate option there, then rotate to the new key.
5. In the **SQL Editor**, create the restricted role with a second letters-and-digits password, then delete the saved query:

   ```sql
   create role spendpilot_app with login password 'YOUR_SECOND_PASSWORD';
   ```

### In `.env`

Run `cp .env.example .env`, then fill it in yourself:

| Variable | Where to find it |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | **Connect** button at the top of the project |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | **Settings > API Keys**, starts with `sb_publishable_` |
| `SUPABASE_SECRET_KEY` | Same page, starts with `sb_secret_` |
| `MIGRATION_DATABASE_URL` | **Connect > Session pooler**, port 5432, with the database password filled in |
| `DATABASE_URL` | The same string, with the user `postgres.<ref>` changed to `spendpilot_app.<ref>` and the second password |

Use the Session pooler, not the Transaction pooler, because the job queue needs it. Leave `NEXT_PUBLIC_API_URL` and `CORS_ORIGINS` as they are.

Then run `python3 scripts/check_env.py`. Its output is safe to paste in chat.

## Before real customers

- **Email confirmation must be on.** It is off in development, so a person holding an invitation link could sign up with the invited address without owning it. Turn **Confirm email** on in Supabase and set up a proper email service first.
- The other items are at the end of `docs/ARCHITECTURE.md`.

## Notes for building

- **Secrets and the web app.** `scripts/web_env.py` passes only the `NEXT_PUBLIC_` variables to Next.js. Always start the web app through `make`.
- **Next.js 16** differs from older versions. Its own documentation is in `apps/web/node_modules/next/dist/docs`.
- **Currency.** The prototype's organization reports in USD while its bank account is in PKR. An organization's base currency and an account's currency are separate.
- **Sample dates.** The check "not more than a year old" will start failing the samples in late 2027 unless tests fix the clock.
- **Jobs** log their arguments, so pass ids only.
- **Separation tests.** `tests/test_separation.py` fails for any new endpoint until it is listed there. `test_database.py` also counts the tenant tables. `tests/desk.py` uploads and reads samples with recorded answers, for free.
- **Prompt changes.** Change `VERSION` in `app/reading/prompt.py`, run `make eval ARGS="--each-model --save-answers"`, and commit the new answers.
- **The worker does not reload by itself.** Restart `make dev` after changing code it uses.
- **The Mac sleeps on battery** during long commands. Put `caffeinate -i` in front.
- **Browser checks.** The script that clicked through Phase 0 was temporary and is not in the repository. Playwright joins the project in Phase 4.

## Known problems

- The GitHub Actions workflow cannot be tested until the owner agrees to push. Until then, `make check` is run locally.
- A client's name and default markup can be edited through the API, but there is no screen for it yet. A statement's handling can be changed on the statement itself.
- The content security policy still allows inline scripts, which Next.js needs until nonces are added. Tighten it in Phase 8.
- Each trip to the Supabase project takes about 165 ms from the owner's Mac, so a progress request takes 0.7 seconds, opening a receipt 1.4, and reading one about 13, of which the model is 2 to 3. It should be much faster when the API and worker are hosted in the same region as the database, so choose the Render region to match.
- macOS sometimes remembers a failed lookup of the database's address for several minutes. `make doctor` then says the host name cannot be found although `.env` is right. Wait and try again.
- A vendor spelling that was taught cannot be untaught on a screen. Correcting the receipt again moves it back.
- The invoice number is shown and can be edited, but nothing checks it, so it never says Clear or Unsure.
- The `category` of a vendor and the suggested project of a line are stored empty until later phases.
- Confirming a match, adding a rate or importing a statement takes about 6 seconds from the owner's Mac, because each makes around 35 trips to the Supabase project. It should be well under a second when hosted next to the database.
- Changes in one company take turns on one lock, and on the development database each statement is a 162 ms trip to eu-west-1. Approving holds the lock for 55 statements, about 9 s, and saving each read receipt for 26 to 42. Right after a sample company is opened or reset, its ten receipts are saved one by one, so a click can wait up to a minute. Hosted next to the database, as planned for Phase 4B, the same work takes well under a second. Fewer statements inside the lock would help everywhere; not done in 4A.
- The red "1 issue" error from section 1 could not be made to happen again. Two causes of "Waiting to be read" were found and fixed: a worker that stopped, and one that hung on a dead connection.
- A reset leaves the old sample company in place, unlisted: removing it would need a database change (a delete policy on memberships). Ask the owner.
- Not clicked through: an Issue or Void confirmation and the "nothing to bill" message in a browser, a DR/CR import, and renaming an account or setting its holder. API tests cover each; they are on the owner's click-through list.
- The Mac idle-sleeps during long runs, which suspends the browser's network and drops database connections. `make e2e` now runs under `caffeinate -i`; a run that started during a sleep still fails and must be run again.
- Small visual differences from the prototype: the Next.js development badge sits over the bottom right corner in development only.
- **Demo mode and the network.** Docker Desktop publishes the local database and Supabase gateway on every network, and a local Supabase's admin key is the same on every Mac. Until `make demo-lock` runs (once per restart, needs the Mac password), anyone on the same Wi-Fi could reach them. The public link must point only at port 8080.
- **Demo mode is not tested by `make check`**: the same-address settings, the proxy rules and `scripts/demo.py` were checked by hand and by the Playwright run above.
- Money Finder has no tests of its own (the owner chose speed for 4C). Its rules were checked on the sample company only.
- Not tested: a real iPhone or Android phone, and files with many pages from the real models. The limits for pages and size are tested.
