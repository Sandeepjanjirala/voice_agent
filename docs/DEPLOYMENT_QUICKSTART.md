# Vaani deployment commands

Prepared on 28 November 2026 for the shared Ubuntu VPS. Start with the read-only
checks below. **Deployment is not approved.** The current release has unresolved
application-security and host-verification gates in
[PRE_DEPLOYMENT_READINESS.md](PRE_DEPLOYMENT_READINESS.md).

The configured hostname is `voice.sandeepwebsolutions.in`; it still needs owner
confirmation. Port 8003 and project `voice-agent` are proposed defaults. Existing
EduNexa configuration, its database, and its ports must stay separate.

## 1. Read-only checks you can run now

Open your existing SSH connection to the intended VPS. Paste this block into its
Ubuntu terminal, **not Windows PowerShell**. Missing commands should be reported;
do not install anything to make the audit pass. These commands do not start or
stop containers, pull images, change configuration, or reload services. Normal
SSH/sudo/system audit logging may still occur.

```bash
date -u
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
uname -rm
nproc
uptime
free -m
vmstat 1 11
df -hT
df -ih
sudo docker version --format 'client={{.Client.Version}} server={{.Server.Version}} arch={{.Server.Arch}}'
sudo docker compose version
sudo docker info --format 'root={{.DockerRootDir}} driver={{.Driver}} cpus={{.NCPU}} memory={{.MemTotal}} cgroup={{.CgroupVersion}}'
sudo docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Status}}'
sudo docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}'
sudo docker system df
sudo ss -lntp
sudo nginx -t
systemctl is-active nginx docker
timedatectl show -p NTPSynchronized
systemctl list-timers --all --no-pager
getent ahosts voice.sandeepwebsolutions.in
```

Send the output for review, together with the intended hostname. Do not include
passwords, private keys, `.env` contents, complete `docker inspect` output, or
`nginx -T` output. Hostnames/IP addresses in the inventory can be redacted if
needed, keeping service names and port numbers distinguishable.

These checks are an initial snapshot. Repeat CPU/RAM observations during normal
EduNexa peak use. The first `vmstat` row is a since-boot average; use the following
ten rows for the sample. To check a certificate already present at the proposed
standard path, this separately reads only its public metadata:

```bash
sudo openssl x509 \
  -in /etc/letsencrypt/live/voice.sandeepwebsolutions.in/fullchain.pem \
  -noout -dates -issuer -ext subjectAltName
```

A missing certificate is expected before first setup. A differently named
Certbot lineage must be identified privately, not guessed. Nginx syntax passing
does not prove that the intended virtual host or EduNexa route is correct.
`scripts/preflight.sh` is for the later deployment stage: it starts temporary
configuration containers and can pull a missing helper image, so it is not part
of this strictly read-only inventory.

## 2. First backend deployment after approval

First close the readiness gates, including refreshed and tested PostgreSQL/Redis
images. Confirm the hostname, available loopback port, checkout location and
approved commit. The commands below describe the current scripts; they are not
authorization to run them or clearance of remaining application-security and host checks.

Create a dedicated checkout as the usual deployment account. The destination
must not already exist. Never reuse the EduNexa checkout.

```bash
set -e
test ! -e "$HOME/vaani-vps"
git clone --branch deployment/shared-vps-production \
  https://github.com/Sandeepjanjirala/voice_agent.git "$HOME/vaani-vps"
cd "$HOME/vaani-vps"
read -r -p 'Approved full commit SHA: ' release_sha
git checkout --detach "$release_sha"
git status --short
git rev-parse HEAD
```

Stop if cloning, checkout, or any subsequent command fails. Confirm HEAD is the
reviewed commit and the checkout is clean before proceeding. If the branch has
been removed after an approved merge, clone `main` instead and select the approved
commit. The assessed PR head was `7bcd669103dc58a5360ccbc4007853f477fa0856`;
that does not make it a production-approved release.

In Cloudflare, create only the approved `voice` A record pointing at the verified
VPS IPv4 address. Start DNS-only for origin certificate validation. Correct only
this hostname's conflicting AAAA record if IPv6 is unavailable. Preserve EduNexa
and apex records. Then, after the separate deployment approval:

