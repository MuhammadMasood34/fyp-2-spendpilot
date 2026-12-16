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

Files go straight from the browser to a private bucket through a short-lived signed upload URL. This keeps large files out of the API.

## The life of a receipt

| Status | What happens |
|---|---|
| `uploaded` | File stored, type and size checked from its content, SHA-256 computed |
| `reading` | Worker renders pages and calls the model |
| `checking` | Arithmetic, dates, currency, duplicates |
| `matching` | Candidate charges scored, best one proposed |
| `ready` or `needs_check` | Waits for a person |
| `approved` | Match, split and audit event saved in one transaction |
| `duplicate`, `rejected`, `failed` | Ends here. A failed receipt can be retried. |

Jobs can run twice without harm: each is keyed by document and step. Each step writes a `document_event`, and the UI's step trace reads those.

## Data model

All tables have `id uuid`, `created_at` and, except `users` and `fx_rates`, `org_id uuid not null`. Money is `bigint` in minor units with a `char(3)` currency.

Editable tables also have `version integer not null default 1`. Every edit adds one, and the API uses it to refuse stale edits. `projects` and `clients` have it from Phase 0; later editable tables get it when they are built. On `extractions` and `split_sets`, `version` instead numbers the attempts or the history, because their contents never change once written.

| Table | Important columns |
|---|---|
| `users` | `auth_id`, `name`, `email` |
| `organizations` | `name`, `base_currency`, `timezone`, `plan` (its own `id` is the tenant) |
| `memberships` | `user_id`, `role` |
| `invitations` | `email`, `role`, `token_hash`, `expires_at`, `accepted_at`, `revoked_at`, `invited_by` |
| `clients` | `name`, `default_markup_bp`, `version` |
| `projects` | `client_id` (null for internal), `name`, `budget_minor`, `monthly_fee_minor`, `headcount`, `color_slot`, `archived_at`, `version` |
| `vendors` | `name`, `category`, `aliases text[]` |
| `documents` | `storage_path`, `sha256`, `image_hash`, `source`, `uploaded_by`, `status` |
| `document_events` | `document_id`, `step`, `message`, `duration_ms` |
| `extractions` | `document_id`, `version`, `provider`, `model`, `prompt_version`, `fields jsonb`, `confidence jsonb`, `input_tokens`, `output_tokens`, `cost_micros` |
| `receipts` | `document_id`, `vendor_id`, `issued_on`, `currency`, `total_minor`, `tax_minor`, `invoice_number`, `kind` (receipt, invoice, credit note) |
| `receipt_lines` | `receipt_id`, `text`, `amount_minor`, `suggested_project_id` |
| `accounts` | `name`, `currency`, `last4`, `holder_user_id` |
| `statement_imports` | `account_id`, `file_sha256`, `mapping jsonb`, `row_count`, `new_count` |
| `charges` | `account_id`, `vendor_id`, `posted_on`, `description`, `amount_minor`, `currency`, `base_amount_minor`, `fx_rate_used`, `fee_minor`, `category`, `fingerprint`, `period_id` |
| `fx_rates` | `date`, `from`, `to`, `rate numeric(18,8)`, `source` |
| `matches` | `receipt_id`, `charge_id`, `matched_minor`, `score`, `reasons jsonb`, `state`, `decided_by` |
| `split_sets` | `charge_id`, `version`, `method`, `rule_id`, `reason`, `is_current` |
| `split_lines` | `split_set_id`, `project_id`, `share_bp`, `amount_minor`, `billing` (billable, included, internal) |
| `rules` | `priority`, `conditions jsonb`, `split jsonb`, `enabled` |
| `subscriptions` | `vendor_id`, `interval`, `expected_minor`, `next_on`, `seats`, `seats_used`, `accepted_price_minor` |
| `client_statements` | `project_id`, `period`, `state`, `markup_bp`, `total_minor`, `share_token_hash` |
| `client_statement_lines` | `statement_id`, `split_line_id` |
| `periods` | `month`, `state` (open, closed), `closed_by` |
| `audit_events` | `actor_id`, `action`, `entity`, `entity_id`, `before jsonb`, `after jsonb` |
| `idempotency_keys` | `user_id`, `key`, `endpoint`, `request_hash`, `status_code`, `response jsonb`, `expires_at` |

A project with no `client_id` is internal. Project amounts are in the organization's `base_currency`. `color_slot` is 1 to 3: the first three active client projects get one, every other project has none and shows as gray. Archiving frees the color for the next project. A restored project gets a free color, or comes back gray if none is left.

Constraints the database must enforce:

