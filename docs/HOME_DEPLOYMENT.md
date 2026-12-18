# First deployment from your home laptop

Your office PC is for development. Your home laptop opens an SSH session; the
backend runs on your **Ubuntu VPS**, alongside EduNexa. The LiveKit voice worker
runs separately. You do not need to give this assistant your server credentials.
Docker Desktop is not required on the laptop just to operate the VPS.

**Current assessment (1 December 2026):** automation and hardened datastores passed local verification. Public production still requires host capacity, recovery/TLS checks and application security review. See [current readiness](READINESS_2026-12-01.md).
The new helper does not scan images or turn a preflight pass into security approval.
Resolve those gates before installation with real data/public access.

## Before leaving the office

Have the final changes reviewed, tested, committed and pushed to the approved
release branch. Include the intended UI changes deliberately; local uncommitted
files cannot be downloaded by your home laptop. Do not commit `.env` files,
databases, recordings, backups or private keys. Use the final reviewed commit SHA reported with this release.

Record the **full approved commit SHA** after that review. Do not use an old SHA
from an earlier report: it will not contain this new setup helper. You can find
the SHA on GitHub or with `git rev-parse HEAD` in the approved clean checkout.

This procedure creates a fresh, separate production database. It does not delete
or upload your office database. If you want existing data migrated, stop before
installation and use the reviewed backup/restore procedure with the original
encryption and lookup keys. Never replace those keys on an existing database.

## 1. Connect from home

In **Windows PowerShell** on your home laptop:

```powershell
ssh YOUR_USER@YOUR_VPS_IP
```

Replace the placeholders with your existing VPS login. Verify any first-use SSH
host-key fingerprint using your hosting provider's console. Enter your password
privately or use your existing SSH key; do not put credentials into a command URL.
Everything below runs in the **Ubuntu SSH terminal**, unless stated otherwise.

## 2. Download the reviewed code into its own folder

Run each block in order; stop on any error. This deliberately refuses an existing
destination instead of overwriting an installation or the EduNexa checkout.

```bash
set -e
test ! -e "$HOME/vaani-vps"
git clone --branch deployment/shared-vps-production https://github.com/Sandeepjanjirala/voice_agent.git "$HOME/vaani-vps"
cd "$HOME/vaani-vps"
read -r -p 'Approved full commit SHA: ' release_sha
git checkout --detach "$release_sha"
git rev-parse HEAD
git status --short
test -f scripts/first_time.py
```

Confirm the printed SHA is the approved one and status is empty. If the release
branch was removed after an approved merge, clone `main` and still select the
approved SHA. For a private repository, authenticate Git privately using your
normal GitHub SSH key or credential manager; do not embed a token in the URL.

## 3. Prepare configuration and check the VPS

Confirm your hostname first. The example below uses the previously proposed
`voice.sandeepwebsolutions.in`; substitute your actual hostname if different.

```bash
sudo bash scripts/host-audit.sh voice.sandeepwebsolutions.in
sudo python3 scripts/first_time.py prepare --domain voice.sandeepwebsolutions.in
sudo nano deploy/.env.production
sudo python3 scripts/first_time.py check
```

In the editor, set `ACME_EMAIL` to your certificate contact email. Keep generated
keys unchanged. Keep `CONTACT_DIALING_ENABLED=false`, the outbound allowlist empty
and provider credentials unset for the initial dashboard-only setup. Do not copy
the office `.env.local`. Preparation creates a mode-600 environment; repeating the
same command validates it without replacing secrets. Different domain/port/project
arguments against an existing file stop for review.

