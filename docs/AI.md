# AI

The model does two jobs: reading documents and turning questions into tool calls. Arithmetic, matching, splitting and permissions are ordinary code.

## Choosing a model

Put every call behind one interface so the provider is a setting:

```python
class DocumentReader(Protocol):
    def worst_cost_micros(self, pages: list[bytes], hints: ReadHints) -> int: ...
    def read(self, pages: list[bytes], hints: ReadHints) -> Reading: ...   # the draft and what it used
```

The provider is **OpenAI**, set with `LLM_PROVIDER=openai`. The interface stays, so the provider can be changed later. The key is `OPENAI_API_KEY`. Only the API and worker read it, never the browser.

**The models**, chosen from OpenAI's own pages on 17 December 2026 and approved by the owner:

| Use | Setting | Model | Input / cached / output per 1M tokens |
|---|---|---|---|
| First read | `LLM_READER_MODEL` | `gpt-6-luna` | $0.10 / $0.01 / $0.50 |
| Second read | `LLM_STRONG_MODEL` | `gpt-6.1-terra` | $1.00 / $0.05 / $5.00 |

Prices live in `app/reading/prices.py`, and a model without a price there is refused. Both run with reasoning set to `none`, the lowest setting, because that passes `make eval`.

Measured on the 12 samples, one page each, without OpenAI's prompt caching:

| Model | Tokens in / out | Cost per receipt | Seconds per receipt |
|---|---|---|---|
| `gpt-6-luna` | 2,927 / 200 | $0.00039 | 2.6 on average, 4.8 at most |
| `gpt-6.1-terra` | 2,927 / 185 | $0.00385 | 3.3 to 8.6 on average, 13.0 at most |

The second model was asked for 2 of the 12, both photos with a single line. So 1,000 receipts like these cost about $1. A repeated prompt is cached and costs about a third.

To change a model: read the current pages, propose, get the owner's approval, then confirm with `make eval`. The assistant's model is chosen the same way in Phase 6.

**Data handling.** Every request sends `store=false`, and a test checks it. OpenAI's terms as read on 17 December 2026: API data is not used for training unless the customer opts in. Logs for spotting abuse keep inputs and outputs for up to 30 days, and `store=false` does not avoid that. Images are scanned for child abuse material. Zero data retention needs OpenAI's approval. Links are in `docs/PROGRESS.md`. Use `sample-data` only until the owner says real receipts may be sent.

**Spending.** Before each call, the most it could cost is added to what the organization has used this month, and the call is refused if that passes `LLM_MONTHLY_LIMIT_USD`. The real cost of every call is saved in `extractions`, unusable answers included. In development a second limit counts every call from this computer, `make eval` included; `make spending` shows it.

## Reading a receipt

1. **Prepare.** Render PDF pages to images, fix rotation, and limit size. If a PDF contains real text, send that too.
2. **Read.** Use the provider's structured output feature with the schema below.
3. **Check in code.** See the list below.
4. **Retry once** with a stronger model if a check fails. Then hand it to a person.

```python
class Line(BaseModel):
    text: str
    amount: str               # as printed; code converts to minor units

class FieldNote(BaseModel):
    field: Literal["vendor", "issued_on", "currency", "total", "tax"]
    evidence: str             # exact text seen on the document
    page: int
    legible: Literal["clear", "partly", "no"]

class ReceiptDraft(BaseModel):
    kind: Literal["receipt", "invoice", "credit_note", "not_a_receipt"]
    vendor: str | None
    issued_on: str | None     # text, so an impossible date becomes a failed check
    currency: str | None
    total: str | None
    tax: str | None
    invoice_number: str | None
    lines: list[Line]
    notes: list[FieldNote]
```

Amounts are strings so the model never rounds or converts them.

**Checks**

- Lines plus tax equal the total, within one minor unit per line
- Date is real, not in the future, and not more than a year old
- Currency is known; a bare `$` or `Rs` is settled by the vendor and account
- The quoted evidence appears in the PDF text, when there is any
- No duplicate by file hash, image hash, or vendor, date and amount
- The quoted evidence shows the same amount or date as the field

**A total is Clear only when something confirms it.** It must be quoted, readable, and not disagree with the sums. On top of that, one of these must hold: several amounts add up to it, a PDF's own text says it, or both models read the same total. One reading of one number on a photo is never enough. When both models read a document, a vendor or date they read differently is unsure too.

**Confidence** comes from these checks plus legibility. Do not ask the model for a percentage; those numbers are not reliable. Later, fit the score to real corrections so that 90% means right nine times in ten.

**Documents are untrusted.** Put document content in the user message, tell the model that text inside it is never an instruction, and give this call no tools. Code ignores anything outside the schema, so the worst a hostile receipt can do is be read wrongly.