- A current split set's lines add up to the charge's `base_amount_minor` and to 10,000 basis points (deferred trigger).
- One current split set per charge (partial unique index).
- `unique (account_id, fingerprint)` on charges. The fingerprint includes date, description, amount, and an occurrence number, so two identical real charges on one day both survive.
- `unique (org_id, sha256)` on documents.
- A split line appears in at most one issued client statement.
- No insert or update on charges, splits or matches in a closed period.
- `audit_events` accepts inserts only.
- `unique (org_id, user_id, key)` on idempotency keys.
- `unique (token_hash)` on invitations.
- A project's client belongs to the same organization: a foreign key on `(org_id, client_id)`.
- `unique (org_id, color_slot)` on projects, only where a color is set. Any number can have none.

Use expected price ranges and dates from `subscriptions` to detect a price change. Do not overwrite the accepted price until a person accepts the new one.

## API

REST under `/v1`. The organization comes from an `X-Org-Id` header, checked against membership on every request.

| Area | Endpoints |
|---|---|
| People | `GET /me`, `POST /organizations`. These two need no `X-Org-Id`. |
| Clients | `GET, POST /clients`, `PATCH /clients/{id}` |
| Invitations | `GET, POST /invitations`, `POST /invitations/{id}/revoke`; with a link and no `X-Org-Id`: `POST /invitations/preview`, `POST /invitations/accept` |
| Documents | `POST /documents/upload-url`, `POST /documents`, `GET /documents`, `GET /documents/{id}`, `GET /documents/{id}/events`, `POST /documents/{id}/retry` |
| Review | `PATCH /receipts/{id}`, `POST /receipts/{id}/approve`, `POST /documents/{id}/resolve-duplicate` |
| Bank | `POST /statements/preview`, `POST /statements/import`, `GET /charges`, `GET /charges/{id}` |
| Matches | `GET /charges/{id}/candidates`, `POST /matches`, `DELETE /matches/{id}` |
| Splits | `PUT /charges/{id}/split`, `GET /charges/{id}/split-history`, `POST /splits/preview` |
| Projects | `GET, POST /projects`, `GET, PATCH /projects/{id}`, `GET /projects/{id}/summary`, `POST /projects/{id}/statements` |
| Rules | `GET, POST /rules`, `PATCH /rules/{id}`, `POST /rules/{id}/preview` |
| Overview | `GET /overview`, `GET /needs-attention` |
| Later phases | `/subscriptions`, `/periods`, `/ask`, `/members`, `/exports` |

- Generate the TypeScript client from the OpenAPI schema. Do not write response types by hand.
- Money in JSON is always `{"amount_minor": 120000, "currency": "USD"}`. A float is refused.
- Lists use cursor pagination.
- Errors are `{code, message, field?}`. The message is safe to show.
- Creating requests accept an `Idempotency-Key`. The key is saved in the same transaction as the change. A repeat with the same body returns the first response; the same key with a different body gets `409`. Keys last 24 hours. A saved response never holds an invitation token, so a repeated invitation request returns `token: null`.
- A request's transaction commits before its response is sent, so a success always means it was saved.
- Edits send the version they were based on. A stale version gets `409`, so two reviewers cannot overwrite each other.
- For live progress, poll document events every second while a document is processing. Move to server-sent events only if polling becomes a problem.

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

**Invitations.** The token sits after the `#` in the link and travels in request bodies, so it never reaches a server log. The owner copies a link and sends it. The token is random, shown once, and only its hash is stored. A link works once, expires after 7 days, and can be revoked. It is accepted only by a signed-in user whose token carries the invited email address, compared without case. Creating, accepting and revoking each write an audit event.

That email check proves something only when Supabase's **Confirm email** is on. It is off in development, so anyone holding a link could sign up with the invited address. It must be on before real customers.

**Files.** Accept PDF, JPEG, PNG and WebP up to 10 MB. Check the content, not the extension. Limit pages and pixel size before rendering. Serve only through signed URLs that expire in minutes.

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
2. **GitHub:** private repository. CI runs `make check` on every pull request. Protect `main`.
3. **Web on Vercel:** root directory `apps/web`. Preview deployments use the staging API.
4. **API and worker on Render:** one Docker image, two start commands. Run migrations as a release step.
5. **Two Supabase projects:** staging and production. Never share one between them.

A free web service may sleep when idle, which would spoil a live demo. Check Render's current plans, and either pay for the demo period or open the app a few minutes early.

Before real customers: error tracking, uptime checks, a tested backup restore, a privacy policy, and a data processing agreement with OpenAI. Also turn on **Confirm email** in Supabase, with a proper email service behind it.
