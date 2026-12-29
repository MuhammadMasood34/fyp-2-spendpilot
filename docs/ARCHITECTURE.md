# Architecture

## Stack

| Part | Choice | Why |
|---|---|---|
| Web | Next.js, TypeScript, Tailwind v4, TanStack Query | Made for Vercel |
| API | FastAPI, Pydantic v2, SQLAlchemy 2, Alembic | Typed, and Python has the best document and evaluation tools |
| Database, sign-in, files | Supabase: Postgres, Auth, Storage | One account covers three needs |
| Background jobs | Procrastinate | A Python queue that uses Postgres, so no Redis to run |
| LLM | OpenAI, behind one interface and chosen by environment variable | See `AI.md` |
| Hosting | Vercel for web, Render for API and worker | Render has a dedicated background worker service |

Pin exact versions at install and commit the lockfiles.

## How it fits together

```
Browser ── Next.js on Vercel ── FastAPI ── Postgres
   │                               │          │
   └── direct upload ── Storage    └─ queue ── Worker ── OpenAI
```

The browser signs in with Supabase and sends its access token to the API. The API verifies the token and checks membership. The browser never reads the database directly; all business data goes through the API.

Files go straight from the browser to a private bucket called `receipts`, through a signed link that accepts one file. This keeps large files out of the API's uploads. The API then reads the stored file once, to check what it really is. The path is `{org_id}/{user_id}/{upload_id}`, and the server makes it from who is asking, so nobody can claim a file that someone else sent. The worker saves a picture of each PDF page next to the original, and the viewer shows those. `make bucket` creates the bucket.

## The life of a receipt

| Status | What happens |
|---|---|
| `uploaded` | File stored, type and size checked from its content, SHA-256 computed |
| `reading` | Worker renders pages and calls the model |
| `checking` | Arithmetic, dates, currency, duplicates |
| `matching` | Candidate charges scored, the best set of pairs proposed. A person confirms every one |
| `ready` or `needs_check` | Waits for a person |
| `approved` | Match, split and audit event saved in one transaction |
| `duplicate`, `rejected`, `failed` | Ends here. A failed or rejected receipt can be read again, and a removed duplicate can be brought back. |

A suspected duplicate waits in `needs_check`, with `duplicate_of` and `duplicate_reason` set. It becomes `duplicate` only when a person removes it. `duplicate_reason = 'kept'` means a person decided both are real, so it is not flagged again.

Jobs can run twice without harm: each is keyed by document, step and attempt. Each step writes a `document_event`, and the UI's step trace reads those. A model's answer is saved as soon as it arrives, and a second run uses it again instead of paying twice. A document and its job are saved in one transaction. A job whose worker stopped is started again after about a minute, up to three times, then the document is marked `failed`. No database transaction stays open while a model or storage is being waited for.

## Data model

All tables have `id uuid`, `created_at` and, except `users`, `org_id uuid not null`. Exchange rates belong to one organization: fetched rates are saved there, beside any typed by an owner. Money is `bigint` in minor units with a `char(3)` currency.

Editable tables also have `version integer not null default 1`. Every edit adds one, and the API uses it to refuse stale edits. `projects` and `clients` have it from Phase 0; `receipts` and `vendors` from Phase 1; later editable tables get it when they are built. On `extractions` and `split_sets`, `version` instead numbers the attempts or the history, because their contents never change once written.