```bash
set -e
sudo bash scripts/deploy.sh \
  --domain voice.sandeepwebsolutions.in --port 8003 --project voice-agent
sudo bash scripts/healthcheck.sh --local-only
sudo nano deploy/.env.production
sudo chmod 600 deploy/.env.production
sudo bash scripts/configure-nginx.sh
```

For this first dashboard-only start, set `ACME_EMAIL` privately and keep calling
disabled. Preserve all generated secrets. If importing existing data, its original
contact/recording encryption keys and lookup key must be restored before import;
a fresh setup does not copy your local database or recordings automatically.

The final command prints an Nginx candidate for review. After host configuration
approval, a clean `nginx -t`, and confirmation that no other site's pending changes
will be activated by the global graceful reload:

```bash
set -e
sudo bash scripts/configure-nginx.sh --apply --issue-certificate --check-renewal
sudo bash scripts/healthcheck.sh --public
sudo bash scripts/manage.sh createsuperuser
```

If a valid matching certificate already exists, omit `--issue-certificate`.
For a different existing lineage use `--certificate-name ACTUAL_LINEAGE` after
verification. Check EduNexa's existing HTTPS route again after the reload.

Set Cloudflare to **Full (strict)**, enable proxying for this hostname, and run:

```bash
sudo bash scripts/healthcheck.sh --public
```

Do not put browser challenges on signed machine callbacks or cache authenticated
pages/private recordings. Sign in and verify employee editing, call-result access,
theme/UI and permissions using synthetic records. This is backend verification;
it does not prove telephony. Incoming calls remain deferred.

The LiveKit worker has its own image and Cloud deployment. No voice worker runs
on this VPS. Its deployment, secret changes, and any real test call require their
own approval; follow [VPS_DEPLOYMENT.md](VPS_DEPLOYMENT.md#5-independent-livekit-cloud-worker-deployment).

## 3. Future approved application updates

Once the reviewed release is on `main`, use the same account and checkout:

```bash
set -e
cd "$HOME/vaani-vps"
sudo bash scripts/update.sh origin/main
sudo bash scripts/healthcheck.sh --public
```

Before merge, `origin/deployment/shared-vps-production` can be selected only if
that release is explicitly approved. Do not precede this with `git pull`, reset,
or a manual checkout: the script verifies the deployed revision, fetches the
target, requires a fast-forward, verifies a backup, drains work, migrates, and
checks health. Stop on failure and inspect the reported recovery state.

This command does **not** guarantee an OS refresh, update PostgreSQL/Redis, or
redeploy the Cloud worker. At the same source revision it skips rebuilding unless the owner selects `--rebuild`.
Use the separate [security update strategy](SECURITY_UPDATE_POLICY.md).
Configuration-only changes also need a quiet, reviewed recreation procedure;
rerunning `deploy.sh` on an existing installation does not provide the update
script's active-work guard. Do not edit secrets and restart during calls.

## 4. Backups and rollback

Database backup with a real isolated restore drill:

```bash
sudo bash scripts/backup.sh --verify-restore
```

For matching database and encrypted recordings, use an approved quiet window;
this pauses Vaani briefly:

```bash
sudo bash scripts/backup.sh --recordings --verify-restore
sudo bash scripts/healthcheck.sh --public
```

Copy the completed dump, checksum, and optional recording archive/checksum to
the owner's approved encrypted off-server destination. Keep encryption keys and
production configuration in a separate secret backup. The dump as a whole is not
encrypted by `pg_dump`. Off-server copying and scheduling are not automatic.

After reviewing migration compatibility, code-only rollback is:

```bash
sudo bash scripts/rollback.sh --confirm-schema-compatible
```

This restores the recorded previous app image/source while retaining the current
database and audio. It does not reverse schema/data changes or roll back the
PostgreSQL/Redis images. For data recovery use
[DISASTER_RECOVERY.md](DISASTER_RECOVERY.md); never delete volumes or recovery
markers to bypass a failure.
