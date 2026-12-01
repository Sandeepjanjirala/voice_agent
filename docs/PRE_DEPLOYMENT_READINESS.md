# Vaani predeployment readiness assessment

**Current: 1 December 2026.** See [final local verification](READINESS_2026-12-01.md) and [complete findings](READINESS_SECURITY_FINDINGS_2026-11-30.json). The following November 28 assessment is historical. Its datastore blockers, test totals and uncommitted-UI statements are superseded by the current report.

---

Reviewed on **28 November 2026** for
[PR 4](https://github.com/Sandeepjanjirala/voice_agent/pull/4), head
`7bcd669103dc58a5360ccbc4007853f477fa0856`. Runtime source is `67552f18393a`;
the later commit contains reports. The PR remains open, draft and unmerged.

## Decision

| Target | Recommendation | Meaning |
| --- | --- | --- |
| Isolated staging with synthetic data and no public/provider access | **GO for controlled testing** | Application/container compatibility evidence supports continued testing. Keep vulnerable datastore images isolated while replacing and retesting them. This is not approval to deploy on the owner's VPS. |
| Staging on the existing shared VPS | **NO-GO pending host evidence and approval** | Actual available CPU/RAM/disk, service ports, Docker/Nginx versions and EduNexa baseline have not been supplied. The owner elected to run the read-only checks. |
| Public production | **NO-GO** | Refresh/test the stale PostgreSQL and Redis images; establish repeatable security releases; verify shared-host capacity, DNS/TLS, off-server recovery and monitoring. Complete separately approved Cloud/provider validation before enabling calls. |

Retain Debian Trixie and all existing application hardening. No reviewed Trixie
HIGH finding has a demonstrated attacker-controlled route through the current
public Django endpoints. That does not clear native transitive dependencies or
the additional datastore findings. The release blockers below are concrete
maintenance/verification gaps, not a claim that every scanner HIGH is exploitable.

Start with [the read-only checks and exact deployment commands](DEPLOYMENT_QUICKSTART.md).
No merge, deployment, host change, DNS change, or real call was performed by this
assessment. These report changes are local; they do not change PR 4's assessed head.

## What is verified

The exact PR head still has **all five CI jobs passing** in
[run 46000467901](https://github.com/Sandeepjanjirala/voice_agent/actions/runs/46000467901).
The retained 27 November checks include:

- Full Linux suite: **1,127 passed on SQLite and 1,127 on PostgreSQL**, zero skips.
- Both immutable application images: backend 6/6 and voice 5/5 offline probe
  categories; all 39 backend and 152 voice native objects resolve dependencies.
- Synthetic Compose startup: all five services healthy, zero restarts; migrations,
  static files, worker/Beat, database/cache and private storage checks passed.
- Actual PostgreSQL dump/restore, encrypted recording archive/recovery and
  interrupted-restore recovery passed within the documented test boundaries.
- Ruff, Bash/ShellCheck, 11 Nginx regression cases and the earlier actual isolated
  Nginx routing checks passed. The latter did not use the VPS's installed Nginx.
- Confidential-source review found no configured secrets in the candidate.

Details and test limitations are in [PR_REVIEW.md](PR_REVIEW.md). This continuation
reviewed the evidence and GitHub status; it did not rerun all suites or rebuild
images. Docker's local engine was unavailable for the attempted fresh probe.

All 31 protected file fingerprints still match: 29 existing local UI/workspace
changes plus `.env.local` and the local database. Those UI/workspace changes are
**not included in the assessed PR commit** and will not appear in a deployment
of that commit. They remain intact for a separately reviewed release; nothing
has been reset, staged, merged or silently discarded.

## Application vulnerability assessment

The retained Trivy scan of each final Trixie application image has **99 distinct
vulnerability identifiers: 88 CVE IDs and 11 Debian TEMP IDs**. The earlier reports
called all 99 CVEs; this is a counting-label correction, not removal of findings.
Severity totals remain **0 CRITICAL, 13 HIGH, 36 MEDIUM, 39 LOW, 11 UNKNOWN**, with
213 binary-package matches. Python-package metadata findings are zero. Scout's
smaller result omits known findings and cannot be used to declare the images clean.

| Finding family | Production reachability and remaining action |
| --- | --- |
| util-linux/libmount and ACL | The mount CLI was removed; vulnerable libraries and `nsenter` remain. Exploits require privileged filesystem/cgroup workflows that the application does not expose. Backend non-root, dropped capabilities and no-new-privileges reduce risk. Do not introduce privileged mounts/host devices or operator `nsenter --join-cgroup` use. Cloud containment requires its own verification. |
| SQLite | PostgreSQL is the production datastore; no arbitrary SQLite file, FTS5 SQL or changeset import route was found. SQLite remains installed and vulnerable. Track supported stable fixes rather than claiming PostgreSQL selection patches it. |
| OpenSSL | Reviewed CMS, DANE, non-NULL PEM stack and QUIC triggers are not configured by application code. Native callers are not exhaustively cleared. System OpenSSL and copies bundled in psycopg/cryptography require separate updates. Upstream's Low ratings do not erase the scanners' HIGH records. |
| glibc locale handling | The reviewed trigger requires attacker-controlled locale environment/catalogs. Speech language is application data; no request-to-process-locale path was found. Keep environment and catalogs operator-controlled/read-only. |
| ncurses | The affected `infocmp` tool remains, but no request/call route executes it with terminal definitions. Track the fix; presence alone is not a remote dashboard exploit. |
| systemd-homed and Perl Archive::Tar | The specific affected components were absent in the application images; broad source-package matches remain recorded. |
| Bundled media/native libraries | Decoding compressed provider audio and RTC media is real input processing. No confirmed vulnerable codec path was established, but OS/Python metadata scans do not provide complete native coverage. Maintain explicit library inventory and vendor advisory review. |

Every original HIGH and the additional Trixie HIGH records are linked to official
Debian records in [OS_SECURITY_REVIEW.md](OS_SECURITY_REVIEW.md). No ignore file,
VEX exclusion, severity override or `ignore-unfixed` filtering was introduced.
See [SECURITY_UPDATE_POLICY.md](SECURITY_UPDATE_POLICY.md) for owners, cadence,
the 1 December OpenSSL review, bundled-wheel updates, uncached builds and tests.

## Additional database and cache findings

Application-image scans did not cover the complete Compose stack. The exact
datastore images used in the final local smoke test were scanned independently:

| Image and recorded identity | Findings | Decision |
| --- | --- | --- |
| PostgreSQL 17.11, Alpine 3.24.3; image ID begins `266d3c257594` | 44 distinct OS findings, including 26 HIGH; 62 Go-library findings in `usr/local/bin/gosu`, including 1 CRITICAL and 25 HIGH. Source-built PostgreSQL itself is an additional coverage gap. | Replace with a reviewed, supported PostgreSQL 17 security image and rerun DB/restore tests before public acceptance. |
| Redis 7.4.11, Alpine 3.21.8; image ID begins `858f009f9709` | 13 distinct OS findings, including 3 HIGH. Its Alpine branch reached end of support on 1 November 2026. | Use a supported base and compatible Redis 7 release; verify OS fixes and queue/cache recovery before public acceptance. |

These counts use distinct IDs within each scan class. Do not add them to the
application counts as if they represented unique exploitable application bugs.
The raw scans are retained without suppression; their identities, hashes and
findings are summarized in [DATASTORE_SECURITY_FINDINGS.json](DATASTORE_SECURITY_FINDINGS.json).

**A concrete vulnerable operational path exists in PostgreSQL 17.11's restore
tooling.** [CVE-2026-116314](https://www.postgresql.org/support/security/CVE-2026-116314/)
allows a malicious custom archive to execute code in `pg_restore`; the scripts
actually invoke that program. Routine backups generated by the trusted local
database do not establish attacker control of the archive, and no dashboard
archive-upload route was found. Until patched, accept only authenticated,
trusted-origin backups; a checksum stored beside an untrusted archive is not
authentication. Use the isolated restore drill and preserve its network boundary.
This supported-fix gap is a production release blocker, not proof of an Internet
exploit against the current dashboard.

PostgreSQL also confirms SQL-user vulnerabilities such as
[CVE-2026-116317](https://www.postgresql.org/support/security/CVE-2026-116317/).
No public arbitrary-SQL route was found and port 5432 is not published, but
internal reachability does not justify shipping an outdated server. Official
[17.12 release notes](https://www.postgresql.org/docs/release/17.12/) state that
17.x normally needs no dump/restore for the minor upgrade, while calling out
extension and index considerations. Review those against the real database;
do not assume every minor replacement needs no additional work.

The gosu CRITICAL match is [CVE-2025-68121](https://pkg.go.dev/vuln/GO-2026-4337),
which requires Go TLS session resumption with changed certificate pools. gosu
switches user and executes another program; its
[reviewed entrypoint](https://github.com/tianon/gosu/blob/1.19/main.go) does not
operate a TLS service. No reachable TLS exploit was established. This is a
version-level scanner match, not demonstrated PostgreSQL TLS exposure; no binary
call-graph proof or blanket waiver is claimed. Refresh the helper with the image.

Redis's three HIGH records are OpenSSL DTLS (`CVE-2026-84782`), musl regex
(`CVE-2026-107891`) and zlib failed-write/retry (`CVE-2026-85091`). The current
password-protected TCP broker is not a DTLS endpoint. No arbitrary POSIX-regex or
gz-write route was established. The scanner records fixes `3.3.7-r2`,
`1.2.5-r12` and `1.3.2-r1`; Alpine independently confirms the
[musl](https://security.alpinelinux.org/vuln/CVE-2026-107891) and
[zlib](https://security.alpinelinux.org/vuln/CVE-2026-85091) fixes and the
[branch support end](https://alpinelinux.org/releases/). The DTLS package fix still
needs an individual official-record check when selecting the replacement image.
Neither all 26 PostgreSQL OS HIGH paths nor every gosu match has been individually
cleared; they remain open for replacement-image review. No unverified result is
labelled fixed or harmless.

## Shared Ubuntu VPS compatibility and capacity

The architecture is compatible in principle: Debian userspace containers run
under the host Linux kernel, host Nginx retains 80/443, and only the backend stack
runs here. Confirm the actual supported Ubuntu release, kernel, architecture,
Docker/Compose versions and cgroup enforcement. The tested images are Linux
amd64; another architecture needs its own build/native tests.
[Docker lists supported Ubuntu releases](https://docs.docker.com/engine/install/ubuntu/).

| Resource | Verified configuration or local evidence | Host acceptance requirement |
| --- | --- | --- |
| CPU | One Gunicorn worker/two threads; Celery concurrency one; one Beat. Five steady service caps total **2.05 CPUs**, not a shared one-core reservation. Earlier local load peaked at **130.82% of one core**. | Measure EduNexa peak load and combined staging load. A one-core host cannot reproduce that peak without queuing. Builds have no aggregate CPU cap. Do not claim capacity from CPU count alone. |
| RAM | Caps: web 512, worker 512, Beat 192, PostgreSQL 384, Redis 160 MiB; **1,760 MiB total**. Final synthetic idle snapshot totals **484.89 MiB**. | Preflight's 1,200 MiB available minimum is only a floor. Budget EduNexa/OS plus Vaani peaks, 384 MiB extra for an online restore drill, and build overhead. A conservative Vaani caps-plus-reserve allowance is 2,272 MiB (1,760 + 512), not a measured requirement. |
| Migrations | Temporary 512 MiB/0.75 CPU container; update stops app services before migration. | Include PostgreSQL/Redis plus EduNexa and host use; do not add every cap as if all phases ran simultaneously. |
| Disk | Backend image 490.21 MiB; separate voice image 978.75 MiB is not required on the VPS. Web/worker/Beat share image layers. Preflight floors: 6 GiB checkout filesystem and 3 GiB Docker filesystem. | Check actual Docker filesystem, inodes, data/audio growth, retained backups, previous app image and build cache. Same filesystem means these floors are not an additive 9 GiB reservation. |
| Restore space | A full temporary database copy is created for the drill, on disk rather than RAM. | Reserve its expanded size plus new dump/archive, existing data/audio and retained backups. Six free GiB may be inadequate for a grown database. |
| Logs | Container JSON logs rotate at 10 MiB x 3 per service. | Also inspect host Nginx/journal/Certbot rotation; application limits do not bound host logs. |

For staging on this VPS, establish an EduNexa baseline first and run representative
dashboard/job traffic with synthetic data. Observe at least a short load test and
an extended soak, including scheduled jobs. Stop acceptance on OOM/restarts,
sustained swap churn, growing queues, exhausted disk/inodes or unacceptable
EduNexa latency. Lower traffic expectations, tune after measurement, or increase
capacity if the shared one-core budget is insufficient. No concurrency/call
capacity guarantee is inferred from these local checks.

## Ports and data isolation

Only `127.0.0.1:8003 -> web:8000` is published. PostgreSQL and Redis have no host
ports. The `voice-agent` Compose project owns separate network, `pgdata` and
`private_recordings` volumes; credentials and keys are separate from EduNexa.
Do not attach Vaani to EduNexa's network or reuse its database/environment file.
Project labels and ownership checks prevent accidental adoption of other resources.
This is operational isolation, not protection from a compromised Docker/root host.

Confirm that 8003 is actually free and EduNexa's actual port matches expectations;
8002 in older documentation is not current host evidence. Require a supported,
patched Docker Engine. Versions before 28.0.0 had a documented same-L2 exception
to loopback-published-port isolation; do not rely solely on UFW for Docker ports.
See [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/).
The actual firewall/routing configuration and external reachability still need
verification.

## DNS and TLS

Confirm `voice.sandeepwebsolutions.in` and its intended IP before DNS edits.
Check A and AAAA independently. The existing preflight only proves DNS resolves,
not that it points at the right VPS. Preserve all EduNexa/apex records and sites.

Use host Nginx, a valid origin certificate, and Cloudflare **Full (strict)**.
The origin certificate must cover the hostname and remain valid; DNS proxying
does not repair an invalid origin certificate.
[Cloudflare requirements](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/).
Verify origin HTTPS before proxying, then public HTTPS and renewal scheduling.
Do not change an entire zone's SSL policy without checking effects on EduNexa;
use an appropriately scoped configuration if the existing zone differs.

Keep authenticated pages and private recordings out of CDN cache rules. Machine
callbacks must not receive browser challenges. Nginx overwrites forwarding headers
and blocks detailed readiness; no private-recording media alias exists. Client-IP
restoration from Cloudflare is not configured automatically, so assess shared-IP
rate limiting before wider use rather than trusting arbitrary forwarded headers.

The Nginx helper writes only its owned site/hook, but its graceful reload is global.
Freeze other pending Nginx edits during application, validate configuration, and
compare EduNexa HTTP/HTTPS before and after. Existing server blocks, certificates,
firewall rules and renewal timers have not yet been inspected on the VPS.

## Backup and rollback gates

Database and encrypted recording archives must be paired with their original
encryption/lookup keys, application revision and migration state. Database dumps
contain unencrypted metadata/transcripts as well as encrypted fields; protect the
whole backup with encrypted off-server storage and transport, separate from keys.
Local backups alone do not survive VPS loss.

Before public acceptance, choose an off-server destination, schedule, monitoring
owner and acceptable recovery point/time. Restore a recent backup into an isolated
environment, verify contact decryption and authorized recording playback, and
measure recovery time. No backup destination/schedule or production recovery-time
objective is currently verified. The retention script is not a backup scheduler.

Code rollback preserves the present database and audio and requires compatible
migrations. It does not undo data writes or database-image changes. A failed
migration or pending recovery marker requires an explicit recovery decision.
The update flow is not zero downtime; long backend outages can lose callbacks
or uploaded audio after finite worker retries. Use quiet maintenance windows;
backend updates do not drain the separate Cloud worker automatically.

## Conditions for changing the recommendation

1. Receive the owner's read-only VPS inventory and confirm hostname/port/site
   baseline. Complete representative shared-host capacity testing after staging
   approval; preserve EduNexa's service levels.
2. Select supported PostgreSQL/Redis images, assess their exact digests and source
   server versions, and rerun stack/database/recovery compatibility checks. Keep
   Trixie application runtimes and documented residual-risk controls.
3. Implement the reviewed security-release process, including cache invalidation
   and artifact identity checks. A same-revision `update.sh` run cannot patch OS
   packages; mutable-image builds cannot inherit an old image's scan clearance.
4. Verify host security/ports, DNS/origin/public TLS, renewal, monitoring and an
   encrypted off-server restore. Resolve application/UI release scope explicitly.
5. Obtain owner approval for the reviewed merge and deployment. Verify the
   independently deployed LiveKit worker and, only after separate permission,
   an end-to-end outbound call. Incoming calls remain deferred.

Until these gates are closed, the public recommendation stays **NO-GO**. The
controlled isolated-staging recommendation allows further validation; it does not
waive the owner's approval boundary or certify the existing VPS.
