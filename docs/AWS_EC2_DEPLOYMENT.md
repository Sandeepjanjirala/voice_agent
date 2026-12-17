# Vaani on AWS EC2 (t3.small, Ubuntu 24.04)

Prepared 17 December 2026 for a fresh `t3.small` (2 vCPU, 2 GiB RAM) running
Ubuntu Server 24.04 LTS, deployed as the `ubuntu` user. This is the AWS-specific
companion to [HOME_DEPLOYMENT.md](HOME_DEPLOYMENT.md) and
[VPS_DEPLOYMENT.md](VPS_DEPLOYMENT.md); it reuses the same scripts.

**Status.** The scripts and this guide were reviewed and the deployment tests were
run on the development machine. **Nothing has been run on a real EC2 instance.**
Every command below is a plan for the owner, not evidence that it works on AWS.
Public deployment is still subject to the gates in
[PRE_DEPLOYMENT_READINESS.md](PRE_DEPLOYMENT_READINESS.md). The LiveKit voice worker
does not run on this instance; it stays on LiveKit Cloud.

## What the audit found

| Area | Finding | Action |
| --- | --- | --- |
| EduNexa port | Nothing stopped Vaani from being configured onto port 8002. | `scripts/configure.py` now rejects `APP_PORT=8002` ("reserved for EduNexa"); Vaani keeps loopback port 8003. Test added. |
| Swap | Ubuntu EC2 images have no swap, and preflight did not mention it. A `--no-cache` image build on 2 GiB can be OOM-killed. | `scripts/preflight.sh` now logs a warning when no swap exists; `scripts/host-audit.sh` now lists `swapon --show`. This guide creates a 2 GiB swapfile. The swap-pressure gate (80%) is unchanged. |
| Config editing | The docs said `sudoedit deploy/.env.production`. `sudoedit` refuses files in a directory the calling user can write, and `ubuntu` owns the checkout. | Docs and the `first_time.py` hint now say `sudo nano`. |
| Disk | The default Ubuntu EC2 root volume is 8 GiB. Preflight needs 6 GiB free on the checkout filesystem and 3 GiB free for Docker, so an 8 GiB volume fails. | Launch with a 20 GiB gp3 volume (below). Thresholds are unchanged. |
| RAM check | Preflight requires 1,200 MiB `MemAvailable`. That is **kept unchanged**. A fresh instance should pass; once the stack is running, `update.sh` re-runs preflight and may refuse on 2 GiB (see "Capacity"). | Documented; do not lower the threshold. |
| Prerequisites | A fresh EC2 image has no Docker, Nginx or Certbot; `first_time.py` only reports them missing. | Install commands below. The missing-tools message now points here. |
| Architecture | `t3` is x86_64. Images are multi-arch (PostgreSQL and Redis are digest-pinned), `uv` is pulled by tag. | No change. Do not use Graviton (`t4g`) without re-testing the image build. |
| Resource limits | Container limits were sized for a 1 vCPU / 4 GB host. Their sum (1,760 MiB RAM, 2.05 CPU) exceeds a t3.small's capacity if every service hit its cap together. | **Not changed.** There is no measurement on a t3.small, so lowering caps would be a guess that could OOM-kill a service. Measure first (below). |

EduNexa stays isolated by design: Vaani uses its own Compose project
(`voice-agent`), its own Nginx site file marked "Managed by Vaani", its own
certificate for its own hostname, and loopback port 8003. The scripts refuse to
edit any Nginx file they do not own and never touch another project's containers.

## 1. Launch the instance (AWS console)

- **AMI:** Ubuntu Server 24.04 LTS (x86_64). **Type:** `t3.small`.
- **Storage:** one **20 GiB gp3** root volume (30 GiB if recordings will be kept
  on the instance). Turn on EBS encryption: the database and private recordings
  live on this volume.
- **Key pair:** your existing key. Log in as `ubuntu`.
- **Metadata:** require IMDSv2.
- **Elastic IP:** allocate one and attach it, so DNS survives a stop/start.
- **Security group, inbound only:**

  | Port | Source | Why |
  | --- | --- | --- |
  | 22 | your own IP | SSH |
  | 80 | 0.0.0.0/0 | Let's Encrypt HTTP-01 and the HTTPS redirect |
  | 443 | 0.0.0.0/0 | the dashboard and signed worker callbacks |

  Do **not** open 8002 or 8003 (both are loopback-only on the host), 5432 or 6379.
- **CPU credits:** `t3` is burstable, about 20% baseline per vCPU, and launches in
  *Unlimited* mode by default, so sustained load (image builds, heavy calls) can
  incur surplus-credit charges. Watch `CPUCreditBalance` in CloudWatch.

