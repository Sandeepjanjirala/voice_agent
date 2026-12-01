# Vaani security update strategy

Prepared on 28 November 2026. Retain Python 3.12, Debian Trixie, the locked
application dependency groups, and the separate Django/LiveKit processes.
Security work must preserve UI changes, databases, recordings and recovery keys.
No update or deployment is authorized by this document.

## Ownership and response

The repository/deployment owner should assign one maintainer to review advisories,
record decisions, and prepare tested releases. The owner approves production and
Cloud worker changes. The following is a proposed operating schedule, not an
already configured job or notification service:

| Trigger | Action |
| --- | --- |
| Every week and before every release | Refresh advisory databases; scan the exact backend, voice, PostgreSQL, Redis and bootstrap images. Review host Ubuntu/kernel/Nginx separately. |
| Confirmed reachable critical/high issue or exploitation reported for an enabled feature | Triage the same day; disable/restrict the affected route if necessary and prepare an urgent tested patch. Do not wait for the weekly cycle. |
| Supported fix for a conditional/unreachable finding | Prepare it in the next maintenance release, normally within seven days; document any delay and compensating controls. |
| No supported fix | Keep the finding open, recheck weekly, and re-evaluate immediately if configuration or input reachability changes. |
| 1 December 2026 | Check whether the announced OpenSSL fixes actually shipped and whether Debian/wheel maintainers have incorporated them. A scheduled date is not an installed fix. |
| Monthly | Review support lifetimes, pinned dependencies, backup restore evidence, capacity trends, certificate renewal and native dependency inventories. |

The image-security workflow builds/scans all four images weekly and on manual dispatch. It retains complete reports and fails on HIGH/CRITICAL findings. Weekly scheduling starts after an approved merge to the default branch. Application HIGH findings still fail this gate. This does not scan later VPS builds.

## Independent component tracks

| Component | Current evidence and required update path |
| --- | --- |
| Debian Trixie system packages | Keep stable/security repositories. Rebuild with fresh base resolution and an uncached apt update/upgrade layer. Do not mix Debian unstable packages into stable to erase scanner findings. |
| System OpenSSL | The reviewed images contain 3.5.9. Upstream announced 3.5.10 fixes for 1 December; verify release and Debian package status before accepting a replacement. |
| `psycopg-binary` | Version 3.3.9 bundles libpq 18.6, OpenSSL 3.5.9 and Kerberos libraries. Updating Debian does not replace these files. Select a patched upstream wheel and update `uv.lock`, then inspect the bundled libraries and test Django/PostgreSQL, migrations and restore. The prior build recipe references krb5 1.22.2; do not mistake that for a patched 1.22.3 binary. |
| `cryptography` | Version 50.0.2 reports embedded OpenSSL 4.0.3. Track a wheel containing the announced 4.0.4 fix independently of the system package. Retest contact/audio encryption with original test keys and historical fixture ciphertext. |
| LiveKit, PyAV/FFmpeg, RTC, ai-coustics and other native voice libraries | Follow upstream security/release notes and inspect the wheel's actual native inventory. Audio decoding is a real input path; zero Python-metadata findings does not clear bundled codecs. Review compatible dependency updates in an isolated branch; do not blindly upgrade SDK versions or change speech behavior. |
| PostgreSQL server and image | The tested image identifies PostgreSQL 17.11. Review the supported 17.12 security release and its migration/reindex/extension notes; stay on major 17 for this maintenance change. Scan both the OS and source-built server version. Test against a separate restored database before touching an existing volume. |
| Redis server and image | The tested Redis 7.4.11 image uses end-of-support Alpine 3.21.8. Refresh to a supported base and compatible Redis 7 release, verify server release notes, then test broker/cache reconnect, pending-work reconciliation, rate limits and memory exhaustion behavior. No major-version jump is required merely to refresh the base. |
| Configuration helper | `scripts/lib/deployment.sh` currently defaults to `python:3.12-slim-bookworm`. It is a temporary network-disabled helper, not either Trixie application runtime. It mounts the checkout writable and needs its own supported-version/digest review. |
| Ubuntu, Docker Engine, Nginx and Certbot | Patch through a separately approved host maintenance plan coordinated with EduNexa. Application rebuilds do not patch the shared kernel, Docker daemon or host TLS terminator. |

