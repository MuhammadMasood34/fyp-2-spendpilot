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
| Vendor | 0.30 | A bank text a person confirmed for this vendor before, otherwise RapidFuzz's token set ratio: nothing below 50, full marks from 90 |
| Date | 0.15 | Same day, fading to zero at the edge of the window |
| Context | 0.05 | Same account as this vendor's last match |

**4. Assign.** Choose the best overall set of pairs, not the best for each receipt in turn. Two similar charges from one vendor are otherwise easy to swap. SciPy's `linear_sum_assignment` does this.

**5. Combine.** From Phase 5: for what is left, try two or three receipts from one vendor that add up to one charge. Until then a charge takes one confirmed receipt. That rule lives in `has_room()` and nowhere else, and no database rule stands in its way.

**6. Decide**

| Result | Action |
|---|---|
| Score at least 0.92 and at least 0.15 ahead of the next | Propose as confident |
| Score 0.60 to 0.92 | Propose, and say to look closely |
| Below 0.60, an amount that doesn't fit, or nothing in the bank's text that points to the vendor | Leave unmatched |

An exact amount alone is not enough: an ATM withdrawal or another shop can share it.

**Nothing is confirmed automatically.** A person confirms every match, however high its score. This is the owner's rule from 17 December 2026. A pair a person turned down is not proposed again until they undo that.

**7. Explain.** Reasons are stored as data with the match: how the amount fits, how the vendor fits, the days between, the converted amount, the fee and the rate with its date and source. The web app writes the sentence from them, for example: "$638.42 is Rs 179,715.23 at 281.5 PKR to 1 USD. The bank took Rs 185,107 on 14 Dec 2026. The difference of Rs 5,391.77 is a 3.0% card fee. The rate is from 8 Dec 2026, the latest before that day."

## Splitting

`domain/splits.py` turns any method into basis points, then into exact amounts:

1. Work out each exact share.
2. Round all of them down.
3. Give the leftover minor units, one each, to the shares with the largest remainders. Break ties by project order so the result never changes.

For refunds, split the positive amount and negate the parts.

Where a suggestion comes from, in order:

1. A matching rule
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
- 500 made-up pairs from a fixed seed, matched month by month with a person confirming the right ones. Nothing was tuned on them: 432 proposed, 427 right, so precision 98.8% and recall 85.4%. Precision is 99.6% on the 250 marked confident. The 5 wrong ones were pairs of nearly equal dollar amounts whose bank text shared one word, such as two "WILLOW*" charges of about Rs 5,677, and one of them was marked confident. Of the 68 missed, 44 had bank text with nothing of the vendor's name, 18 had no rate, 4 were posted outside the window and 2 scored too low. Every wrong and missed match is in `apps/api/evals/matching.json`.

Compare three matchers: exact amount and date, the full scorer without currency handling, and the full scorer. The gap between the last two is the main finding to report. Include failures in the report. These are targets, not results.