In Cloudflare create the approved `voice` **A** record pointing at the Elastic IP,
**DNS only** at first. Delete this hostname's AAAA record if one exists: the
instance has no IPv6 by default. Leave the EduNexa and apex records alone.

## 2. Prepare the host (SSH as `ubuntu`)

```bash
ssh -i YOUR_KEY.pem ubuntu@YOUR_ELASTIC_IP
```

Confirm the host before changing it:

```bash
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release   # Ubuntu 24.04
nproc                                                  # 2
free -m                                                # about 1.9 GiB total
df -h /                                                # at least ~15 GiB free
```

### 2.1 Add 2 GiB of swap

```bash
set -e
test -z "$(swapon --show --noheadings)"        # stop if swap already exists
test ! -e /swapfile
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-vaani-swap.conf
sudo sysctl -p /etc/sysctl.d/99-vaani-swap.conf
swapon --show
```

### 2.2 Install the required tools

Skip any tool that already works (for example if EduNexa already runs here; do not
replace packages it uses).

```bash
set -e
sudo apt-get update
sudo apt-get install -y ca-certificates curl git nginx certbot openssl python3
```

Docker Engine and Compose v2 from Docker's official apt repository
([reference](https://docs.docker.com/engine/install/ubuntu/)):

```bash
set -e
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Every Vaani command below uses `sudo`. Do **not** add `ubuntu` to the `docker`
group: that is root-equivalent access. Verify:

```bash
sudo docker compose version
systemctl is-active nginx docker
systemctl is-enabled certbot.timer
sudo nginx -t
```

### 2.3 Port check

```bash
sudo ss -lntp | grep -E ':(8002|8003)\b' || echo 'ports 8002 and 8003 are free'
```

On a fresh instance both are free. If EduNexa is already here, 8002 will be in
use: leave it alone. If 8003 is in use by something else, stop and choose another
loopback port with `--port` (never 8002).

## 3. Download the reviewed release

The destination must not exist. Never reuse the EduNexa checkout.

```bash
set -e
test ! -e "$HOME/vaani-vps"
git clone --branch deployment/shared-vps-production \
  https://github.com/Sandeepjanjirala/voice_agent.git "$HOME/vaani-vps"
cd "$HOME/vaani-vps"
read -r -p 'Approved full commit SHA: ' release_sha
git checkout --detach "$release_sha"
git rev-parse HEAD
git status --short
test -f docs/AWS_EC2_DEPLOYMENT.md
```

`git rev-parse HEAD` must print the approved SHA and `git status --short` must be
empty. If the repository is private, set up a read-only GitHub **deploy key** for
this instance and clone over SSH (`git@github.com:Sandeepjanjirala/voice_agent.git`),
with the key referenced from `~/.ssh/config`, because later `update.sh` runs
`git fetch` as `ubuntu`. Never put a token in the clone URL.

## 4. Check, configure, install

```bash
cd "$HOME/vaani-vps"
sudo bash scripts/host-audit.sh voice.sandeepwebsolutions.in
sudo python3 scripts/first_time.py prepare --domain voice.sandeepwebsolutions.in
sudo nano deploy/.env.production
sudo chmod 600 deploy/.env.production
sudo python3 scripts/first_time.py check
```

Replace the hostname if the owner confirms a different one. In the editor set only
`ACME_EMAIL`. Keep every generated key, keep `CONTACT_DIALING_ENABLED=false`, and
leave provider credentials and the outbound allowlist empty for this first,
dashboard-only install. `prepare` generates the keys once and never overwrites an
existing file. Do not copy a Windows `.env.local` here.

`check` runs preflight. It must pass with these defaults, which are **not** to be
lowered: 1,200 MiB available RAM, 6 GiB free for the checkout, 3 GiB free for
Docker, swap use at most 80%, DNS resolving, port 8003 free. A passing check is
not production approval.

After the owner's explicit approval:

```bash
read -r -p 'Approved full commit SHA: ' release_sha
sudo python3 scripts/first_time.py install --release "$release_sha" --approved
```

This builds the backend image (expect several minutes on t3.small; run it in a
quiet window), starts PostgreSQL, Redis, Django, Celery and one Beat on loopback,
and runs the local health check. It does not touch Nginx.

## 5. Publish HTTPS

Preview first, read the printed file, then apply. Applying does a global graceful
Nginx reload, which activates any other pending Nginx changes too.

```bash
sudo bash scripts/configure-nginx.sh
sudo bash scripts/configure-nginx.sh --apply --issue-certificate --check-renewal
sudo bash scripts/healthcheck.sh --public
sudo bash scripts/manage.sh createsuperuser
```

Then in Cloudflare turn the hostname's proxy on and set SSL/TLS to
**Full (strict)** (check any zone-wide setting against EduNexa first). Rerun
`sudo bash scripts/healthcheck.sh --public`. Open
`https://voice.sandeepwebsolutions.in` and sign in with the account just created.
If EduNexa runs on this instance, load its site again after the reload.

Calling stays off. Worker deployment and calling activation are separate,
separately approved steps in [VPS_DEPLOYMENT.md](VPS_DEPLOYMENT.md).

## 6. Capacity on a t3.small

| Service | Memory cap | CPU cap |
| --- | --- | --- |
| PostgreSQL | 384 MiB | 0.50 |
| Redis | 160 MiB | 0.15 |
| Web (Gunicorn) | 512 MiB | 0.75 |
| Celery worker | 512 MiB | 0.50 |
| Beat | 192 MiB | 0.15 |
| **Sum** | **1,760 MiB** | **2.05 of 2 vCPU** |
| Migration (runs once, before web/worker/Beat start) | 512 MiB | 0.75 |

These are ceilings, not usage. In local tests on the development machine the whole
stack used about 421 MiB idle and 471 MiB at peak under a short load test
([DEPLOYMENT_MEASUREMENTS.md](DEPLOYMENT_MEASUREMENTS.md)). That is not a t3.small
measurement and not a soak test.

What this means in practice:

- **First deployment** should pass the 1,200 MiB check on a fresh instance.
- **After deployment**, idle stack plus Ubuntu, Docker and Nginx leave roughly
  1.0 to 1.2 GiB available (an estimate, not measured). `scripts/update.sh` re-runs
  preflight with the stack running, so it **may stop with "Insufficient available
  RAM"**. That is the check working as designed. Do not lower the threshold.
  Options: resize the instance to `t3.medium` (stop, change type, start; the
  Elastic IP is kept) for update windows or for production, or reduce other load.
- If EduNexa shares this instance, 2 GiB is very tight. Take the snapshot below
  during EduNexa's peak before deciding.

Take this measurement after the first install and again during busy use, before
changing any limit:

```bash
free -m
swapon --show
sudo docker stats --no-stream
sudo bash scripts/healthcheck.sh
```

Watch for sustained swap use, container restarts and `OOMKilled`
(`sudo docker inspect --format '{{.State.OOMKilled}}' CONTAINER`). The limits are
environment variables in `deploy/.env.production` (`WEB_MEMORY_LIMIT`,
`POSTGRES_MEMORY_LIMIT`, and so on), so they can be changed from measured data
without code changes. Changing them needs a quiet, reviewed recreation; do not
edit and restart during calls.

## 7. Backups, updates, rollback

Use the existing procedures unchanged: `sudo bash scripts/backup.sh --verify-restore`,
`sudo bash scripts/update.sh origin/main`, `sudo bash scripts/rollback.sh
--confirm-schema-compatible`, and [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md).
On EC2, also copy backups and the encryption keys off the instance (for example
to an encrypted S3 bucket in `ap-south-1`) and take EBS snapshots. Back up the
keys in `deploy/.env.production` separately from database dumps; losing them
loses every stored phone number and recording.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| `Missing prerequisites: ...` | Section 2.2 was skipped or incomplete. |
| `Insufficient disk space` / `Insufficient Docker build space` | Root volume too small. Enlarge it in the console, then run `lsblk`, `sudo growpart /dev/nvme0n1 1` and `sudo resize2fs /dev/nvme0n1p1` (confirm device names with `lsblk` first). |
| `Insufficient available RAM` | See section 6. Do not lower `DEPLOY_MIN_AVAILABLE_MB`. |
| `Swap pressure is too high` | Wait for other load to finish, or resize the instance. |
| `WARNING: no swap is configured` | Section 2.1. |
| `APP_PORT 8002 is reserved for EduNexa` | Use `--port 8003` (the default). |
| `DNS does not resolve` | The A record is missing or has not propagated; check it points at the Elastic IP. |
| Certificate issuance fails | Security group does not allow port 80, the Cloudflare proxy is already on, or a stale AAAA record exists. Keep **DNS only** until issuance succeeds. |
| `sudoedit: ... editing files in a writable directory is not permitted` | Use `sudo nano`, as in section 4. |
| `Port 8003 is used by something other than this Voice Agent web service` | Another process holds 8003; choose another loopback port, never 8002. |

## Not verified

- No command here has run on a real EC2 instance, including package names, the
  Docker repository steps and the disk-growth commands.
- Memory and CPU on a t3.small are unmeasured, including headroom beside EduNexa.
- Image build time and CPU-credit use on a t3.small are unknown.
- Security scanning, application-security review and the other gates in
  [PRE_DEPLOYMENT_READINESS.md](PRE_DEPLOYMENT_READINESS.md) are separate from this audit.
