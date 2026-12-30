# Demo day

Five minutes, on the MacBook. Everything runs on this Mac with a local copy of Supabase. The three school demo PDFs use prepared readings. Other uploads and typed questions in Ask need the internet.

## Before the professors arrive (10 minutes)

1. Start Docker Desktop.
2. In the project folder, run `make demo-stop`, then `make demo`. The first start after a code change rebuilds the web app, which takes about two minutes. It is ready when it prints "SpendPilot is running at http://localhost:8080". If the build fails on removed pages, delete `apps/web/.next` and run `make demo` again.
3. Run `make demo-lock` once after each restart of the Mac. It asks for the Mac password.
4. Open http://localhost:8080 in Chrome and sign in.
5. In the company menu (bottom left), choose **The Horizon School (sample)** above **Northstar Labs (sample)**. Each opens its own saved demo, or creates it the first time you choose it.
6. To reset, press **Reset**, then **Start again**. When setup finishes, Home shows **Rs 367,300** spent in December. The School Office is close to its budget.
7. Keep `projector-service.pdf`, `computer-lab-paid.pdf` and `computer-lab-unverified.pdf` ready from `sample-data/school`.

To share a link instead (for example with the older laptop): `make share EMAILS="you@example.com"`, then open the printed https link there. `make share-stop` takes it down.

## The five minutes: receipt, project budget, sponsor invoice and bank confirmation

| Time | Click | Say |
|---|---|---|
| 0:00 | **Home** | "We’re the accounts team at a private school in Gulshan-e-Iqbal, Karachi. This month we’re upgrading the computer lab, buying science supplies, and fixing classrooms." |
| 0:25 | **Add a receipt**, choose `projector-service.pdf` | "We paid Rs 12,500 to service a classroom projector. SpendPilot reads the invoice." |
| 0:45 | Check the bank match, choose **Classroom Repairs**, then **Save receipt** | "The accounts team checks the amount and assigns the cost to the project before saving." |
| 1:20 | **Projects**, **Computer Lab Upgrade** | "Six computers, a UPS, and network installation cost Rs 260,000. That leaves Rs 90,000 of the approved budget." |
| 1:40 | **Make client bill**, set fee to **0%**, then **Create invoice** | "The alumni association funds the computer lab at cost. Invoice INV-0003 is Rs 260,000." Press **PDF** to show the invoice. |
| 2:20 | **Client payments**, **Add payment proof**, select **Computer Lab Upgrade** and `computer-lab-paid.pdf` | "The alumni association sends a bank transfer confirmation. SpendPilot reads the amount, date and reference." |
| 2:45 | Point at **Money arrived**, then use **Link it** for INV-0003 | "There’s a matching incoming credit in the school’s bank statement. That credit is what makes the invoice count as paid." |
| 3:15 | **Projects**, **Computer Lab Upgrade** | "INV-0003 now shows **Paid**." |
| 3:35 | Add `computer-lab-unverified.pdf` to the same project | "There’s no credit for this claimed Rs 285,000 transfer. The school checks with the sponsor before counting the money." Show **Not in your bank**. |
| 4:25 | **Bank check**, **Needs checking** | "School Print Supply was paid Rs 48,000 against its usual Rs 19,500. The accounts team reviews the payment." |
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
| 0:45 | Sara | **Sent by me**: Approved. Then view **Extra smart classroom display** as Ali | "Sara sees her approval. Ali's display request was rejected because the classroom budget already covers one display. Every step also appears in Team's history." |

Already in the sample are **Exam paper delivery** waiting for Logistics, **Computers for the school lab** approved in two layers, **Extra smart classroom display** rejected with a reason, and **Signed classroom repairs contract** forwarded from Sara to Hina.

## Show reimbursements

Open **Reimbursements** as the school owner. There are seven pending claims, including lab display adapters, network supplies, and teacher training workbooks. In an older school sample, select **Add sample claims** to load the examples into the current workspace.

Open the network supplies receipt, then choose **Approve** and **Computer Lab Upgrade**. Return to **Reimbursements** and select **Mark as paid back**. The expense counts once, when approved. Try **Decline** on a second claim to show how the reason is recorded.

In **Receipts**, the science supplies invoice has a total that differs from the line item. The electrical works invoice has an oddly formatted total.

## If something goes wrong

- **No internet, or reading fails.** Skip the uploads and open **Client payments**. The sample already has the Karachi Learning Foundation's contribution (**Money arrived**) and a reused transaction reference (**Already used**). Under **Projects**, **Science Lab Supplies** has a paid invoice and **Classroom Repairs** has an unpaid one.
- **The computer lab invoice total differs from Rs 260,000.** Check that the three lab expenses are included and the fee is 0%. Use the existing science lab invoice if the sample has been edited.
- **A file says "Reading…" for more than a minute:** open it and press **Try again**, or skip it.
- **The screen looks stuck:** reload the page. Data is saved after every press.
- **Start the story again.** Use **Reset** at the top to set up a fresh copy. If setup fails, the current sample is still available.
- **The app doesn't open:** `make demo-stop`, then `make demo`. Logs are in `demo/logs`.
- **A sample person can't sign in:** `make demo` was started without the password. Run `make demo-stop`, then `make demo` and type it when asked, then **Reset** the sample. Or tell the approvals story as the presenter alone: the sample's four requests show every state.

AI use is capped at $2 in total. `make spending` shows what is used. A demo uses about one cent.
