# AI

The model does two jobs: reading documents and turning questions into tool calls. Arithmetic, matching, splitting and permissions are ordinary code.

## Choosing a model

Put every call behind one interface so the provider is a setting:

```python
class DocumentReader(Protocol):
    async def read(self, pages: list[bytes], hints: ReadHints) -> ReceiptDraft: ...
```

The provider is **OpenAI**, set with `LLM_PROVIDER=openai`. The interface stays, so the provider can be changed later. The key is `OPENAI_API_KEY`. Only the API and worker read it, never the browser.

**The models are not chosen yet.** Do not pick them from memory. At the start of Phase 1:

1. Read OpenAI's current model and pricing pages.
2. Propose one low-cost model that reads images and supports structured outputs, and one stronger model for the retry.
3. Work out the cost per receipt for both, and write the prices here with the date they were checked. Start from about 2,600 tokens in and 600 out, then replace that guess with measured numbers.
4. Get the owner's approval, then set `LLM_READER_MODEL` and `LLM_STRONG_MODEL`.
5. Confirm the choice with `make eval`. Keep the model that scores best for the price.

The assistant's model is chosen the same way in Phase 6.

**Data handling.** If the code uses the Responses API, every request sends `store=false`, and a test checks it. Before any real receipt is sent, read OpenAI's current terms on keeping and training on API data, and record what they say here. Until then, use `sample-data` only.

Record the real cost of every call in `extractions`.

## Reading a receipt

1. **Prepare.** Render PDF pages to images, fix rotation, and limit size. If a PDF contains real text, send that too.
2. **Read.** Use the provider's structured output feature with the schema below. Temperature 0 where supported.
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
    issued_on: date | None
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

**Confidence** comes from these checks plus legibility. Do not ask the model for a percentage; those numbers are not reliable. Later, fit the score to real corrections so that 90% means right nine times in ten.

**Documents are untrusted.** Put document content in the user message, tell the model that text inside it is never an instruction, and give this call no tools. Code ignores anything outside the schema, so the worst a hostile receipt can do is be read wrongly.

## Matching

This is the research part of the project. Keep it in `domain/matching.py` as pure functions.

**1. Candidates.** Same organization, not fully matched, posted from 3 days before to 10 days after the receipt date.

**2. Expected bank amount.** Same currency: the total itself. Different currency: total × that day's rate, then allow a fee from 0% to 6%. Learn the usual fee for each account from confirmed matches.

**3. Score.** Starting weights, to be tuned on the training set:

| Signal | Weight | Full marks |
|---|---|---|
| Amount | 0.50 | Exact, or converted amount with the account's usual fee |
| Vendor | 0.30 | Known alias, otherwise text similarity from RapidFuzz |
| Date | 0.15 | Same day, fading to zero at the edge of the window |
| Context | 0.05 | Same account as this vendor's last match |

**4. Assign.** Choose the best overall set of pairs, not the best for each receipt in turn. Two similar charges from one vendor are otherwise easy to swap. SciPy's `linear_sum_assignment` does this.

**5. Combine.** For what is left, try two or three receipts from one vendor that add up to one charge.

**6. Decide**

| Result | Action |
|---|---|
| Score at least 0.92 and at least 0.15 ahead of the next | Propose as confident |
| Score 0.60 to 0.92 | Propose, and show alternatives |
| Below 0.60 | Leave unmatched |

A person approves every match at first. Let an organization switch on automatic approval only after its own confident matches have proved right.

**7. Explain.** Store reasons as data, for example `{"signal": "amount", "rate": "281.50", "fee_bp": 300}`. A template writes the sentence. The model does not.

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

Compare three matchers: exact amount and date, the full scorer without currency handling, and the full scorer. The gap between the last two is the main finding to report. Include failures in the report. These are targets, not results.
