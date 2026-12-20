# SpendPilot

Receipts in, project costs out. SpendPilot reads receipts, matches them to bank charges, and splits each cost across the client projects that caused it. It is built for software houses and agencies.

Phases 0 and 1 are built: accounts, organizations, projects and invitations, and an Inbox that reads receipts, checks them and finds duplicates. Bank statements come next. See `docs/PROGRESS.md` for the current state.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 24, pnpm and make.

```bash
make install
cp .env.example .env    # then fill it in, see docs/PROGRESS.md
make doctor             # says which value is wrong, without showing it
make migrate
make dev                # http://localhost:3000
```

`make check` runs every lint, type check and test. It needs Docker but no `.env`.

For an AWS demo deployment, see [Deploy SpendPilot on EC2](deploy/README.md).

## What is here

| Path | What it is |
|---|---|
| `apps/web` | The web app: Next.js |
| `apps/api` | The API and the background worker: FastAPI |
| `design/prototype.html` | Clickable UI with sample data. Open it in a browser. This is how the product should look and behave. |
| `design/tokens.css` | Colors, type and spacing, ready for Tailwind v4 |
| `docs/PRODUCT.md` | Every feature, marked Demo, Launch or Later |
| `docs/ARCHITECTURE.md` | Stack, data model, API, jobs, security, deployment |
| `docs/AI.md` | Extraction, matching, splitting, the assistant, and how to measure them |
| `docs/DESIGN.md` | UI rules taken from studying Cursor's site and app |
| `docs/ROADMAP.md` | Ten phases, each with a prompt to paste |
| `sample-data/` | 12 fictional receipts, a bank statement and the correct answers |
| `CLAUDE.md` | Rules Claude Code reads in every session |

## Build the next phase

1. Start Claude Code in this folder. It reads `docs/PROGRESS.md` first.
2. Read its plan before you approve it. Never paste keys into a chat.
3. When a phase is finished, run `/finish-phase`.

The demo is ready at the end of Phase 4.

## Accounts you need

| When | Account | Why |
|---|---|---|
| Phase 0 | Supabase | Postgres, sign-in, file storage |
| Phase 1 | OpenAI API | Reading receipts |
| Phase 4 | GitHub, Vercel, Render | Hosting the demo |
| Phase 7 | An inbound email provider | Receipts by email |
| Phase 8 | A payment provider that pays out in your country | Charging customers. Check this early. |