| Table | Important columns |
|---|---|
| `users` | `auth_id`, `name`, `email` |
| `organizations` | `name`, `base_currency`, `timezone`, `plan`, `is_sample` (its own `id` is the tenant) |
| `memberships` | `user_id`, `role`; from 27 Dec 2026 `department_id` (one department at most, in the same company; only an owner changes it) |
| `invitations` | `email`, `role`, `token_hash`, `expires_at`, `accepted_at`, `revoked_at`, `invited_by` |
| `clients` | `name`, `default_markup_bp`, `version` |
| `projects` | `client_id` (null for internal), `name`, `budget_minor`, `monthly_fee_minor`, `headcount`, `color_slot`, `archived_at`, `version`; from Phase 3 whether its costs are billable or included in the fee, starting as billable |
| `vendors` | `name`, `category`, `aliases text[]`, `version`; from Phase 3 a column an owner sets to mark the vendor as monthly |
| `documents` | `storage_path`, `sha256`, `image_hash`, `source`, `uploaded_by`, `status`, `file_name`, `content_type`, `size_bytes`, `page_count`, `project_id`, `duplicate_of`, `duplicate_reason`, `failure_reason`; from 20 Dec 2026 `kind` (receipt, or payment for a client's payment proof) |
| `document_events` | `document_id`, `step`, `attempt`, `message`, `duration_ms` |
| `extractions` | `document_id`, `version`, `provider`, `model`, `prompt_version`, `fields jsonb`, `confidence jsonb`, `input_tokens`, `output_tokens`, `cost_micros` |
| `receipts` | `document_id`, `vendor_id`, `issued_on`, `currency`, `total_minor`, `tax_minor`, `invoice_number`, `kind` (receipt, invoice, credit note), `version`. Totals of credit notes are negative. |
| `receipt_lines` | `receipt_id`, `text`, `amount_minor`, `suggested_project_id` |
| `accounts` | `name`, `kind` (bank or cash, from Phase 3, never changed), `currency`, `last4`, `holder_user_id`, `version` |
| `statement_imports` | `account_id`, `file_sha256`, `mapping jsonb`, `row_count`, `new_count` |
| `charges` | `account_id`, `import_id` (empty only on a cash account), `vendor_id`, `posted_on`, `description`, `amount_minor`, `currency`, `base_amount_minor`, `fx_rate_used`, `fee_minor`, `category`, `fingerprint`; `period_id` arrives with `periods` in Phase 7 |
| `fx_rates` | `date`, `from`, `to`, `rate numeric(18,8)`, `source`. Never changed: a correction is a new row, and the newest for a date counts. Since Phase 4A most are fetched from Frankfurter: `source` is "State Bank of Pakistan" or "Frankfurter", and `date` is the day the rate is for, up to 7 days before the charge. A fetched rate is saved once and never asked for again |
| `matches` | `receipt_id`, `charge_id`, `matched_minor`, `score`, `reasons jsonb`, `state` (proposed, confirmed, rejected), `decided_by`, `fx_rate_used`, `fx_rate_date`, `fx_rate_source` |
| `split_sets` | `charge_id`, `version`, `method`, `rule_id`, `reason`, `is_current` |
| `split_lines` | `split_set_id`, `project_id`, `share_bp`, `amount_minor`, `billing` (billable, included, internal) |
| `rules` | `priority`, `conditions jsonb`, `split jsonb`, `enabled` |
| `subscriptions` | `vendor_id`, `interval`, `expected_minor`, `next_on`, `seats`, `seats_used`, `accepted_price_minor` |
| `client_statements` | `project_id`, `period`, `state`, `markup_bp`, `total_minor`, `share_token_hash` |
| `client_statement_lines` | `statement_id`, `split_line_id` |
| `periods` | `month`, `state` (open, closed), `closed_by` |
| `audit_events` | `actor_id`, `action`, `entity`, `entity_id`, `before jsonb`, `after jsonb` |
| `finding_dismissals` | `key`, `dismissed_by`. From Phase 4C: a Money Finder finding a person put aside. `unique (org_id, key)`; deleted when brought back |
| `payment_proofs` | From 20 Dec 2026. `document_id` (unique), `project_id`, `amount_minor`, `currency`, `paid_on`, `reference`, `sender`, `receiver`, `charge_id`, `chosen_by`, `version`. `charge_id` is the bank's money-in row that shows the money arrived: a trigger accepts only a negative charge from a statement import, and `unique (org_id, charge_id)` lets one bank row settle one payment. The app role may update only the read values and the link |
| `file_checks` | From 20 Dec 2026, for the receipt check. `document_id` (unique), `facts jsonb` (instructions, hidden text, PDF changed after it was made, editing software, Content Credentials from a model; found once when the file is read), `look jsonb` (the cheap model's hint about fonts, spacing and alignment, uploads only), `checked_by`, `checked_at`, `version`. See `docs/FAKE-CHECK.md` |
| `payment_flags` | From 20 Dec 2026, for the payment check. `key` (unique per org, the same when the check runs again, so a second run adds nothing), `rule` (twice, usual, new, many, bank), `charge_id`, `charge_ids uuid[]` (the group, for many payments in one day), `words`, `state` (open, fine, not_ours), `decided_by`, `decided_at`, `version`. The app role may update only the decision. Charges in a `not_ours` flag are left off client bills. Limits are in `apps/api/app/domain/payment_check.py` |
| Invoices (no new table) | From 20 Dec 2026. An invoice is an issued `client_statements` row with `number` (new column, unique per company where set, shown as INV-0001). Its lines and total are saved when it is made; the existing `statement_lines_once` trigger keeps a cost (split line) on at most one issued statement, and cancelling (voided) frees it. `payment_proofs.statement_id` (new column, app role may update it) links a client's payment to an invoice; only proofs whose bank row was found count towards it |
| `paybacks` | From 20 Dec 2026, Pay back the team. `document_id` (unique), `requested_by`, `state` (asked, approved, declined, paid_back; declined needs a `reason`), `decided_by`, `decided_at`, `charge_id` (the bank transfer that paid the person back; unique per company where set), `paid_by`, `paid_at`, `version`. Approving saves the receipt as a cash cost through the usual save, so it counts once. A linked transfer is left out of Bank check and the payment check and can't be counted with "I don't have it". Members see only their own; only owners decide |
| `departments` | From 27 Dec 2026, for approvals. `name` (unique in the company, ignoring case), `version` |
| `approval_requests` | From 27 Dec 2026. `title`, `kind` (payment, document, other), `amount_minor` and `currency` (a payment only, and then required), `note`, `file_path`, `file_name`, `content_type` (an optional PDF or photo, never read by AI), `document_id` or `statement_id` (an optional reference to a receipt or an issued invoice; nothing about it changes), `sent_by`, `state` (waiting, approved, rejected), `to_user_id` or `to_department_id` (exactly one while waiting, none once finished), `decided_by`, `decided_at`, `reason` (required when rejected), `version`. A trigger refuses any change to a finished request, and the app role may update only the state columns. An approval never creates, changes or pays a cost |
| `approval_steps` | From 27 Dec 2026, the timeline. Insert only. `request_id`, `actor_id`, `actor_department_id` (their department at that moment), `action` (sent, forwarded, approved, approved_and_sent, rejected), `to_user_id` or `to_department_id`, `note` |
| `idempotency_keys` | `user_id`, `key`, `endpoint`, `request_hash`, `status_code`, `response jsonb`, `expires_at` |

A person's correction is saved as an extraction too, with `provider` and `model` set to `person`. So the newest extraction's `confidence` always describes the receipt as it stands, and the history shows who read what.

**Cash** (from Phase 3). When an owner marks a receipt "Paid in cash", it becomes a charge on the organization's Cash account for that currency, created the first time it is needed, and a confirmed match to that receipt. The account is called "Cash PKR" and so on; the charge says "Paid in cash" and is valued at the rate for the receipt's date when its currency isn't the organization's. It has no card fee, and is never proposed for another receipt, offered as a candidate or found in a search. Its fingerprint is `cash:` and the receipt's id, so pressing twice adds one charge. A unique index allows one Cash account per organization and currency, so two presses at the same moment on a new organization also make one account, and then one charge (approved by the owner on 18 December 2026). Undoing removes the charge and its split together, keeps the audit history, and is refused while the receipt is approved or the split is on an issued client statement.

**Splits** (from Phase 3). A split belongs to a bank charge, never to a receipt, because the charge is the booked cost. Each change adds a version: `split_sets` keeps every one, with `is_current` on the latest, and its lines are never changed, only replaced. Percentages become exact amounts by the largest remainder method; equal, headcount and receipt-line splits divide the amount itself by their weights, so equal parts differ by at most one minor unit. Each line takes its project's billable or included setting and can be changed; internal projects are always internal. A rule is `conditions: {"vendor_id": ...}` and a stored split, one per vendor; it only fills in a suggestion, and a person still approves. A charge's vendor comes from its matched receipt or, with no receipt, from bank text a person confirmed for exactly one vendor, compared without case or punctuation. Cleaned text is never enough for that.

**Client statements** (from Phase 3). A draft stores no lines: it shows the project's billable split lines for the month that no issued statement holds. Issuing writes those lines and the total, with the markup rounded half away from zero, and locks them. Voiding frees them and keeps the statement. A draft for a month is found again rather than made twice. A statement with nothing to bill is refused (`nothing_to_bill`), so no empty draft is left behind.

Money out is positive on a charge, and a refund is negative, the same as on receipts. `base_amount_minor` is a charge in the organization's currency. It is empty, never zero, while there is no rate for it: such a charge is left out of totals and counted as waiting. Adding the rate fills it in. A charge with a confirmed match keeps the rate it was confirmed with, and a corrected rate changes it only if an owner agrees. Statements are not stored, only their charges, with card-like numbers masked. Each import keeps its column mapping, which the account's next file starts from.

A project with no `client_id` is internal. Project amounts are in the organization's `base_currency`. `color_slot` is 1 to 3: the first three active client projects get one, every other project has none and shows as gray. Archiving frees the color for the next project. A restored project gets a free color, or comes back gray if none is left.

Constraints the database must enforce:

- A current split set's lines add up to the charge's `base_amount_minor` and to 10,000 basis points (deferred trigger).
- One current split set per charge (partial unique index).
- `unique (account_id, fingerprint)` on charges. The fingerprint includes date, description, amount, and an occurrence number, so two identical real charges on one day both survive.
- `unique (org_id, sha256)` on documents.
- A charge has an `import_id` exactly when its account is a bank account. A trigger enforces it, because a check can't look at the account. The app role can't change `accounts.kind`.
- `unique (receipt_id, charge_id)` on matches, and only the three states. A charge takes one confirmed receipt for now; code checks that in one place, so Phase 5 can allow several.
- One receipt per document, one extraction per document and version, one event per document, step and attempt, and only the statuses listed above.
- Documents, receipts, their lines and their vendors, projects and originals all belong to the same organization: foreign keys that carry `org_id`.
- A split line appears in at most one issued client statement (deferred trigger).
- Split lines are never updated: the app role has no update grant on `split_lines`, and on `split_sets` only on `is_current`.
- `unique (org_id, currency)` on accounts where `kind` is cash: one Cash account per currency (owner, 18 December 2026).
- Only known values in `accounts.kind`, `projects.billing`, `split_sets.method`, `split_lines.billing` and `client_statements.state` (checks).
- No insert or update on charges, splits or matches in a closed period.
- `audit_events` accepts inserts only.
- `unique (org_id, user_id, key)` on idempotency keys.
- `unique (token_hash)` on invitations.
- A project's client belongs to the same organization: a foreign key on `(org_id, client_id)`.
- `unique (org_id, color_slot)` on projects, only where a color is set. Any number can have none.

Use expected price ranges and dates from `subscriptions` to detect a price change. Do not overwrite the accepted price until a person accepts the new one.

**Sample company** (from Phase 4A). `is_sample` is set when the company is made and never changes; `POST /organizations` refuses it. A sample company is built with the same code as an owner's own clicks, so its audit trail is real. Its receipts have `documents.source = 'sample'`: they are read from model answers recorded once, never queued and never sent to a model, and trying one again replays its answer. It never fetches rates and keeps the made-up 281.5. The audit log can't be deleted, so a reset makes a new sample company instead of emptying the old one; only a person's newest sample is listed.

**Exchange rates** (from Phase 4A). `app/fx.py` asks Frankfurter v2 for a range of days at once: the State Bank of Pakistan for PKR, which publishes monthly, then Frankfurter's blended daily rate for any day still without one. A day with no answer is not asked again for an hour. Only dates and currency codes are sent. If the service fails, a charge waits and an owner can type the rate; a typed rate that looks backwards, or is more than 20% from the latest known rate, is refused. Changes to receipts, matches, splits and statements take turns on one lock per organization (`take_turns`, a Postgres advisory lock held to the end of the transaction). Rates are fetched before that lock is taken and never while it is held, so nobody waits on it while the service answers; a request that is about to add charges or a receipt says which days it will need. A sample company never asks the service, in the API or the worker.

**Money Finder** (from Phase 4C). Plain rules in `domain/money_finder.py`, no model. Certain: current billable split lines on client projects that no issued statement holds, one finding per project. Worth checking: the same payee and amount twice within 7 days (not when receipts explain both), a payee charged once a month whose latest charge is over 5% above the median of earlier months, and two active payees of the same kind of tool from a fixed keyword list. The payee is the cleaned bank text, or the vendor for cash. Each charge counts in one finding at most, claimed in that order, so nothing is counted twice. Findings are worked out on every request from the last 183 days; only dismissals are stored, and each dismissal or restore writes an audit event.

**Project profit** (from Phase 4C). The project summary adds the monthly fee less the month's costs, the fee less the forecast, and the day the forecast reaches the budget at its pace. Salaries are not included, and the screen says so.

## API

REST under `/v1`. The organization comes from an `X-Org-Id` header, checked against membership on every request.

| Area | Endpoints |
|---|---|
| People | `GET /me`, `POST /organizations`. These two need no `X-Org-Id`. |
| Sample company | `POST /sample` (no `X-Org-Id`: opens, or the first time makes, your sample company), `POST /sample/reset` (only an owner, only in a sample company) |
| Clients | `GET, POST /clients`, `PATCH /clients/{id}` |
| Invitations | `GET, POST /invitations`, `POST /invitations/{id}/revoke`; with a link and no `X-Org-Id`: `POST /invitations/preview`, `POST /invitations/accept` |
| Documents | `POST /documents/upload-url`, `POST /documents`, `GET /documents`, `GET /documents/{id}`, `GET /documents/{id}/events`, `GET /documents/{id}/file`, `POST /documents/{id}/retry`, `POST /documents/{id}/reject` |
| Review | `PATCH /receipts/{id}`, `POST /documents/{id}/resolve-duplicate`, `POST /receipts/{id}/vendor/preview`, `POST /receipts/{id}/vendor`, `GET /vendors`, `GET /project-names`; from Phase 3 `POST /receipts/{id}/approve`, `POST /receipts/{id}/approve/undo`, `POST /receipts/{id}/cash`, `POST /receipts/{id}/cash/undo` |
| Bank | `GET, POST /accounts`, `PATCH /accounts/{id}` (name, last four digits, card holder), `GET /accounts/holders`, `POST /statements/preview`, `POST /statements/import`, `GET /charges`, `GET /charges/{id}`, `GET, POST /fx-rates`, `POST /fx-rates/preview` |
| Matches | `GET /receipts/{id}/candidates`, `POST /matches`, `POST /matches/reject`, `POST /matches/{id}/undo` |
| Splits | `GET, PUT /charges/{id}/split`, `POST /charges/{id}/split/restore`, `GET /charges/{id}/split-history`, `POST /splits/preview` |
| Projects | `GET, POST /projects`, `GET, PATCH /projects/{id}`, `GET /projects/{id}/summary` |
| Statements | `GET, POST /projects/{id}/statements`, `GET, PATCH /statements/{id}`, `POST /statements/{id}/issue`, `POST /statements/{id}/void`, `GET /statements/{id}/csv` |
| Rules | `GET, POST /rules`, `PATCH /rules/{id}`, `POST /rules/{id}/preview`, `GET /rules/vendors`, `PATCH /vendors/{id}/monthly` |
| Overview | `GET /overview?month=`: the month's total, running totals for it and the month before, what needs a person, and spending by project |
| Money Finder | `GET /money-finder`, `POST /money-finder/dismiss`, `POST /money-finder/restore` (owners) |
| Simple screens (Phase 4C, the design in `design/prototype-v2.html`) | `GET /home?month=`, `GET /receipt-list`, `GET /documents/{id}/plain`, `POST /receipts/{id}/save` (projects, bank match and approval in one press), `POST /receipts/{id}/use-bank`, `POST /charges/{id}/no-receipt`, `GET /bank-check`, `GET /project-costs`, `GET /projects/{id}/costs`, `GET /projects/{id}/bill?fee_percent=`, `GET /projects/{id}/bill.csv`, `GET /subscriptions`, `GET /team`, `POST /ask`. Owners only, except the receipt list and a receipt's own view. Each is in `tests/test_separation.py`. |
| Export | `GET /export/receipts.csv` (a member gets only their own), `GET /export/bank.csv` (owners) |
| Receipts by email | `GET /email-address`: the company's own address, or null when it is off |
| Approvals (27 Dec 2026) | `GET /departments` (any member: names only), `POST /departments` and `PUT /members/{user_id}/department` (owners), `GET /approvals` (waiting for me or my department, and sent by me), `POST /approvals`, `GET /approvals/{id}`, `GET /approvals/{id}/file`, `POST /approvals/{id}/approve`, `/forward`, `/reject`, `GET /approval-links`. Each is in `tests/test_separation.py` |
| Later phases | `/periods` |

- Generate the TypeScript client from the OpenAPI schema. Do not write response types by hand.
- Money in JSON is always `{"amount_minor": 120000, "currency": "USD"}`. A float is refused.
- Lists use cursor pagination.
- Errors are `{code, message, field?}`. The message is safe to show.
- Creating requests accept an `Idempotency-Key`. The key is saved in the same transaction as the change. A repeat with the same body returns the first response; the same key with a different body gets `409`. Keys last 24 hours. A saved response never holds an invitation token, so a repeated invitation request returns `token: null`.
- `POST /documents` needs no key: the same `upload_id` always gives the same answer. The exact same file again gives `200` and `already_added`.
- Correcting a vendor for every receipt needs the number of other receipts the person agreed to. If it has changed, the answer is `409` and nothing changes. Each receipt gets its own audit event.
- A statement goes as the plain body of the request, `text/csv`, up to 5 MB. Larger bodies are refused before they are read. Its column answers go as JSON in the `mapping` query parameter.
- Matching runs in the same transaction as whatever could change it: a receipt read or corrected, an import, a rate, a person's decision. So a screen is never behind. Running it again changes nothing.
- A rate that would change confirmed matches needs the number the owner saw and their answer, like a vendor correction.
- A request's transaction commits before its response is sent, so a success always means it was saved.
- Edits send the version they were based on. A stale version gets `409`, so two reviewers cannot overwrite each other.
- Every trip to the database counts, because the Inbox polls. Who is asking is found and checked in one trip, and a connection used in the last 30 seconds is not tested first.
- For live progress, poll document events every second while a document is processing. Move to server-sent events only if polling becomes a problem.

### What counts (Phase 4C)

A cost counts in any total only when a person saved its receipt, or pressed "I don't have it" for a bank payment, which splits it all to one project. A bank payment on its own never counts. The bank charge is still the booked cost.

A receipt saved before its bank payment is on a statement is booked on the organization's Cash account, like a cash receipt, with the fingerprint `waiting:{receipt_id}` and the description "Not on the bank statement yet". It is valued at that day's rate. When a statement brings its payment, matching proposes it, and "Use the bank amount" (`Approvals.move_to_bank`) moves the confirmed match and the same project shares to the bank charge and removes the waiting one, in one transaction with its audit events, so it is never counted twice. No table or column was added for this.

The organization's Cash account is never offered for a statement upload.

### Receipts by email, and export (20 December 2026)

No table or column was added for these.

**Receipts by email** (`app/mail.py`, rules in `domain/mail.py`). A program of its own, so reading and uploads don't depend on it. Every 30 seconds it looks in one Gmail inbox over IMAP for unread emails of the last 14 days. Each company has its own address, `name+code@gmail.com`, where the code is its id; Gmail delivers them all to the one inbox. An email counts only when Gmail itself confirmed the sender (DMARC, or DKIM for the sender's own domain) and that address belongs to a member of that company. Its PDFs and photos then take the same steps as an upload, with `documents.source = 'email'`: same file checks, same copy check by SHA-256, same 60 files an hour, same audit event, then the same reading and receipt check. Nothing is approved. A finished email is marked as read; marking it unread tries it again. It needs `MAIL_ADDRESS` and `MAIL_APP_PASSWORD`, and is off without them. **Run it in one place only:** two copies share one inbox but not one database, so each would take some of the emails. Not covered: receipts written in the email's own text, HEIC photos, client payment proofs, and a reply to say what happened.

**Export** (`app/export.py`). Read-only. Receipts have one line per project share, so the Cost column adds up; it is empty until a receipt is saved. Bank payments say what each one is, including transfers that paid someone back, money from clients, and payments marked "Not ours". Text cells can't run as formulas.

### Approvals (27 December 2026)

`app/approval_desk.py`, with its queries in `repositories/approvals.py`. A request goes to one person or one department. Sent to a department, every member sees it and the first to act decides: acting locks the row, checks its version and that it is still waiting, so a second person gets "Ali Raza already approved this request". Approve can name a next person or department for another layer; with none, the request is finished as approved. "Send to someone else" needs a note, and reject a reason. Nobody approves their own request, and a request can't be sent to its sender. Only the sender, the people and departments it reached (from its steps), and owners can see it; anyone else gets 404. Each step writes an `approval_steps` row and an `approval.*` audit event with its own words for Team history, in the same transaction. No email is sent.

**Sample people.** Each new sample company gets four departments (HR, Logistics, Finance, Projects), three made-up people (Sara Ahmed in HR, Ali Raza in Logistics, Hina Malik in Finance, with `@northstar.example` addresses) and four requests. The database function `sample_person(sign_in, email, name)` adds such a person as a user, since row-level security otherwise lets a person add only themselves; it refuses any other address. When `SAMPLE_LOGIN_PASSWORD` is set, the API makes or updates their logins through the sign-in service's admin API with that password, which is never written down or logged; without it, or if the service fails, they are added without a login. A sample login may act only in the newest sample company it was added to, and cannot make or join a company or open a sample of its own. While one is asking, every query that reads a person's name shows anyone outside the sample domain as "Company owner" and leaves their email out (`shown_name` and `shown_email` in `repositories/people.py`).

### Client payments (20 December 2026)

A client's payment proof is uploaded like a receipt, with `documents.kind = 'payment'` and its project, and read by the everyday model into its own form (`PaymentDraft`: amount, currency, date, transaction ID, sender, receiver), one call, no retry. Code compares it with the money-in rows of bank statements (`domain/client_payments.py`): same currency, exact amount, within 3 days, and a reference in the bank text must be the proof's own. A proof in another currency only lists rows within 5% of that day's rate, for a person to choose. Money-in rows matched to a receipt, split as a cost, or carrying a known vendor are seller refunds and are never offered. Money in never counts as spending. When exactly one row fits, `GET /v1/payments` links it, with a `payment.arrived` audit event; the results are "Money arrived", "Waiting for bank statement", "Not in your bank", "Already used" and "Choose the payment".

## Security

**Tenant separation.** Every query goes through a repository that requires `org_id`. Row-level security is the second lock: the API connects as a role without `BYPASSRLS` that does not own the tables, and runs `set local app.org_id` inside each transaction. Test both locks separately.

The policies read four settings, each lasting one transaction: `app.auth_id` (the verified Supabase user), `app.user_id`, `app.org_id` (set only after membership is checked) and `app.invitation_hash`. The first two and the last exist because finding your own account, listing your organizations and opening an invitation all happen before an organization is known. With none set, every table looks empty. The API and worker refuse to start if `DATABASE_URL` uses a role that skips row-level security.

Supabase gives its browser roles access to new tables by default. The first migration takes that away.

**Roles**

| | Owner | Finance | Project lead | Member |
|---|---|---|---|---|
| Add receipts | Yes | Yes | Yes | Yes |
| See charges | All | All | Own projects | Own receipts |
| See and edit projects, clients and budgets | Yes | Yes | Own projects | No |
| Approve and split | Yes | Yes | Own projects | No |
| Rules, month close, exports | Yes | Yes | No | No |
| Members, billing, deletion | Yes | No | No | No |

Only owner and member are built so far, and only those two can be given in an invitation. From Phase 1, a member adding a receipt may see the names of active projects, but never budgets, fees or spend.

A member sees only the receipts they added, and only the vendors on those. Everything else answers `404`, as if it did not exist. If they add a file that a colleague already added, they are told so without any detail. Their vendor corrections change only their own receipt and teach nothing.

**Invitations.** The token sits after the `#` in the link and travels in request bodies, so it never reaches a server log. The owner copies a link and sends it. The token is random, shown once, and only its hash is stored. A link works once, expires after 7 days, and can be revoked. It is accepted only by a signed-in user whose token carries the invited email address, compared without case. Creating, accepting and revoking each write an audit event.

That email check proves something only when Supabase's **Confirm email** is on. It is off in development, so anyone holding a link could sign up with the invited address. It must be on before real customers.

**Files.** Accept PDF, JPEG, PNG and WebP up to 10 MB. Check the content, not the extension. Limit pages and pixel size before rendering. Serve only through signed URLs that expire after five minutes. The bucket is private and has the same size and type limits. 60 files an hour per person, counted in the database. Card-like numbers are masked before any text or file name is saved.

**Public link (`make share`).** Tailscale Funnel publishes only port 8080, the web app, which passes `/v1` to the API and sign-in and signed storage links to Supabase. When the API has `SIGN_UP_EMAILS_FILE` and that file exists, a person it has never seen is refused with `403 not_on_the_list` unless their email is in the file. `make share` writes the file before the link opens; `make share-stop` takes the link down and removes it.

**Ask.** The four suggested questions are answered by code. Other questions go to the reader model with a block of the company's own figures, with no tools; the answer is shown only if every number in it appears in those figures. Calls are counted in the spending file.

**Also required:** rate limits on upload, sign-in and questions; a monthly LLM spending limit per organization; CORS limited to known origins; security headers; CSV exports that neutralize cells starting with `=`, `+`, `-` or `@`; logs without receipt text, tokens or names.

## Testing

| Level | Covers |
|---|---|
| Domain, with Hypothesis | Splits always add up; matching is stable; money never becomes a float |
| API, against real Postgres | Permissions, tenant separation, idempotency, closed months |
| AI evaluation | Scores against `expected.json`, saved per prompt version |
| Playwright | Upload to approval, import to match, split to client statement |

LLM calls in normal tests replay recorded responses. Only `make eval` calls a real model.

## Deployment

1. **Local:** web, API and worker through `make dev`, using the development Supabase project.
1. **Demo on the Mac** (`make demo`, Phase 4C): Supabase runs locally from `demo/supabase/config.jsonc` with only Postgres, Auth (ES256 signing key in the git-ignored `demo/supabase/signing_keys.json`), Storage and its gateway; the Data API, Studio, Realtime, mail, edge functions and analytics are off. The web app is a production build in `apps/web/.next-demo` and is the one address, `http://localhost:8080`: with `NEXT_PUBLIC_SAME_ORIGIN=1` it passes `/v1` to the API and `/auth/v1` (not admin) and the two signed storage paths to the local gateway, and the API hands out storage links under `/storage/v1` (`STORAGE_LINK_BASE`). The database role, migrations and row-level security are the same as online. `SPENDPILOT_ENV_FILE` points the API, worker and web at `demo/.env.demo`. Docker Desktop publishes the database (54322) and gateway (54321) ports on every network and the local keys are well known, so `make demo-lock` blocks them for other computers with a macOS firewall rule.
2. **GitHub:** private repository. CI runs `make check` on every pull request. Protect `main`.
3. **Web on Vercel:** root directory `apps/web`. Preview deployments use the staging API.
4. **API and worker on Render:** one Docker image, two start commands. Run migrations as a release step.
5. **Two Supabase projects:** staging and production. Never share one between them.

A free web service may sleep when idle, which would spoil a live demo. Check Render's current plans, and either pay for the demo period or open the app a few minutes early.

Before real customers: error tracking, uptime checks, a tested backup restore, a privacy policy, and a data processing agreement with OpenAI. Also turn on **Confirm email** in Supabase, with a proper email service behind it.
