# Demo day

Five minutes, on the MacBook. Everything runs on this Mac with a local copy of Supabase. Only reading a new receipt and typed questions in Ask need the internet.

## Before the professors arrive (10 minutes)

1. Start Docker Desktop.
2. In the project folder, run `make demo-stop`, then `make demo`. The first start after a code change rebuilds the web app, which takes about two minutes. It is ready when it prints "SpendPilot is running at http://localhost:8080".
3. Run `make demo-lock` once after each restart of the Mac. It asks for the Mac password.
4. Open http://localhost:8080 in Chrome and sign in.
5. In the company menu (bottom left), choose **Northstar Labs (sample)**. If it isn't there, choose **Open the sample company**.
6. Press **Reset** on the bar at the top, then **Start again**. Wait 20 seconds. Home should show **Rs 127,105**, "From 5 saved receipts", and the To do item "5 bank payments without a receipt".
7. Keep these three files ready in Finder, from `sample-data/receipts`: `01-cloudharbor-dec.pdf`, `03-clifton-grill.jpg`, `05-zipway-ride-photo.jpg`.

To share a link instead (for example with the older laptop): `make share EMAILS="you@example.com"`, then open the printed https link there. `make share-stop` takes it down. First-time Tailscale steps are printed if it isn't set up yet.

## The five minutes

| Time | Click | Say |
|---|---|---|
| 0:00 | **Home** | "SpendPilot is for small software companies. One rule runs it: everything starts with a receipt. A bank payment on its own never counts until someone adds the receipt or says they don't have it. This month: Rs 127,105 from 5 saved receipts." |
| 0:30 | **Add a receipt**, choose `01-cloudharbor-dec.pdf` | "This is a dollar hosting bill. An AI model reads it, and code checks the reading: totals, dates, currency. If a check fails, a stronger model reads it again." Wait about 10 seconds. |
| 1:00 | On "Is this right?" point at the bank sentence and the selected projects | "It found the bank payment: the card paid Rs 185,107 for this $638.42 bill, and the difference is the bank's fee. The bill's lines name three client projects, so they're already selected, and the untagged line goes to our office. The shares add up to the exact paisa." Press **Save receipt**. |
| 1:40 | **Add a receipt**, choose `05-zipway-ride-photo.jpg` | "Someone sent the same ride again as a photo. It's flagged as a duplicate, so it can't be counted twice." Press **Remove this one**. |
| 2:10 | **Add a receipt**, choose `03-clifton-grill.jpg` | "A dark, blurry restaurant photo. Where the models aren't sure, a person decides." Settle any yellow question, tap **Our office**, **Save receipt**. |
| 2:50 | **Bank check** | "Once a month we upload the bank statement. Two lists: payments with no receipt, and payments with one. Internet, Codevault and Vidcall have no receipt." Press **I don't have it** on Office Internet, choose **Our office**. "Now it counts, marked 'no receipt'." |
| 3:30 | **Projects**, then **Harbor Clinics**, then **Make client bill** | "What each client cost us. Add our 10% fee, copy the bill or download it as a spreadsheet." |
| 4:00 | **Subscriptions** | "Found from payments that repeat every month. Pixelbench went up from Rs 20,876 to Rs 26,095." Press **OK, I know**. |
| 4:20 | **Ask**, press the four questions | "Answers come only from our own figures. The AI is never allowed to invent a number: if its answer has a figure that isn't in our data, we don't show it." |
| 4:45 | **Team** | "Every change is recorded: who did what, and it downloads for an auditor." |

## If something goes wrong

- **No internet, or reading fails:** the app, the sample company, Bank check, Projects, bills, Subscriptions, Team and the four Ask questions all work offline. Skip the uploads and open a saved receipt instead, such as **Modelyard AI** under Receipts, and explain the same points. Say: "Reading uses an AI model online; everything after that runs here."
- **A receipt says "Reading…" for more than a minute:** open it and press **Try again**, or skip it.
- **A typed question in Ask gets "The AI didn't answer just now":** use the four buttons; they never need the AI.
- **The screen looks stuck:** reload the page. Data is saved after every press.
- **Start the story again:** **Reset** on the bar at the top. It takes about 20 seconds and makes a fresh copy. Your own company is never touched.
- **The app doesn't open:** `make demo-stop`, then `make demo`. Logs are in `demo/logs`.

AI use is capped at $2 in total. `make spending` shows what is used. A demo uses well under one cent.