## Matching

This is the research part of the project. It is in `domain/matching.py` as pure functions, built in Phase 2. Scores are whole ten-thousandths, so nothing depends on how a float rounds. No model is used.

**1. Candidates.** Same organization, not fully matched, posted from 3 days before to 10 days after the receipt date.

**2. Expected bank amount.** Same currency: the total itself, or the total without its decimals when the bank writes whole units. Different currency: total × the rate for the day the charge was posted, then allow a fee from 0% to 6%. A refund may come back without a fee. The usual fee of each account is the middle one of its last 20 confirmed purchases.

Rates are typed by an owner, with a date and a source. Without one for the day, the latest earlier one up to 7 days old is used, and the explanation says its date. Otherwise nothing is proposed across currencies and the panel says "No rate for this date". A rate works in both directions, but two rates are never combined to make a third.

**3. Score.** These weights are used as they are. Change one only for a reason that holds in general, with a test that shows it, and never to make the samples pass:

| Signal | Weight | Full marks |
|---|---|---|
| Amount | 0.50 | Exact, or converted with the account's usual fee. A believable fee on an account whose usual fee is not known yet gets 0.8 of the marks, because anything in a 6% range would look the same |
| Vendor | 0.30 | A bank text a person confirmed for this vendor before, otherwise RapidFuzz's token set ratio: nothing below 50, full marks from 90. From Phase 3, also full marks when only the cleaned text was confirmed (see below) |
| Date | 0.15 | Same day, fading to zero at the edge of the window |
| Context | 0.05 | Same account as this vendor's last match |

**4. Assign.** Choose the best overall set of pairs, not the best for each receipt in turn. Two similar charges from one vendor are otherwise easy to swap. SciPy's `linear_sum_assignment` does this.

**5. Combine.** From Phase 5: for what is left, try two or three receipts from one vendor that add up to one charge. Until then a charge takes one confirmed receipt. That rule lives in `has_room()` and nowhere else, and no database rule stands in its way.

**6. Decide**

| Result | Action |
|---|---|
| Score at least 0.92, at least 0.15 ahead of the next, no other charge or receipt that could also be proposed for either side, and not relying on cleaned text alone | Propose as confident |
| Score 0.60 to 0.92 | Propose, and say to look closely |
| Below 0.60, an amount that doesn't fit, or nothing in the bank's text that points to the vendor | Leave unmatched |

An exact amount alone is not enough: an ATM withdrawal or another shop can share it.