Sources: [OpenSSL November advisory](https://openssl-library.org/news/secadv/20261124.txt),
[Debian tracker](https://security-tracker.debian.org/tracker/),
[PostgreSQL 17.12 release notes](https://www.postgresql.org/docs/release/17.12/),
[Alpine support](https://alpinelinux.org/releases/),
[LiveKit container requirements](https://docs.livekit.io/deploy/agents/builds/).

## Build and scan without changing production

Run this on a trusted Linux build/test machine with adequate disk and memory,
from a clean checkout of the approved candidate. These commands only prepare
local images/reports; they do not publish or deploy them.

```bash
set -e
test -z "$(git status --porcelain)"
revision="$(git rev-parse HEAD)"
docker build --pull --no-cache --file deploy/Dockerfile.web \
  --label "org.opencontainers.image.revision=$revision" \
  --tag "vaani-review-backend:$revision" .
docker build --pull --no-cache --file Dockerfile \
  --label "org.opencontainers.image.revision=$revision" \
  --tag "vaani-review-voice:$revision" .
trivy image --config '' --ignorefile '' --scanners vuln --format json \
  --output backend-security.json "vaani-review-backend:$revision"
trivy image --config '' --ignorefile '' --scanners vuln --format json \
  --output voice-security.json "vaani-review-voice:$revision"
docker image inspect --format '{{.Id}} {{json .RepoDigests}}' \
  "vaani-review-backend:$revision" "vaani-review-voice:$revision"
```

Use a reviewed scanner installation and fresh database. Do not set environment
overrides that suppress findings; preserve every severity, unfixed findings, raw
reports, scanner/database versions, timestamps and report hashes. Compare counts
using the same scanner and counting unit. Image IDs and registry digests are
different identifiers; record both where available.

`--pull` alone does not force apt to run when Docker reuses its cached RUN layer.
The explicit `--no-cache` addresses that during assessment builds.
[Docker documents this cache behavior](https://docs.docker.com/build/cache/invalidation/).
Neither flag replaces bundled wheel libraries while `uv.lock` stays unchanged.

For each replacement datastore/helper image, resolve a supported exact tag and
digest, scan it, and record its server/package versions. Do not reuse a mutable
tag's old scan for a newly pulled image. Preserve the old images for rollback;
no global prune, factory reset, distribution removal, or live-container package
upgrade is part of this procedure.

## Verification before accepting an update

1. Run Ruff and the complete suite on SQLite and PostgreSQL, using an isolated
   test database. Keep the Django/voice boundary tests and existing UI checks.
2. Run `tests/deployment/image_compatibility.py` independently in each immutable
   image, with networking disabled, read-only root, no extra capabilities and
   `no-new-privileges`. Check native audio, CA/TLS, libpq, encryption, assets and
   backup tooling; a successful import alone is insufficient.
3. Run the five-service backend stack with synthetic data. Verify migrations,
   static files, worker/Beat, DB/cache, encrypted private storage, restarts and
   actual database/audio restore. Review datastore extension/collation changes.
4. Scan the exact resulting artifacts again. Keep remaining findings and record
   affected function, required input/privilege, whether that input reaches the
   function, mitigation, fix availability, review owner and next review date.
5. Soak the approved staging release under representative dashboard/job load.
   Confirm CPU/RAM/disk headroom and unchanged EduNexa behavior if sharing a host.
6. Approve backend and LiveKit Cloud releases independently. A real provider call
   needs separate owner approval; keep incoming calls deferred.

## Release and rollback constraints

Application builds now use `--pull --no-cache`. The updater skips unchanged revisions by default; approved `scripts/update.sh --rebuild origin/main` forces the guarded backup/drain/rebuild/health flow. First installation also builds hardened datastores uncached. Updates do not recreate existing datastores.

Prepare a new reviewed security commit that updates the base digest and/or a
versioned cache input before the runtime apt layer, plus locked dependencies when
required. Merely editing a comment or later application file does not invalidate
an earlier apt layer. Use the guarded application update flow for that new commit;
never retag the accepted image or edit `deploy/.state` to force a refresh.

Current deployment scripts build on the VPS and do not promote a pre-scanned
immutable artifact or offer a pre-start scan gate. The same source SHA can yield
different packages when upstream repositories change. Before public acceptance,
record and assess the actual built image, and keep the site restricted while any
new differences are reviewed. A future image-promotion enhancement needs its own
review/tests; no nonexistent promotion command is prescribed here.

PostgreSQL/Redis replacement is a separate approved maintenance operation;
routine backend `update.sh` is not sufficient. Back up and test restoration,
drain activity, preserve volume names and credentials, and verify the new
same-major service before reopening traffic. The exact replacement commands
depend on the selected image digest and current deployment state. Do not
substitute an unreviewed `compose up` or recreate a database blindly.

Code rollback does not reverse migrations, patch database contents, or roll back
the datastore image. Review schema compatibility and preserve the last working
app image, datastore identity, paired backups, original keys and deployment state.
Use [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md) for a separately approved data
recovery. The LiveKit Cloud release has its own rollback and runtime restrictions;
backend Compose capability settings must not be assumed to apply there.
