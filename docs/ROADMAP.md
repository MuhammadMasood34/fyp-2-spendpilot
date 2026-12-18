# Roadmap

Ten phases. **The demo is ready after Phase 4.** Everything before that line serves the demo.

For each phase: start a new Claude Code session, switch to plan mode, paste the prompt, read the plan, approve it, then run `/finish-phase` at the end. A phase is done only when you have tried its "Done when" list yourself.

---

## Phase 0: Foundation

```
Read CLAUDE.md, docs/ARCHITECTURE.md and docs/DESIGN.md. Plan Phase 0.

Build the monorepo: apps/web and apps/api, a Makefile with the commands listed in CLAUDE.md, linting, type checks, and a GitHub Actions workflow that runs make check.

API: settings, health endpoint, database session, Alembic, Supabase token verification, and the tables users, organizations, memberships, invitations, projects, clients and audit_events. Add row-level security with a restricted database role, as ARCHITECTURE.md describes. Set up the Procrastinate worker with one test job.

Web: sign up, sign in, create an organization, and the app shell with its sidebar. Build the base components from DESIGN.md using design/tokens.css. Match design/prototype.html.

Write tests proving one organization cannot read another's projects, once through the API and once directly against row-level security.
```

Done when: you can sign up, create an organization, add a project, and see the shell in light and dark.

## Phase 1: Receipts in, data out

```
Read docs/AI.md and the receipt lifecycle in docs/ARCHITECTURE.md. Plan Phase 1.

Build upload through signed URLs, the document pipeline in the worker, the reader interface with one provider, all the checks in AI.md, and duplicate detection. Store document_events and show them as the step trace.

Build the Inbox with three panes like the prototype: list, document viewer, review panel with editable fields and confidence. The viewer must show the real file.

Add make eval for extraction, using sample-data/expected.json. Add a test that 12-untrusted-invoice.pdf does not change any behavior.
```

Done when: all 12 sample files can be uploaded, their trace shows real steps, the duplicate ride is caught, and `make eval` prints a score.

## Phase 2: Bank statement and matching

```
Read the Matching section of docs/AI.md. Plan Phase 2.

Build CSV import with a preview and column mapping that is remembered per account. Importing the same file twice must add nothing. Build exchange rates with a stored source and date.

Write domain/matching.py test-first, including foreign currency with a card fee and the overall assignment step. Show the match and its reason in the review panel, with other candidates to choose from. Build the Transactions screen with search, filters and a detail drawer.

Extend make eval to report match precision and recall.
```

Done when: after importing `bank-statement.csv`, the Cloudharbor and Modelyard invoices match with the card fee explained, the smaller Modelyard decoy is not used, and unmatched charges are listed.

The two Saddar Print Works receipts share one payment. That case is built in Phase 5, so it may stay unmatched here.

## Phase 3: Projects and splits

```
Read the Splitting section of docs/AI.md. Plan Phase 3.

Write domain/splits.py test-first with property tests. Build the split editor: percentage, amount, equal, headcount and by receipt line. Build suggested splits with their source, approval in one transaction with an audit event, undo, split history, and rules with "Always split this vendor this way".

Build Projects: the list, the project page with budget, spend and forecast, and the client statement with markup and CSV export. The forecast counts subscriptions once and projects only the rest.
```

Done when: you can go from an uploaded receipt to a client statement, every split adds up exactly, and a rule applies itself to the next charge.

## Phase 4: Demo

**Split by the owner on 19 December 2026.** Phase 4A finishes the app; its approved plan is in `docs/PROGRESS.md` and replaces the prompt below where they differ. Phase 4B is deployment with Docker on AWS instead of Render and Vercel, and is not started until the owner says so.


```
Read docs/DESIGN.md and compare every screen with design/prototype.html at 1440, 800 and 390 pixels wide, in both themes. Plan Phase 4.

Build the Overview: the opening statement, the question box accepting receipts, the running total against last month, the Needs you list, and the project bars. Leave the question input out until Phase 6. Do not ship a fake one.

Build the sample workspace created on sign-up and a one-click reset for it. Finish the loading, empty, error and no-permission states. Add a Playwright test for the whole demo path below.

Then prepare deployment: Dockerfile, Render and Vercel configuration, and a deployment guide. Do not deploy or push without asking me.
```

Done when: the demo path runs on the hosted version, twice in a row, from a phone and a laptop.

### The demo path

1. Open the Overview. Read the opening sentence aloud.
2. Drop in the blurry restaurant photo. Let the steps appear.
3. If the total is read wrongly, show the check that catches it. If it is read correctly, show the arithmetic check passing.
4. Open the dollar invoice. Show the rupee charge, the rate and the card fee explained. **This is the moment to slow down.**
5. Split it by API key. Tick "Always split this way". Approve.
6. Open the client project. Show the cost arrive, then open the client statement.
7. Upload the second ride receipt. Show the duplicate caught.

Record a video of a good run. If the internet or the model fails on the day, play it.

---

## Phase 5: Subscriptions and month close

```
Plan Phase 5 from sections 3, 6 and 8 of docs/PRODUCT.md.

Detect subscriptions from repeated charges. Build renewals, price changes that a person accepts, seats, and overlapping tools. Build refunds, and one payment covering several receipts. Build the month close checklist, locking, and corrections that post to the open month. Enforce the lock in the database too.
```

Done when: the Pixelbench price rise is flagged, the Saddar payment matches both receipts, the Textloom refund is handled, and a closed month refuses edits.

## Phase 6: Ask

```
Read "The assistant" in docs/AI.md. Plan Phase 6.

Build the read-only tools, the tool-calling loop with limits on steps and cost, the check that every figure came from a tool, citations, and proposals with an Apply button. Add the question input to the Overview and open it with Cmd+K or Ctrl+K.

Write an evaluation set of 40 questions with known answers, including 10 that cannot be answered and 5 that try to reach another organization's data.
```

Done when: no answer contains a figure that is missing from the data, and all 5 attempts to cross organizations fail.

## Phase 7: Team and channels

```
Plan Phase 7 from sections 1 and 8 of docs/PRODUCT.md.

Build the four roles, approval limits, reimbursements, petty cash, missing-receipt reminders, the weekly digest, and receipts by email. Email handling must verify the provider's signature, accept known senders only, and hold anything else for review.
```

Done when: a member forwards a receipt by email, a project lead approves it, and the member sees it as reimbursable.

## Phase 8: Ready for customers

```
Plan Phase 8 from section 9 of docs/PRODUCT.md and the Security section of docs/ARCHITECTURE.md.

Build plans and usage limits, billing behind an interface, data export and deletion, accounting exports, error tracking, uptime checks, and a tested restore from backup. Then review the whole codebase against the Security section and report every gap before fixing any.
```

Done when: a stranger can sign up, pay in test mode, use the product, and delete their data.

## Phase 9: Research report

```
Read "Measuring it" in docs/AI.md. Plan Phase 9.

Build the generator for matching pairs with a fixed seed and a training and test split. Run all three matchers and at least two extraction models. Write the results to docs/EVALUATION.md with the failures, the method and the exact versions used. Report what the numbers show, even if a target was missed.
```

Done when: someone else can rerun the evaluation and get the same matching numbers.

Start this phase early if the project deadline is close. It is the part that will be graded as research.

---

## If time runs short

Cut in this order: Phase 8, Phase 7, Phase 6, then Phase 5. Never cut tenant separation, exact splits, or the evaluation.
