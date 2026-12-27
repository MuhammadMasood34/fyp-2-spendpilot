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

`sample-company-statement.csv` is used only by the sample company in the app ("Open the sample company"), not by tests or `make eval`. It holds November and December from the company card, in rupees. When the company is made, six receipts are saved through the normal Save (02, 04, 06, 07, 09, and 11 in cash), and November's internet, Codevault and Vidcall payments are counted with "I don't have it". December's three of those stay without a receipt for the Bank check. Cloudharbor (01), Clifton Grill (03) and the ride photo (05) are left out to upload live; their bank payments are there.

`sample-company-history.csv` is no longer used by the app. It is kept for reference.

`handwritten/13-noorani-hardware-handwritten.jpg` is a cash memo from an invented shop, written by hand, whose year's last digit looks like a 1. It is for trying corrections on the review screen by uploading it; it is not in `expected.json`, `make eval` or the sample company. `handwritten/make.py` draws it (it uses a macOS font to draw; no font is copied).
