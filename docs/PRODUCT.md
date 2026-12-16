# Product

## The one-line pitch

Know what every client project really costs, without anyone filling in a spreadsheet.

## Who it is for

Software houses and agencies of 5 to 50 people that pay for tools in dollars, often from a local-currency card, and work on several client projects at once.

| Person | Wants |
|---|---|
| Founder | To know which projects make money and what can be billed to clients |
| Finance lead | To close the month without chasing receipts |
| Project lead | To stay inside the project's budget |
| Developer | To hand over a receipt in seconds and forget it |

## What makes it different

Receipt scanning and card matching are common. These four are the reason to choose SpendPilot:

1. **Splits are the center of the product.** Every cost ends up on a project, by percentage, amount, receipt line, headcount, hours or usage.
2. **It understands a dollar invoice paid from a rupee card.** It explains the exchange rate and the card fee instead of reporting a mismatch, then charges the fee to the right project.
3. **It knows how software houses spend.** API keys, cloud tags, seats and domains all point to projects, so most splits can be suggested.
4. **It shows its work.** Every match and answer links to the receipt and the charge behind it.

## Features

**Demo** is built by the end of Phase 4. **Launch** is needed for paying customers. **Later** should wait until customers ask.

### 1. Getting receipts in

| Feature | When |
|---|---|
| Upload or drop PDFs and photos, several at once | Demo |
| Phone camera through the browser | Demo |
| Duplicate detection: same file, similar image, or same vendor, date and amount | Demo |
| A private email address per organization for forwarding receipts | Launch |
| One file holding several receipts is separated automatically | Launch |
| WhatsApp number: send a photo, get a reply with the project to confirm | Later |
| Gmail and Outlook search for invoices, with permission | Later |

### 2. Reading them

| Feature | When |
|---|---|
| Vendor, date, total, tax, currency, invoice number and every line | Demo |
| Confidence per field; unsure fields are highlighted on the receipt | Demo |
| Arithmetic check: lines plus tax must equal the total | Demo |
| A suggested correction when the lines or the bank disagree with the total | Demo |
| Vendor cleanup, so `MODELYARD* API USAGE` becomes Modelyard AI | Demo |
| Learns from corrections, per organization | Launch |
| Urdu and mixed-language receipts | Launch |
| Credit notes and refunds | Launch |

### 3. Matching to the bank

| Feature | When |
|---|---|
| Import any bank's CSV, map columns once, remember the mapping | Demo |
| Importing the same statement twice adds nothing | Demo |
| Match by amount, date, vendor and currency, with the reason in plain words | Demo |
| Exchange rate and card fee explained and recorded | Demo |
| Charges with no receipt, and receipts with no charge | Demo |
| One payment covering several receipts, and the reverse | Launch |
| Automatic reminder to the cardholder for a missing receipt | Launch |
| PDF bank statements | Launch |
| Direct bank connections | Later |

### 4. Splitting across projects

| Feature | When |
|---|---|
| Split by percentage, fixed amount, equal shares or headcount | Demo |
| Split by receipt line, so each line goes to its own project | Demo |
| Suggested split with a stated reason | Demo |
| Rules: "Always split OpenAI this way" | Demo |
| Change a past split, with history kept | Demo |
| Split by API key or cloud tag | Launch |
| Split by hours from a timesheet import | Launch |
| Spread overhead such as rent across projects at month end | Launch |
| Preview what a new rule would change before saving it | Launch |

### 5. Projects and clients

| Feature | When |
|---|---|
| Budget, spend, forecast and every cost per project | Demo |
| Client statement: billable costs, markup and total | Demo |
| Mark a cost as billable, included in the fee, or internal | Launch |
| Statement as PDF with receipts attached, and a read-only client link | Launch |
| Never bill the same cost twice | Launch |
| Fee left after costs, with salaries optional | Launch |
| Alert before a project passes its budget | Launch |

### 6. Subscriptions and AI spend

| Feature | When |
|---|---|
| Find subscriptions from repeated charges | Launch |
| Renewal calendar and price-change alerts | Launch |
| Unused seats, entered by hand or imported | Launch |
| Two tools that do the same job | Launch |
| Cost per project for AI usage, from usage exports | Launch |
| Trials about to turn into paid plans | Later |
| Usage spike alert within a day, through provider APIs | Later |

### 7. Asking questions

| Feature | When |
|---|---|
| One box that takes a question or a receipt | Demo: receipts only. Questions in Phase 6. |
| Answers with the charges they came from | Launch |
| "Why is spend up?" compared with last month | Launch |
| "Split Zoom between Harbor and Souk" shown as a proposal to apply | Launch |
| Monthly summary written for the founder | Launch |
| "What if we drop five seats?" | Later |

### 8. Control

| Feature | When |
|---|---|
| Roles: owner, finance, project lead, member | Demo: owner and member. All four at Launch. |
| Audit history on every charge | Demo |
| Month close checklist, then lock | Launch |
| Approval limits by amount, category or project | Launch |
| Reimburse staff who paid from their own pocket | Launch |
| Petty cash | Launch |
| Policy checks that explain themselves | Launch |
| Accountant access across several companies | Later |

### 9. Running it as a SaaS

| Feature | When |
|---|---|
| Several organizations per user, invitations | Demo |
| Sample workspace on sign-up, so the product is never empty | Demo |
| CSV export of everything | Demo |
| Plans, usage limits, billing | Launch |
| Weekly digest and notification settings | Launch |
| Export formats for QuickBooks and Xero | Launch |
| Delete or export all company data | Launch |
| Public API and webhooks | Later |

## Not doing

Moving money, issuing cards, filing taxes, or giving tax advice. The approved proposal excludes live payments, tax filing and bank connections from the first release. Keep that boundary.

## Changes from the approved proposal

Two things differ from the proposal, so tell your supervisor:

- Project splitting is now central. The proposal mentions projects only as a filter.
- Matching with exchange rates and card fees is added to the research question. It makes the question stronger, because exact matching fails on every one of those charges.

The research part is still extraction and explainable matching, measured against a baseline. See `AI.md`.
