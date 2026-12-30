# Deploy SpendPilot on EC2

One Ubuntu EC2 instance runs the web app, API, and receipt worker behind Caddy. The deployment uses the existing hosted Supabase project for sign-in, database, and private receipt storage. Reviewers sign in with approved Supabase accounts and can open the sample company.

## Start the instance

In the region of the Supabase project, launch an Ubuntu Server 24.04 LTS x86 instance. Choose an eligible `t3.small`, Standard CPU credits, 20 GiB of encrypted gp3 storage, and an automatically assigned public IPv4 address. Use a public subnet. Allow inbound TCP 80 and 443, and allow TCP 22 from your own public IP. Download the instance key pair as `spendpilot-demo.pem`. Check that Billing shows the AWS Free plan and that the budget notification recipients are verified. [AWS EC2 launch guide](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-launch-instance-wizard.html) · [AWS Free plan](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html)

Connect over SSH and install Docker Engine and the Compose plugin using the [Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/). Enable Docker at boot and create the source and configuration directories.

```bash
sudo systemctl enable --now docker
install -d -m 700 "$HOME/.config/spendpilot"
install -d -m 755 "$HOME/spendpilot"
```

Transfer the committed source from PowerShell. Substitute the EC2 public IPv4 address and adjust the key path if necessary. `git archive` packages the selected commit, including its deployment files.

```powershell
Set-Location -LiteralPath 'D:\fyp 2 (spendPilot)\spendpilot'
$spendPilotIp = 'YOUR_EC2_PUBLIC_IPV4'
$spendPilotKey = "$env:USERPROFILE\Downloads\spendpilot-demo.pem"
$spendPilotArchive = "$env:TEMP\spendpilot-deploy.tar.gz"
git archive --format=tar.gz --output="$spendPilotArchive" HEAD
scp -i $spendPilotKey $spendPilotArchive "ubuntu@${spendPilotIp}:spendpilot-deploy.tar.gz"
ssh -i $spendPilotKey "ubuntu@$spendPilotIp"
```

```bash
tar -xzf "$HOME/spendpilot-deploy.tar.gz" -C "$HOME/spendpilot"
cd "$HOME/spendpilot"
```

## Configure the deployment

