# Final local readiness review — 1 December 2026

This report supersedes the November 28 assessment. No VPS deployment, merge,
real call, data deletion or remote configuration change was performed.

## Decision

| Target | Decision |
| --- | --- |
| Isolated staging, synthetic data, calling disabled | GO for controlled testing |
| Shared Ubuntu VPS staging | NO-GO until actual host checks and owner approval |
| Public production | NO-GO until host, recovery, TLS and remaining security risks are reviewed |

The 1-vCPU/4-GB host has not been measured. Local tests cannot certify EduNexa
peak-load headroom. Keep the LiveKit worker on its separate runtime. Use only
`deploy/compose.shared.yaml` on this shared host: host Nginx terminates HTTPS;
Vaani publishes only loopback port 8003. PostgreSQL/Redis have no published ports,
and project-scoped networks/volumes isolate their data. Do not use the standalone
Caddy Compose stack alongside host Nginx.

## Verified fixes and tests

- Retained Debian Trixie application images, non-root execution and process separation.
- PostgreSQL 17.12 stays on the existing major version. Its official Alpine 3.24
  image is patched during build. Replaced the obsolete Go-based `gosu` executable
  with Alpine `su-exec`; verified the exact entrypoint replacement and privilege drop.
- Redis stays on supported 7.4, updated to 7.4.12 Alpine 3.22 and patched during build.
- Both hardened datastore scans report **zero findings** with Trivy 0.76.2.
  This is scanner coverage, not proof that every compiled component is vulnerability-free.
- Actual synthetic PostgreSQL 17.11 → 17.12 reuse of the same volume preserved data.
- Both full Linux suites passed: **1,186 tests on PostgreSQL and 1,186 on SQLite**,
  zero skips. All three Chromium suites (dashboard, calling, platform) passed
  using fake providers. No real calls were made.
- Both application-image offline probes passed. Isolated five-service Compose
  startup, migrations, readiness, storage, database/recording recovery and
  interrupted-restore checks passed. Eleven Nginx regression tests passed.
- Existing employee-editor simplification, explicit edit/save actions, workspace
  bootstrap and UI changes were preserved and exercised by these tests.
- First-time helper checks prerequisites, approved SHA, clean checkout and existing
  installation state. Failed checks stop the flow; it never configures Nginx or
  the voice worker automatically. Calling remains disabled in generated defaults.
- Application builds now pull fresh bases without cached package layers.
  `update.sh --rebuild origin/main` supports an approved same-commit security rebuild.
  First installation builds hardened datastores; routine updates do not replace
  existing datastore containers. Existing installations need separately reviewed
  backup/drain/datastore maintenance, retaining original keys and volume names.

## Remaining application findings

The November 30 scans each contain **100 distinct vulnerability IDs**, including
**13 HIGH IDs**, represented by 217 binary-package matches (49 HIGH, 78 MEDIUM,
77 LOW, 13 UNKNOWN), and **zero CRITICAL**. No findings were excluded. Complete
IDs, versions, source links, image IDs and raw-report SHA256 hashes are retained in
[the machine-readable report](READINESS_SECURITY_FINDINGS_2026-11-30.json).

Each HIGH was checked against its official Debian tracker entry. No demonstrated
attacker-controlled public Django route was found for these HIGH findings; that
is a reachability assessment, not a patch or blanket production clearance.

| Official Debian finding | Exposure and mitigation |
| --- | --- |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | ncurses infocmp overflow; application does not invoke infocmp on caller input. |
| [CVE-2026-107494](https://security-tracker.debian.org/tracker/CVE-2026-107494) | OpenSSL QUIC queue exhaustion; no OpenSSL QUIC endpoint is configured. |
| [CVE-2026-119373](https://security-tracker.debian.org/tracker/CVE-2026-119373) | SQLite FTS5; production uses PostgreSQL, with no arbitrary SQLite SQL import. |
| [CVE-2026-119374](https://security-tracker.debian.org/tracker/CVE-2026-119374) | Crafted SQLite database/FTS5; no untrusted database import route. |
| [CVE-2026-119379](https://security-tracker.debian.org/tracker/CVE-2026-119379) | SQLite changeset handling; no changeset upload/apply feature. |
| [CVE-2026-124709](https://security-tracker.debian.org/tracker/CVE-2026-124709) | OpenSSL QUIC stream retention; QUIC server is not enabled. |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | systemd-homed escalation; homed is absent, source-package match remains. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | ACL symlink traversal requires privileged pathname processing; non-root/capability restrictions and no application ACL route. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | Mount helper escalation; mount CLI removed, no SYS_ADMIN capability. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | Privileged nsenter cgroup operation; not used by application, do not introduce it operationally. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | Mount subdirectory traversal; mount removed; affected shared libraries remain reported. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | Bind mount race; same privilege restrictions, libmount remains reported. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Perl Archive::Tar allocation; module absent, perl-base source match retained. |

The [OpenSSL advisory](https://openssl-library.org/news/secadv/20261124.txt)
announced fixes for December 1. At this review, the official 3.5 release-notes page
still listed 3.5.9; an announced date is not evidence of an installed fix.
Track Debian stable/security packages and patched wheels independently.
`psycopg-binary` bundles libpq/OpenSSL/Kerberos; `cryptography` bundles OpenSSL.
An apt upgrade does not patch those copies. Native media libraries process provider
input and require continuing upstream review beyond package metadata scans.
See [the security update policy](SECURITY_UPDATE_POLICY.md).

Weekly/manual image scans now retain full reports and fail on HIGH/CRITICAL findings;
the application scans currently fail that gate honestly. Scheduling begins after
the workflow reaches the default branch. Fresh VPS builds may differ from local
image IDs: scan and review the actual built artifacts before public acceptance.

## Remaining owner-side checks and deployment sequence

From the reviewed checkout in an Ubuntu SSH session, run:

```bash
sudo bash scripts/host-audit.sh voice.sandeepwebsolutions.in
```

Substitute the confirmed hostname. Repeat during EduNexa peak use. Review CPU/load,
swap churn, Docker storage/inodes, existing ports and service health. Preflight
requires at least 1,200 MiB available memory, 6 GiB checkout space and 3 GiB Docker
storage space; these are minimum checks, not a 1-vCPU capacity guarantee. Do not
lower thresholds to force a pass. Preserve existing DNS, TLS and Nginx sites.

Follow [HOME_DEPLOYMENT.md](HOME_DEPLOYMENT.md) for exact SSH, checkout, prepare,
check, approved installation, Nginx preview/apply, login and backup commands.
Before public use: confirm DNS/SSL and Cloudflare Full (strict), verify certificate
renewal, establish scheduled encrypted off-VPS backups and a restore drill, compare
EduNexa health before/after, and explicitly accept or remediate remaining security
risks. Never replace encryption keys on an existing database. Keep calling disabled
and incoming calls deferred; provider/Cloud verification requires separate approval.
