# SpendPilot: evaluation brief

Final-year project, December 2026. Two pages.

## The problem

Small software houses pay for many tools, often in dollars from a rupee card, and bill some of those costs to clients. Receipts sit in inboxes, the bank statement shows different amounts (exchange rate and card fees), and nobody knows which project a cost belongs to. At month end someone matches it all by hand.

SpendPilot runs on one rule: **everything starts with a receipt.** A receipt is read by AI, matched to its bank payment, and split across client projects. A bank payment with no receipt is never counted until a person adds the receipt or says "I don't have it". Then each client gets a bill, with the company's fee added.

## Architecture

```
 Browser (Next.js, TypeScript)
    │  sign-in token on every request
    ▼
 FastAPI (Python) ──── Postgres (Supabase) ── row-level security per company
    │                       ▲
    │ job queue in Postgres │
    ▼                       │
 Worker ── reads receipts with OpenAI (no tools, store=false) ── code checks every answer
    │
 Private file storage (signed links that last 5 minutes)
```

- Money is always a whole number of paisa or cents plus a currency code. No floating point anywhere, including the browser and JSON.
- The bank charge is the cost that is booked; the receipt explains it, and the gap is recorded as a card or exchange fee.
- Every change to a charge, split, match or rule writes an audit event in the same database transaction. Team shows it as plain history.

## How reading works

1. The file's real type and size are checked from its content, and card-like numbers are masked.
2. A small model (`gpt-6-luna`) reads it into a fixed form: vendor, date, currency, total, tax, lines, and for each field the exact text it saw.
3. Code checks the reading: lines and tax add up to the total, the date is plausible, the currency is known, and it isn't a copy of an earlier file. If a check fails, a stronger model (`gpt-6.1-terra`) reads it again. Fields that still disagree are shown to a person.
4. Text inside a receipt is treated as data. A test invoice that tells the AI to approve it (`12-untrusted-invoice.pdf`) stays unapproved.

**The model proposes; code decides; a person saves.** No model approves, pays, deletes or writes to the database.

## How matching and splitting work