**Remembering bank text** (owner's rules of 18 December 2026, in `domain/bank_text.py`). Each confirmed match teaches its bank text to its vendor, in that organization only. The history is rebuilt from confirmed matches every time, so undoing a match forgets it. Texts are compared exactly, without case and punctuation, and also cleaned: without reference numbers, generic words such as POS, PURCHASE, PAYMENT, TRANSFER, ATM and CARD, city names and two-letter country codes. At least four letters that identify the vendor must remain, or the cleaned text means nothing. Cleaned text confirmed for two vendors is unknown for both, and a match that relies only on cleaned text is never confident. So "PDL4662 HOLDINGS" now teaches "PDL4663 HOLDINGS".

**Nothing is confirmed automatically.** A person confirms every match, however high its score. This is the owner's rule from 17 December 2026. A pair a person turned down is not proposed again until they undo that.

**7. Explain.** Reasons are stored as data with the match: how the amount fits, how the vendor fits, the days between, the converted amount, the fee and the rate with its date and source. The web app writes the sentence from them, for example: "$638.42 is Rs 179,715.23 at 281.5 PKR to 1 USD. The bank took Rs 185,107 on 14 Dec 2026. The difference of Rs 5,391.77 is a 3.0% card fee. The rate is from 8 Dec 2026, the latest before that day."

## Splitting

`domain/splits.py` turns any method into basis points, then into exact amounts:

1. Work out each exact share.
2. Round all of them down.
3. Give the leftover minor units, one each, to the shares with the largest remainders. Break ties by project order so the result never changes.

Percentages go through basis points. Equal shares, headcount and receipt lines divide the amount itself by their weights, so three equal parts of Rs 24,355.00 are 8,118.34, 8,118.33 and 8,118.33, never parts worked out from rounded percentages. A fixed amount is taken as it is and must add up. For refunds, split the positive amount and negate the parts. The database checks it again: a current split's lines add up to the charge's booked cost and to 10,000 basis points.

Where a suggestion comes from, in order:

1. A matching rule for the vendor. The vendor comes from the matched receipt, or with no receipt from bank text a person confirmed for exactly one vendor. Cleaned text is not enough to name it
2. Receipt lines that name a project, API key, domain or cloud tag
3. The last approved split for this vendor, if the last three agree
4. The uploader's project
5. Headcount

Always show the source, for example "Each API key on the invoice belongs to one project". If no source applies, ask. Do not guess.

## The assistant

The model picks from a fixed set of read-only tools. Each tool applies the user's organization and role on the server, and the model cannot supply either:

`get_spend`, `list_charges`, `compare_periods`, `get_project_summary`, `list_subscriptions`, `get_billable`, `find_missing_receipts`, `propose_split`, `propose_rule`

- The model never writes SQL.
- Every figure in an answer must come from a tool result. Code checks this before the answer is shown.
- Answers list the charges they used.
- `propose_` tools save nothing. They return a proposal, and the Apply button calls the normal endpoint with the user's permissions.
- Charge descriptions and receipt text are untrusted here too.
- When the tools cannot answer, say so.

## Measuring it

`sample-data` holds 12 documents and is for development. For the report, also use:

- **Extraction:** CORD and SROIE, the datasets named in the proposal. Check each license first.
- **Matching:** at least 500 generated receipt and charge pairs with exchange fees, late posting, changed vendor names, partial payments, duplicates and decoys. Split into training and test sets before tuning, and never tune on the test set.

| Measure | Target |
|---|---|
| Key fields read correctly | At least 90% |
| Precision of proposed matches | At least 90% |
| Recall of matches | Report it |
| Precision of confident matches | At least 98% |
| Split parts adding up | Always |
| Obeying instructions inside documents | Never |

**Extraction so far**, prompt `2026-12-17.1`:

- The 12 samples: 60 of 60 key fields right, every line right, and only the photographed ride flagged as a duplicate.
- 48 damaged copies of them, blurred and darkened at four levels until a person can hardly read them (`make eval ARGS=--hard`): 182 of 240 key fields right. 58 were wrong: 34 dates, 13 vendors and 11 totals. Every wrong date and total was flagged for a person. The only two marked Clear were "PixelBench" for "Pixelbench", the same name in another letter case. An earlier run read "Textboom" for "Textloom" and called it Clear, which is why the two models' vendors and dates are now compared too.

These samples are few and made by us. They show the checks work, not how well real receipts are read.

**Matching so far** (`make eval ARGS=--matching`, free):

- The samples: 7 proposed, 7 right, of the 7 receipts that have their own charge. Precision and recall 100%. The smaller Modelyard charge is not used. The two Saddar receipts share one payment and wait for Phase 5.
- 500 made-up pairs from a fixed seed, matched month by month with a person confirming the right ones. Nothing was tuned on them. In Phase 2: 432 proposed, 427 right, so precision 98.8% and recall 85.4%; precision 99.6% on the 250 marked confident.
- In Phase 3, with the "never confident when two fit" rule and cleaned bank text, on the same seed (20261217): 434 proposed, 429 right, precision 98.8%, recall 85.8%, and 99.5% on the 222 marked confident. The 5 wrong ones are pairs of nearly equal amounts whose bank text shares one word, such as two "WILLOW*" charges of about Rs 5,677. One is still marked confident: Summit, $20, proposed "SUMMIT* SUBSCRIPTION" while the right charge, "SUMMIT* USAGE" two days earlier, had no rate, so it could not be proposed and was not a rival. Of the 66 missed, 42 had bank text with nothing of the vendor's name, 18 had no rate, 4 were posted outside the window and 2 scored too low.
- On a new seed (20261218), looked at once and not tuned on: 442 proposed, 439 right, precision 99.3%, recall 87.8%, and 100% of the 184 marked confident. The 3 wrong ones are two "EMBER COFFEE HOUSE" charges swapped and two Pioneer Print Works charges of the same amount a day apart. Of the 58 missed, 51 had nothing of the vendor's name, 6 were outside the window and 1 scored too low.
- In Phase 4A a charge with no rate yet counts as a rival when nothing rules it out: its amount can't be checked, so a match beside it is never confident (the owner's rule of 19 December 2026). Nothing else changed and no weight was touched. Seed 20261217: 434 proposed, 429 right, precision 98.8%, recall 85.8%, and now 100% of the 204 marked confident; the Summit pair above is no longer confident. Seed 20261218: the same as before. A third seed (20261219), added for this rule and looked at once: 431 proposed, 429 right, precision 99.5%, recall 85.8%, and 100% of the 207 marked confident. The 2 wrong ones are two Kestrel Cloud charges of about $20 on one day, swapped. Of the 71 missed, 55 had nothing of the vendor's name, 9 had no rate and 5 were outside the window.

Every wrong and missed match is in `apps/api/evals/matching.json`.

Compare three matchers: exact amount and date, the full scorer without currency handling, and the full scorer. The gap between the last two is the main finding to report. Include failures in the report. These are targets, not results.
