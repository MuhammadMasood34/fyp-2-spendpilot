# Receipt and payment checks

How SpendPilot decides when to say "Check this" on a receipt or a client's payment proof, and what it deliberately does not do. On screen the app only says what it found and what to do next. A person always decides, and "Check this" never blocks saving.

## The receipt check (every receipt and payment proof)

Shown as **"No problems found"** or **"Check this"** with short reasons. One strong reason is enough; weak reasons need two.

| Reason | Strength | How it is found |
|---|---|---|
| Items and tax don't add up to the total | Strong | Code adds the lines read from the receipt |
| Same file, a nearly identical picture, or the same seller and receipt number already used | Strong | SHA-256 of the file, the picture's hash, and a query on seller and number |
| The bank paid a different amount than the receipt explains | Strong | Same currency: more than Rs 1 apart. Another currency: at that day's rate the bank may add 0 to 6% card fee, nothing else |
| The date is in the future | Strong | Compared with today in the company's time zone |
| Hidden text or instructions inside the file | Strong | PDF text drawn invisible, white, see-through or under 2 points (pypdfium2), and text that talks to an AI, such as "ignore your instructions" |
| Signed Content Credentials say an AI made the picture | Strong | c2pa-python reads the manifest; `trainedAlgorithmicMedia` or `compositeWithTrainedAlgorithmicMedia` |
| The PDF was changed after it was made | Weak | A later change date than creation date, or more than one save in the file |
| Saved by picture or PDF editing software | Weak | The file's own Software, Producer, Creator or XMP details name an editor such as Photoshop or Canva |
| One AI look finds uneven fonts, spacing or alignment | Weak, a hint only | One call to the cheap model (`gpt-6-luna`) with a fixed structured answer, for uploads only |

Not reasons: missing photo details (chat apps such as WhatsApp remove them) and a missing bank payment (it may simply not be on a statement yet).

"I checked it" saves who checked and when, with an audit event, and shows in Team's history.

Code: `apps/api/app/domain/file_check.py` (rules, with tests), `apps/api/app/reading/file_facts.py` (what a file says about itself, found once when it is read), `apps/api/app/file_checks.py` (the reasons in plain words). The AI look runs in the worker after reading; it is off in tests and in the sample company, which replays a recorded look.

## Client payments

A payment screenshot never makes a payment count. Only a money-in row on the bank statement does, and one bank row can settle only one payment; the database enforces both. Code compares the proof with the bank: same currency, exact amount, within 3 days, and when the bank text shows a reference it must be the proof's own. A proof in another currency only lists rows within 5% of that day's rate, for a person to choose.

## The payment check (bank payments going out)

Plain rules, no AI. All limits are in `apps/api/app/domain/payment_check.py`. A payment is compared only with the same company's earlier payments, in its own currency, and the seller is matched by the bank's own text.

| Rule | Flags when | Needs |
|---|---|---|
| Same amount twice | the same seller and amount again within 3 days (the later one) | nothing |
| Above usual | more than 2× the seller's median | 3 earlier payments to that seller |
| New seller, large | a first payment above 1.5× the company's highest so far | 10 earlier payments |
| Many in a day | 3 or more payments to one seller on one day (one flag) | nothing |
| Bank amount | the bank took a different amount than the matched receipt (the receipt check's test) | a matched receipt |

A cancelled subscription that still took money is not checked: the app does not record cancelling. "This is fine" clears a flag for good; "Not ours" keeps it marked, says to contact the bank, and keeps it off client bills. Both save who decided, in the history. The limits are starting values, not tuned on real cases.

## What we chose not to do

- **Error Level Analysis.** Not added. It highlights areas that were compressed differently, but phone screenshots, chat apps and PDF printers recompress whole images, so on ordinary files it lights up everywhere and explains nothing a person can act on.
- **Copy-paste (copy-move) pixel detection.** We tested it and left it out. It missed edits once the image had been saved again as JPEG, and it gave false matches on clean digital PDFs, where repeated characters and table lines look like copied regions. A check that is wrong in both directions would teach people to ignore "Check this".
- **A trained model that scores receipts.** We have far too few real examples, and a score can't be explained. Every reason above can be read and checked by a person.

## Limits

- The limits (6% card fee, 3 days, 5% for another currency, two weak reasons) are starting values. They were not tuned on real cases, because we have none yet.
- The sample files in `sample-data/fake-check` were made by us, with a small "SAMPLE" mark. Missing Content Credentials are normal; very few files have them.
- The AI look is a hint from one model. It can miss real edits and can see problems that aren't there, which is why it is weak and needs a second reason.

## Packages added

| Package | Version | License | Why |
|---|---|---|---|
| c2pa-python | 0.39.2 | MIT OR Apache-2.0 | Reads signed Content Credentials |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause | Needed by c2pa-python |
| requests | 2.34.2 | Apache-2.0 | Needed by c2pa-python |
| urllib3 | 2.8.1 | MIT | Needed by requests |
| certifi | 2026.11.20 | MPL-2.0 | Needed by requests |
| idna | 3.22 | BSD-3-Clause | Needed by requests |
| charset-normalizer | 3.5.3 | MIT | Needed by requests |
| toml | 0.10.2 | MIT | Needed by c2pa-python |
| cffi, pycparser | 2.1.1, 3.12 | MIT-0, BSD-3-Clause | Needed by cryptography |

No code was copied from other repositories.