- Matching uses no model. Each receipt and bank charge get a score from amount (after the day's exchange rate and a card-fee allowance), date, and the vendor's name in the bank text. The best set of pairs is chosen for the whole month at once, so one charge is never given to two receipts. A match is "confident" only if no other charge or receipt could also fit.
- Nothing is confirmed automatically. When two payments could fit, the app asks "Which payment is this?"
- A cost is split by projects named on the receipt lines, a remembered choice for that vendor, or a person's taps. Shares are worked out with the largest remainder method, so the parts always add up to the exact total.

## Client payments, invoices and checks (added 20 December)

A project's client bill becomes a numbered invoice with a PDF. Clients pay by bank transfer or a payment app and send a screenshot. The app reads the screenshot with the same pipeline, then **code, not AI,** looks for the money on the bank statement: same currency, exact amount, within 3 days, and the transaction ID or sender when the bank shows one. Only a bank row can mark a payment as arrived or an invoice as paid, and one bank row can settle only one payment (enforced in the database). Every receipt and screenshot also gets a short check ("No problems found" or "Check this", with reasons), and outgoing bank payments are checked by six plain rules. The app never says "fake"; it says what it found and what to do, and a person decides.

**Why we trust the bank, not the picture.** A screenshot is easy to edit; the demo shows one where the amount was typed over, and the AI look at the image did not notice. A bank statement comes from the bank. So the picture only tells us what to look for; the bank row decides. A screenshot can never mark an invoice as paid (`tests/test_invoices.py`).

**Why rules, not a trained model, for odd payments.** We have no real history of bad payments to learn from: too little data to train anything honestly. Rules also explain themselves. Each flag shows real numbers, such as "Rs 48,000. You usually pay this seller about Rs 19,500", so a person can judge it in seconds, and every limit sits in one file (`apps/api/app/domain/payment_check.py`). Each rule is tested just above and just below its limit. On the sample company's normal payments, 0 were flagged by mistake; the 3 flags are the 3 planted examples.

**Limits of these checks.** The limits (3 days, 2× the usual amount, 1.5× the highest, 3 a day, 80% of budget) are starting values, not tuned on real cases. The receipt check's signs (editing software, a PDF saved again, an AI look at fonts and spacing) are hints: two weak signs are needed, and a clean-looking edit can pass them, as the demo shows. Error Level Analysis and copy-paste detection were left out: copy-paste detection missed edits after JPEG saving and gave false matches on clean digital PDFs (details in `docs/FAKE-CHECK.md`). Cancelled subscriptions are not checked, because the app does not record cancelling.

## Approvals between people (added 27 December)

Requests such as "Diesel for delivery van, Rs 18,500" move between people and departments inside the app instead of by email. A request sent to a department reaches everyone in it, and the first to act decides; the row is locked and its version checked, so two people can't both decide. Approving can add another layer (HR to Logistics to Finance). Nobody approves their own request, a rejection needs a reason, and a finished request can't change: the app refuses, and a database trigger refuses again. Only the sender, the people and departments it reached, and the owner can see it. Every step is kept as a timeline and in the audit history. An approval never creates or pays a cost; a linked receipt is only a reference. No AI is used, and an attached file is never read by AI.

## Security

- **Companies never see each other's data.** Every query filters by company in code, and Postgres row-level security enforces it again with a database role that cannot bypass it. A test for every endpoint (`tests/test_separation.py`, 160+ cases) shows that company A cannot see or change company B's data, and gets the same answer as for something that doesn't exist.
- Roles: owners see everything; employees add receipts, ask to be paid back, and see only their own.
- Every new table (client payments, receipt checks, payment flags, pay-backs, departments and approvals) has the company column and row-level security, and is in the separation tests.
- The sample company's three made-up logins can use only that sample company, and never see a real person's name or email: real people show as "Company owner". Their password is read from a server setting and never stored in the code.
- Receipts are stored privately and shown through short-lived links. Uploads are limited in size, type and number per hour.
- AI keys exist only on the server. AI spending has a hard limit; the whole project has used about $0.55 of its $2 budget.
- Spreadsheet downloads can never run as formulas. The public demo link lets only listed emails sign up.

## Results already measured

**All test data was made by us:** 12 fictional receipts with known answers (`sample-data/expected.json`), and 500 generated receipt and bank-charge pairs from fixed random seeds. No real customer data was used. These results were saved during development and were not run again for this brief.

| What | Result |
|---|---|
| Reading the 12 sample receipts | 60 of 60 key fields right, every line right; the photographed copy of a ride flagged as a duplicate |
| Reading 48 deliberately damaged copies (blurred and darkened) | 182 of 240 key fields right. Every wrong date and total was flagged for a person, not saved silently |
| Matching the samples | 7 of 7 right |
| Matching 500 generated pairs, seed 20261217 | 98.8% precision, 85.8% recall, 100% of confident matches right |
| Matching, unseen seed 20261218 | 99.3% precision, 87.8% recall, 100% of confident matches right |
| Matching, unseen seed 20261219 | 99.5% precision, 85.8% recall, 100% of confident matches right |
| Cost of reading | about $0.001 per receipt; 1,000 receipts cost about $1 |
| Automated tests (before this week's redesign) | 746 API tests and 104 web tests passing |
| Automated tests (20 December, feature freeze) | 922 API tests and 73 web tests passing |
| Automated tests (27 December, with approvals) | 997 API tests and 77 web tests passing |

Most missed matches had bank text with nothing of the vendor's name in it. The matcher was not tuned on the seeds it was measured on.

## Limits

- Tested only on made-up data. Real receipts and bank exports will be messier.
- One bank statement format family (CSV). No direct bank connection.
- The Finance and Project lead roles are designed but not built; only Owner and Employee exist. Departments are only for approvals: they don't change what anyone can see or do elsewhere.
- Ask answers the four suggested questions by code. Other questions use AI, and an answer is shown only if every number in it is in the company's data, so some correct answers are refused.
- Receipts by email work with one Gmail inbox and attached files only.
- The redesigned screens were checked by clicking through each one, not by a full automated browser suite.
- Runs as a local demo; cloud deployment is designed but postponed.
