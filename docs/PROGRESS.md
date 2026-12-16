# Progress

Last updated: 17 December 2026.

**A new session starts here.** Read this file, then `CLAUDE.md`, `docs/` and `sample-data/README.md`.

## Where things stand

- **Current phase:** Phase 0 is finished and committed locally. Nothing has been pushed.
- **Next action:** Phase 1 needs the owner's approval of its plan, including the choice of OpenAI models, before any work starts.
- **Supabase:** `.env` is filled in. Both migrations are applied to the development project, which holds a few test accounts ending in `@example.com`. Confirm email is off there.

How Phase 0 was checked:

- `make check` passes.
- The main protections were broken on purpose, one at a time, and a test failed each time. Two tests that did not notice were repaired.
- On 17 December the whole path was run in Chrome against the real Supabase project: 36 checks, from sign-up to a second person joining by invitation, at 1440, 800 and 390 pixels, in light and dark, beside the prototype. The audit trail matched every action.
- The same path passed on a production build, against a local stand-in for Supabase sign-in.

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

## Phase 0: approved plan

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

## Setup the owner still has to do

All of this was done by 17 December 2026. It is kept here for a new machine or project.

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

Use the Session pooler, not the Transaction pooler, because the job queue needs it. Leave `NEXT_PUBLIC_API_URL` and `CORS_ORIGINS` as they are. The OpenAI key and models are not needed until Phase 1.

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

## Known problems

- The GitHub Actions workflow cannot be tested until the owner agrees to push. Until then, `make check` is run locally.
- A client's name and default markup can be edited through the API, but there is no screen for it yet. It is needed by Phase 3.
- `SplitBar` is built and tested but not used on a screen until Phase 3.
- The content security policy still allows inline scripts, which Next.js needs until nonces are added. Tighten it in Phase 8.
- Starlette's test client warns that it prefers a package called `httpx2`. It is not on the approved list, so that one warning is silenced.
- The API feels slow on the owner's Mac, about a second per request. Each trip to the Supabase project takes about 170 ms and a request makes several. It should be much faster when the API is hosted in the same region as the database, so choose the Render region to match. Phase 1 polls every second, so reduce the trips per request there first.