Create these files in `$HOME/.config/spendpilot`. Enter real values where indicated. In `app.env` and `release.env`, use unquoted `NAME=value` lines. Copy settings from the local `.env` privately. Use the Supabase Session pooler on port 5432 for both database connections. [Supabase database connections](https://supabase.com/docs/guides/database/connecting-to-postgres)

`public.env`

```dotenv
SPENDPILOT_CONFIG_DIR=/home/ubuntu/.config/spendpilot
PUBLIC_IPV4=YOUR_EC2_PUBLIC_IPV4
SPENDPILOT_ORIGIN=https://YOUR_EC2_PUBLIC_IPV4
NEXT_PUBLIC_SUPABASE_URL=https://YOUR_PROJECT.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_YOUR_KEY
LLM_LEDGER_LIMIT_USD=2
```

`app.env`

```dotenv
DATABASE_URL=YOUR_RESTRICTED_SPENDPILOT_APP_DATABASE_URL
SUPABASE_SECRET_KEY=YOUR_SUPABASE_SECRET_KEY
OPENAI_API_KEY=YOUR_OPENAI_API_KEY
LLM_PROVIDER=openai
LLM_READER_MODEL=gpt-6-luna
LLM_STRONG_MODEL=gpt-6.1-terra
LLM_MONTHLY_LIMIT_USD=10
```

`release.env`

```dotenv
MIGRATION_DATABASE_URL=YOUR_DATABASE_OWNER_URL
```

In **Supabase → Authentication → Users**, copy the user ID of each approved account, including your own. Use accounts you recognize or create directly for reviewers. Put one ID per line in `approved-user-ids.txt`. A line beginning with `#` is a comment. An empty file denies all signed-in users. The allowlist grants access to this deployment. Membership separately controls access to an existing SpendPilot organization.

```bash
cd "$HOME/.config/spendpilot"
chmod 600 public.env app.env release.env
chmod 644 approved-user-ids.txt
cd "$HOME/spendpilot"
```

The enclosing directory is private. The mounted allowlist is readable by the API container's unprivileged user. The web image receives the publishable key only. The API and worker share a persistent volume for the OpenAI spending ledger. The one-off release service receives the database owner URL.

## Build, launch, and verify

```bash
dc() {
  sudo docker compose --env-file "$HOME/.config/spendpilot/public.env" \
    -f deploy/compose.yaml "$@"
}

dc config --quiet
dc build api web
dc run --rm release alembic current
dc run --rm release alembic heads
```

If the database is behind the packaged revision, verify the database target and take a backup. Then run `dc run --rm release alembic upgrade head` before the setup check. Revision `0013` adds Approvals and `0014` adds department heads. [Supabase database backups](https://supabase.com/docs/guides/platform/backups)

Once the revisions match, run:

```bash
dc run --rm release
dc up -d --no-build --wait
dc ps
dc logs --tail=50 caddy api worker
```

From Windows, open `https://YOUR_EC2_PUBLIC_IPV4/sign-in`. Confirm the certificate is trusted, sign in with an approved account, open the sample company, and open a sample receipt. Confirm an unapproved account is denied. Check that the API and web services are healthy and the worker logs show `Worker ready`. Recorded example receipts can be replayed without calling OpenAI. Live receipt reading uses OpenAI billing. Caddy renews the IP certificate using the Let's Encrypt `shortlived` profile. [Let’s Encrypt IP certificates](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability)

If your local receipt worker uses the same Supabase database, stop the local worker once EC2 reports `Worker ready` so EC2 handles new receipt jobs.

Use `dc logs -f api worker caddy` to follow logs, `dc restart api worker web caddy` to restart the services, and `dc up -d --force-recreate --no-deps api` after editing the allowlist. Check the public IPv4 address after stopping and starting EC2. If it changes, update `PUBLIC_IPV4` and `SPENDPILOT_ORIGIN`, rebuild the web image, and recreate the API, web, and Caddy services before sharing the new link. [EC2 stop and start behavior](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Stop_Start.html)

## Update the existing AWS demo

Use `MuhammadMasood34/fyp-2-spendpilot` as the AWS source. Submit production changes to that repo’s `main` so team changes reach the branch used for releases. Keep the deployment credentials in the EC2 configuration directory.

Open EC2 Instance Connect and clone each release into a fresh directory. Record the commit and keep the previous release directory available.

```bash
mkdir -p "$HOME/spendpilot-releases"
release=$(mktemp -d "$HOME/spendpilot-releases/release.XXXXXX")
git clone --single-branch --branch main \
  https://github.com/MuhammadMasood34/fyp-2-spendpilot.git "$release" &&
cd "$release" &&
git rev-parse --short HEAD
```

From the new directory, define `dc` and run the build and revision checks above. If the revisions differ, finish the backup and migration before running the setup check and starting the release. Then sign in and check that **Approvals** opens successfully.

## Rehearse school approvals with four real accounts

1. Confirm the four people each have a Supabase email/password account. Add their four Supabase Auth user IDs to `$HOME/.config/spendpilot/approved-user-ids.txt`, preserving its existing entries, then use `dc up -d --force-recreate --no-deps api` to load the updated file.
2. One presenter opens **The Horizon School (sample)** and owns it. Complete any reset before adding the team because Reset creates a fresh sample workspace. The owner chooses **Team → Invite someone** for each of the other three people. Each person accepts their own link while signed in with the matching email and selects the shared school from their company menu.
3. In **Team → Departments**, put the four people in HR, Logistics, IT and Finance. Under **Department heads**, select the intended person in each department. Everyone can sign in from their own device or separate browser profile. The shared fictional sample-login password is optional and can be left unset for this demo.
4. As the sender, upload a sample PDF through **Receipts**, then choose **Approvals → New request → Document → Link a receipt or invoice**. Pick the uploaded receipt, choose the person marked **Head of Logistics**, and send. A file uploaded directly through the request also works.
5. As the reviewer, open **Approvals → Waiting for me**, open the linked receipt, and approve. Back in the sender’s **Sent by me**, check that it changes to **Approved** and shows who acted. Repeat with a fresh request and **Reject** to demonstrate the reason and timeline.
