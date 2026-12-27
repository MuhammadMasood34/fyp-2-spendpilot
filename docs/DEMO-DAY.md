# Demo day

Five minutes, on the MacBook. Everything runs on this Mac with a local copy of Supabase. Only reading a new file (receipt or payment screenshot) and typed questions in Ask need the internet.

## Before the professors arrive (10 minutes)

1. Start Docker Desktop.
2. In the project folder, run `make demo-stop`, then `make demo`. The first start after a code change rebuilds the web app, which takes about two minutes. It is ready when it prints "SpendPilot is running at http://localhost:8080". If the build fails on removed pages, delete `apps/web/.next` and run `make demo` again.
3. Run `make demo-lock` once after each restart of the Mac. It asks for the Mac password.
4. Open http://localhost:8080 in Chrome and sign in.
5. In the company menu (bottom left), choose **Northstar Labs (sample)**. If it isn't there, choose **Open the sample company**.
6. Press **Reset** on the bar at the top, then **Start again**. Wait 40 seconds, then reload. Home should show **Rs 146,605** spent in December, and under **Needs checking**: Our office close to budget, Skyline Imports and Greenleaf Wholesale.
7. Keep these files ready in Finder:
   - from `sample-data/receipts`: `01-cloudharbor-dec.pdf`
   - from `sample-data/fake-check`: `25-paynest-harbor-paid.png` and `26-paynest-harbor-edited.png`

To share a link instead (for example with the older laptop): `make share EMAILS="you@example.com"`, then open the printed https link there. `make share-stop` takes it down.

## The five minutes: receipt, project, invoice, client payment, bank, edited screenshot

| Time | Click | Say |
|---|---|---|
| 0:00 | **Home** | "SpendPilot is for small software companies. Everything starts with a receipt: a bank payment alone never counts. Here is what needs a look: a project close to its budget, and two payments that look unusual for this company." |
| 0:25 | **Add a receipt**, choose `01-cloudharbor-dec.pdf` | "A dollar hosting bill. An AI model reads it, and code checks the reading." Wait about 10 seconds. |
| 0:45 | On "Is this right?", point at "No problems found", the bank sentence and the projects | "The receipt check found nothing wrong. It found the bank payment: the card paid Rs 185,107 for $638.42, the difference is the bank's fee. Its lines name three client projects, so they're already chosen, and the shares add up to the exact paisa." Press **Save receipt**. The app then opens the next receipt waiting to be checked (Hafeez Hardware); leave it. |
| 1:20 | **Projects**, **Harbor Clinics** | "Each project: what we spent, the budget bar, and the client's money so far." |
| 1:40 | **Make client bill** (fee 10%), then **Create invoice** | "The bill becomes invoice INV-0003, Rs 176,619.08. Its lines and total never change, and a cost can be on only one invoice: the database refuses a second." Press **PDF** to show the clean PDF. |
| 2:20 | **Client payments**, **Add payment proof**, choose `25-paynest-harbor-paid.png`, then **Harbor Clinics** | "The client sends a screenshot. The same reading pipeline reads the amount, date and transaction ID." Wait about 10 seconds. |
| 2:45 | Point at **Money arrived** and the bank row beside it | "Code, not AI, compares it with money coming in on the bank statement: same amount, within 3 days, the ID in the bank text. Only the bank row counts, never the picture." In **Invoice**, press **Link it** on the INV-0003 suggestion. |
| 3:15 | **Projects**, **Harbor Clinics** | "INV-0003 is Paid, and Client paid shows the money that arrived. Left after purchases is what remains after what we spent for this client. It is not called profit: salaries aren't in it." |
| 3:35 | **Client payments**, **Add payment proof**, choose `26-paynest-harbor-edited.png`, then **Harbor Clinics** | "Someone typed a bigger amount over the screenshot. It looks real." Wait about 10 seconds. |
| 4:00 | Point at **Not in your bank**, then at "No problems found" under it | "The picture check found nothing wrong with this file. That is exactly why we don't trust the picture. The bank statement covers that day and nothing matches. We don't say it's fake; we say what we found and what to do: ask the client for their bank's confirmation. A person decides." |
| 4:25 | **Bank check**, **Needs checking** | "Plain rules over our own payments, every one with real numbers: Rs 48,000 where we usually pay about Rs 19,500. No AI." Press **This is fine** on Greenleaf Wholesale. |
| 4:45 | **Team** | "Every press is in the history: who did what, ready for an auditor." |