The VPS needs Python 3, Git, Docker Engine with Compose v2, host Nginx, Certbot,
curl and the standard Ubuntu system utilities. The helper reports missing tools
without installing them. Use the [official Ubuntu Docker installation guide](https://docs.docker.com/engine/install/ubuntu/)
only after reviewing the existing host installation; do not remove/replace packages
used by EduNexa to make the checks pass. The account must have sudo access.

The check validates configuration, available RAM/disk, Docker/Compose, project
ownership, the proposed port, DNS and existing certificates. It may pull/start a
temporary configuration container. It does not deploy backend services. Defaults
are project `voice-agent`, loopback port 8003, at least 1,200 MiB available RAM,
6 GiB checkout free space and 3 GiB Docker storage free space. Check normal EduNexa
peak load too: a passing snapshot is not a capacity guarantee on a shared 1-vCPU
server. Never lower thresholds just to pass. No actual VPS checks were run here.

In Cloudflare, create only the selected voice hostname's A record pointing at the
VPS IPv4 address, initially **DNS only**. Resolve a conflicting voice AAAA record
if the VPS has no working IPv6. Preserve existing EduNexa/apex records. DNS must
resolve before the check can pass; certificate issuance also requires inbound
port 80 and eventual HTTPS access on 443.

## 4. Install the approved backend

Only after the security/host review and your deployment approval:

```bash
read -r -p 'Approved full commit SHA: ' release_sha
sudo python3 scripts/first_time.py install --release "$release_sha" --approved
```

This verifies the commit and clean checkout, then uses the existing guarded
deployment script to check prerequisites, build the backend, create isolated
PostgreSQL/Redis services, migrate, start Django/Celery/beat and check local health.
It does not install a voice worker, activate calling, apply Nginx or expose port
8003 publicly. It refuses an existing completed installation: use update below.
An interrupted deployment retains recovery markers and volumes; follow the
[deployment recovery instructions](VPS_DEPLOYMENT.md), not a reset or volume deletion.

## 5. Publish HTTPS and create your login

Preview the proposed Vaani Nginx file first:

```bash
sudo bash scripts/configure-nginx.sh
```

Read the generated file at the printed path. Confirm hostname, loopback port and
certificate path. Check there are no unrelated pending Nginx changes: applying
this site performs a global graceful reload, which can activate them too.
After your approval, for a hostname without an existing certificate:

```bash
sudo bash scripts/configure-nginx.sh --apply --issue-certificate --check-renewal
sudo bash scripts/healthcheck.sh --public
sudo bash scripts/manage.sh createsuperuser
```

For an existing matching certificate omit `--issue-certificate`; use the
documented `--certificate-name` option if its lineage name differs. The setup
checks Nginx syntax and preserves unrelated site files. Verify EduNexa still works.

Open `https://YOUR_CONFIRMED_HOSTNAME` and sign in with the account just created.
Check employee editing, the theme and synthetic call-result pages. Configure
Cloudflare **Full (strict)** for this hostname after origin HTTPS works, preserving
the existing application's TLS settings; enable proxying and rerun public health.
Full (strict) requires a valid, hostname-matching origin certificate:
[Cloudflare requirements](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/).
Do not cache authenticated pages or private recordings, or challenge signed API
callbacks. Check any zone-wide setting against EduNexa before changing it.

## 6. Backup before real use; connect the voice worker separately

```bash
sudo bash scripts/backup.sh --verify-restore --recordings
```

Recording-inclusive backup briefly pauses/drains Vaani. Keep an encrypted off-VPS
copy of the backup and a separately protected copy of the production environment
and encryption keys. Set and verify a backup schedule before real use; this helper
does not invent an offsite destination or automatically schedule backups.

The dashboard being online does not mean telephone calls are ready. Follow the
[separate LiveKit Cloud worker deployment](VPS_DEPLOYMENT.md#5-independent-livekit-cloud-worker-deployment)
after separate approval. Configure provider credentials privately, match callback
secrets and keep calling disabled until an approved test. Incoming calls can wait.

## Future approved updates

After the reviewed changes have been merged to `main`, SSH from home and run:

```bash
cd "$HOME/vaani-vps"
sudo bash scripts/update.sh origin/main
sudo bash scripts/healthcheck.sh --public
```

Do not run `git pull` first. The updater verifies backups, fetches a fast-forward
release, drains work, migrates and checks health. Before merge, only an explicitly
approved release on `origin/deployment/shared-vps-production` should be selected.
It does not refresh datastore images or redeploy the voice worker. Same-commit
updates skip image builds unless an approved update uses `--rebuild`; use the [security update policy](SECURITY_UPDATE_POLICY.md)
for OS/native-library refreshes. For failures, stop and follow the documented
rollback procedure; do not assume a code rollback can undo database migrations.
