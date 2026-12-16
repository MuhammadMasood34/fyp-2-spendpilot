# Sample data

Twelve documents from fictional vendors, one bank statement, and `expected.json` with the correct answers. Use it for development, tests and the demo. Amounts in `expected.json` are in minor units.

| File | What it tests |
|---|---|
| 01, 02 | Dollar invoice paid from a rupee card with a 3% fee; lines that name projects |
| 03 | Dark, blurry, tilted photo |
| 04, 05 | The same ride twice, as a PDF and as a photo |
| 06, 07 | Subscription price going from $72 to $90 |
| 08, 09 | Two receipts covered by one payment of Rs 15,500 |
| 10 | Credit note and refund |
| 11 | Paid in cash, so there is no bank charge |
| 12 | Text in the document that tries to give the AI instructions |

The statement also holds six charges with no receipt. Two are decoys: a bookshop charge close to the restaurant total, and a second, smaller Modelyard charge.

The exchange rate of 281.5 is made up for this data.