## One more minute: approvals between people

The sample company has three made-up people who can sign in. They exist only in the sample company: they can't make or join a company or see anything else.

| Person | Department | Email |
|---|---|---|
| Sara Ahmed | HR | `sara.hr@northstar.example` |
| Ali Raza | Logistics | `ali.logistics@northstar.example` |
| Hina Malik | Finance | `hina.finance@northstar.example` |

Password: ask the team. It is never written in the project. `make demo` asks for it when it starts (press Enter to skip, and nobody can sign in as them). Online, the team sets `SAMPLE_LOGIN_PASSWORD` on the server.

Before: open three Chrome windows (two of them private, so each keeps its own sign-in) and sign in as Sara, Ali and Hina. Open **Approvals** in each. Press **Reset** first, as the presenter, so the people and requests are fresh.

| Time | Who | Click | Say |
|---|---|---|---|
| 0:00 | Sara | **New request**: "Printer toner", Payment, 7,500, Send to **Logistics**, **Send** | "Nobody chases approvals by email. Sara in HR sends a payment request to the Logistics department." |
| 0:15 | Ali | **Approvals** shows a count. Open **Printer toner**, **Approve**, choose **Finance**, **Approve and send to Finance** | "Everyone in Logistics sees it; the first to act decides. Ali approves and adds a second layer: Finance." |
| 0:30 | Hina | Open **Printer toner**, **Approve**, **Approve and finish** | "Hina approves. It's finished, and nobody can change it now. The timeline shows who did what, when, with their notes." |
| 0:45 | Sara | **Sent by me**: Approved. Then open **Team dinner** from the sample: rejected with a reason | "Sara sees where every request is. A rejection needs a reason. An approval never creates or pays a cost: a linked receipt is only a reference. Every step is also in Team's history." |

Already in the sample: **Diesel for delivery van** waiting for Logistics, **New laptop for designer** approved in two layers (HR to Logistics to Finance), **Team dinner** rejected with a reason, and **Signed contract scan** sent by the presenter to Sara, who sent it on to Hina.

## If something goes wrong

- **No internet, or reading fails:** everything after reading works offline. Skip the uploads. Open **Client payments**: the sample already has Souk Traders' payment (**Money arrived**) and a reused transaction ID (**Already used**). Under **Projects**, **Souk Market** has a paid invoice and **Fleetline** an unpaid one with **Copy reminder**. Say: "Reading uses an AI model online; everything after that runs here."
- **The invoice total isn't Rs 176,619.08:** the receipt was saved with other shares, or another fee was chosen. The real screenshot then shows "Not in your bank" too, which is right: the amounts differ. Cancel the invoice (**Cancel**), make the bill again at 10% with Harbor at 40%, or tell the story with the Souk invoice instead.
- **A file says "Reading…" for more than a minute:** open it and press **Try again**, or skip it.
- **The screen looks stuck:** reload the page. Data is saved after every press.
- **Start the story again:** **Reset** on the bar at the top. It takes about 40 seconds and makes a fresh copy. Your own company is never touched.
- **The app doesn't open:** `make demo-stop`, then `make demo`. Logs are in `demo/logs`.
- **A sample person can't sign in:** `make demo` was started without the password. Run `make demo-stop`, then `make demo` and type it when asked, then **Reset** the sample. Or tell the approvals story as the presenter alone: the sample's four requests show every state.

Also in the sample, if there is time: **Receipts** has a pay-back request (Hafeez Hardware, paid with someone's own money: **Approve**, then **Mark as paid back**) and two receipts the receipt check asks about (Gulshan Stationers: the items don't add up to the total; PrintHub Karachi: the total looks pasted in and the file was saved by Photoshop).

AI use is capped at $2 in total. `make spending` shows what is used. A demo uses about one cent.
