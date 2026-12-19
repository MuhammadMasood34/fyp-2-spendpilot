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

## Security

- **Companies never see each other's data.** Every query filters by company in code, and Postgres row-level security enforces it again with a database role that cannot bypass it. A test for every endpoint (`tests/test_separation.py`, 160+ cases) shows that company A cannot see or change company B's data, and gets the same answer as for something that doesn't exist.
- Roles: owners see everything; employees add receipts and see only their own.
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

Most missed matches had bank text with nothing of the vendor's name in it. The matcher was not tuned on the seeds it was measured on.

## Limits

- Tested only on made-up data. Real receipts and bank exports will be messier.
- One bank statement format family (CSV). No direct bank connection.
- The Finance and Project lead roles are designed but not built; only Owner and Employee exist.
- Ask answers the four suggested questions by code. Other questions use AI, and an answer is shown only if every number in it is in the company's data, so some correct answers are refused.
- No receipts by email yet.
- The redesigned screens were checked by clicking through each one, not by a full automated browser suite.
- Runs as a local demo; cloud deployment is designed but postponed.
