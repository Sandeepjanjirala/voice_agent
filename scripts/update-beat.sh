#!/usr/bin/env bash
# Recreate ONLY the Celery Beat container with the approved Compose health-check.
#
# Intended for a VPS that already runs a verified deployment. It never builds an
# image, runs migrations, pulls images, touches volumes/databases or restarts
# web, worker, PostgreSQL or Redis. If anything fails after the checkout moves,
# the previous revision's Beat configuration is restored automatically.
#
# Download to a path OUTSIDE the checkout (it must stay clean), then run:
#   bash update-beat.sh --checkout /path/to/checkout --check   # verify only
#   bash update-beat.sh --checkout /path/to/checkout           # apply
APPROVED_REVISION=056b654ddc2d363706536a0f3486fefc040110b1
BRANCH=deployment/shared-vps-production
usage() { printf 'Usage: bash update-beat.sh [--checkout DIR] [--revision FULL_SHA] [--check]\n' >&2; exit 2; }
checkout="${VAANI_CHECKOUT:-}"
revision="$APPROVED_REVISION"
check_only=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --checkout) [[ $# -ge 2 ]] || usage; checkout="$2"; shift 2 ;;
        --revision) [[ $# -ge 2 ]] || usage; revision="$2"; shift 2 ;;
        --check) check_only=true; shift ;;
        *) usage ;;
    esac
done
if [[ -z "$checkout" ]]; then
    here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    if [[ -f "$here/../deploy/compose.shared.yaml" ]]; then checkout="$here/.."; else printf 'Pass --checkout DIR (the deployed checkout).\n' >&2; exit 2; fi
fi
checkout="$(cd -- "$checkout" && pwd -P)" || { printf 'Checkout directory not found.\n' >&2; exit 2; }
[[ -f "$checkout/scripts/lib/deployment.sh" ]] || { printf '%s is not a Vaani checkout.\n' "$checkout" >&2; exit 2; }
# shellcheck source=scripts/lib/deployment.sh
source "$checkout/scripts/lib/deployment.sh"

[[ "$revision" =~ ^[0-9a-f]{40}$ ]] || die "Revision must be a full 40-character commit SHA."
SERVICES=(web worker postgres redis)
MARKER="$STATE_DIR/pending-beat-update"
# Fields that identify a container's behaviour except its health-check: image,
# command, environment, mounts, limits and networking. Compared as a hash so
# secrets in the environment are never printed.
FINGERPRINT='{{.Image}}|{{json .Config.Image}}|{{json .Config.Cmd}}|{{json .Config.Entrypoint}}|{{json .Config.User}}|{{json .Mounts}}|{{json .HostConfig.Memory}}|{{json .HostConfig.NanoCpus}}|{{json .HostConfig.PidsLimit}}|{{json .HostConfig.RestartPolicy}}|{{json .HostConfig.NetworkMode}}'
HEALTH='{{json .Config.Healthcheck.Test}} interval={{.Config.Healthcheck.Interval}} timeout={{.Config.Healthcheck.Timeout}} retries={{.Config.Healthcheck.Retries}} start={{.Config.Healthcheck.StartPeriod}}'
EXPECTED_NEW='["CMD","python","manage.py","deploycheck","--check","beat"] interval=1m0s timeout=45s retries=3 start=1m30s'

inspect_field() { docker inspect --format "$2" "$1"; }
# Compose does not keep a stable order for environment entries, so sort them.
fingerprint() {
    { inspect_field "$1" "$FINGERPRINT"; inspect_field "$1" '{{range .Config.Env}}{{println .}}{{end}}' | sort; } | sha256sum | cut -d' ' -f1
}
beat_id() {
    local id
    id="$(container_id beat)"
    [[ -n "$id" && "$id" != *$'\n'* ]] || die "Expected exactly one Beat container for project $PROJECT."
    printf '%s\n' "$id"
}
schedule_fingerprint() {
    dc exec -T beat python -c 'import json,django,os;os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings");django.setup();from django.conf import settings as s;print(json.dumps(s.CELERY_BEAT_SCHEDULE,sort_keys=True,default=str))' | sha256sum | cut -d' ' -f1
}
service_snapshot() {
    local service id
    for service in "${SERVICES[@]}"; do
        id="$(container_id "$service")"
        [[ -n "$id" && "$id" != *$'\n'* ]] || die "Expected exactly one $service container."
        printf '%s %s %s\n' "$service" "$id" "$(inspect_field "$id" '{{.State.StartedAt}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}')"
    done
}
# Only the Beat service's probe interval/timeout may differ between the two
# revisions' rendered Compose configs; every other service must be identical.
compose_diff_is_beat_health_only() {
    local old_file="$STATE_DIR/compose.old.yaml" new_file="$STATE_DIR/compose.new.yaml" result=0
    git_repo show "$1:deploy/compose.shared.yaml" > "$old_file"
    git_repo show "$2:deploy/compose.shared.yaml" > "$new_file"
    python3 - "$old_file" "$new_file" "$PROJECT" "$ROOT/deploy" "$ENV_FILE" <<'PY' || result=1
import json, subprocess, sys
old, new, project, directory, env_file = sys.argv[1:]
def render(path):
    out = subprocess.run(
        ["docker", "compose", "--project-name", project, "--project-directory", directory,
         "--env-file", env_file, "-f", path, "config", "--format", "json"],
        check=True, capture_output=True, text=True).stdout
    return json.loads(out)
a, b = render(old), render(new)
for config in (a, b):
    config.pop("name", None)
beat_a = a["services"].pop("beat")
beat_b = b["services"].pop("beat")
assert a == b, "non-Beat configuration differs"
for config in (beat_a, beat_b):
    health = config.pop("healthcheck")
    config["_health_fixed"] = {k: health[k] for k in health if k not in ("interval", "timeout")}
assert beat_a == beat_b, "Beat differs beyond its probe interval/timeout"
PY
    rm -f -- "$old_file" "$new_file"
    return "$result"
}

recover() {
    local result=0
    set +e
    trap - ERR
    log "Restoring the previous Beat configuration at $old_revision."
    git_repo checkout --detach "$old_revision" || result=1
    APP_IMAGE="$old_image"
    APP_IMAGE_TAG="$old_tag"
    export APP_IMAGE APP_IMAGE_TAG
    dc up -d --no-deps --no-build --pull never --scale beat=1 --force-recreate beat || result=1
    local id
    id="$(container_id beat)"
    if [[ $result == 0 && -n "$id" && "$(fingerprint "$id")" == "$old_fingerprint" && "$(inspect_field "$id" '{{.State.Status}}')" == running ]]; then
        rm -f -- "$MARKER"
        log "Previous Beat configuration restored; the deployment state file was never changed."
    else
        log "AUTOMATIC RECOVERY INCOMPLETE. Marker kept at $MARKER; re-run this script to retry recovery, or run: bash scripts/rollback.sh --confirm-schema-compatible"
    fi
    return $result
}
applying=false
cleanup() {
    local result=$?
    trap - EXIT
    if [[ "$applying" == true && $result != 0 ]]; then recover || true; fi
    exit "$result"
}

load_runtime
lock_deployment
[[ ! -e "$STATE_DIR/pending-restore" ]] || die "Database replacement is incomplete; resolve it first."
[[ ! -e "$STATE_DIR/pending-update" && ! -e "$STATE_DIR/pending-deploy" ]] || die "An interrupted update/deploy needs recovery first."
[[ -f "$STATE_DIR/current" ]] || die "No successful deployment state; nothing to update."
old_image="$(state_field current 1)"
old_tag="$(state_field current 2)"
old_revision="$(state_field current 3)"
[[ "$old_revision" =~ ^[0-9a-f]{40}$ ]] || die "Deployment state has no valid revision."

if [[ -e "$MARKER" ]]; then
    # A previous run died between moving the checkout and recording success.
    marker_old="$(sed -n 1p "$MARKER")"
    [[ "$marker_old" == "$old_revision" ]] || die "Recovery marker does not match the deployment state; inspect manually."
    old_fingerprint="$(sed -n 3p "$MARKER")"
    log "Found an interrupted Beat update; restoring the recorded configuration."
    recover || die "Recovery incomplete; Beat configuration was not confirmed. See the message above."
    die "Previous Beat configuration restored. Re-run the update when ready."
fi

[[ -z "$(git_repo status --porcelain)" ]] || die "Checkout has local changes. Nothing was changed."
[[ "$(git_repo rev-parse HEAD)" == "$old_revision" ]] || die "Checkout differs from the deployed revision. Nothing was changed."
git_repo fetch --no-tags origin "$BRANCH"
tip="$(git_repo rev-parse --verify 'FETCH_HEAD^{commit}')"
git_repo cat-file -e "$revision^{commit}" || die "Approved revision $revision was not fetched."
git_repo merge-base --is-ancestor "$revision" "$tip" || die "Approved revision is not on origin/$BRANCH."
git_repo merge-base --is-ancestor "$old_revision" "$revision" || die "Approved revision is not a fast-forward from the deployed revision."
log "Approved revision: $revision (deployed: $old_revision)"

# The existing image must be the one every service already runs, and the new
# revision may differ only in files that cannot change what the image contains.
docker image inspect "$old_image:$old_tag" >/dev/null 2>&1 || die "Deployed image $old_image:$old_tag is not present locally; this script never builds or pulls."
image_id="$(docker image inspect --format '{{.Id}}' "$old_image:$old_tag")"
while IFS= read -r path; do
    case "$path" in
        deploy/compose.shared.yaml|scripts/*|tests/*|docs/*|README.md) ;;
        *) die "Revision changes '$path', which requires the full update.sh (image rebuild). Nothing was changed." ;;
    esac
done < <(git_repo diff --name-only "$old_revision" "$revision")

need python3
if [[ "$old_revision" != "$revision" ]]; then
    compose_diff_is_beat_health_only "$old_revision" "$revision" || die "Compose changes beyond the Beat probe timing; use the full update.sh. Nothing was changed."
fi
beat="$(beat_id)"
[[ "$(inspect_field "$beat" '{{.Image}}')" == "$image_id" ]] || die "Beat is not running the recorded image."
[[ "$(inspect_field "$beat" '{{.State.Status}}')" == running ]] || die "Beat is not running."
old_fingerprint="$(fingerprint "$beat")"
old_health="$(inspect_field "$beat" "$HEALTH")"
old_cpus="$(inspect_field "$beat" '{{.HostConfig.NanoCpus}}')"
old_memory="$(inspect_field "$beat" '{{.HostConfig.Memory}}')"
[[ "$old_cpus" == 150000000 && "$old_memory" == 201326592 ]] || die "Beat is not limited to 0.15 CPU / 192 MiB (cpus=$old_cpus memory=$old_memory). Nothing was changed."
snapshot_before="$(service_snapshot)"
for service in web worker postgres redis; do
    grep -q "^$service .* healthy$" <<< "$snapshot_before" || die "$service is not healthy; refusing to touch Beat."
done
schedule_before="$(schedule_fingerprint)"
log "Beat now: $old_health (cpus=$old_cpus memory=$old_memory)"

if [[ "$old_revision" == "$revision" ]]; then
    [[ "$old_health" == "$EXPECTED_NEW" ]] || die "Revision is recorded as deployed but Beat has the old health-check; run bash scripts/rollback.sh or update.sh --rebuild."
    log "Already running the approved revision and health-check. Nothing to do."
    exit 0
fi
if [[ "$check_only" == true ]]; then
    log "Verification passed. --check made no change."
    exit 0
fi

printf '%s\n%s\n%s\n' "$old_revision" "$revision" "$old_fingerprint" > "$MARKER"
applying=true
trap cleanup EXIT
git_repo checkout --detach "$revision"
APP_IMAGE="$old_image"
APP_IMAGE_TAG="$old_tag"
export APP_IMAGE APP_IMAGE_TAG
dc config --quiet
new_health_expected="$EXPECTED_NEW"
dc up -d --no-deps --no-build --pull never --scale beat=1 beat
beat="$(beat_id)"
deadline=$((SECONDS + 300))
until [[ "$(inspect_field "$beat" '{{.State.Health.Status}}')" == healthy ]]; do
    [[ "$(inspect_field "$beat" '{{.State.Status}}')" == running ]] || die "Beat stopped after the update."
    (( SECONDS < deadline )) || die "Beat did not become healthy within 300s."
    sleep 5
done
[[ "$(inspect_field "$beat" "$HEALTH")" == "$new_health_expected" ]] || die "Beat health-check is not the approved configuration."
[[ "$(inspect_field "$beat" '{{.HostConfig.NanoCpus}}')" == "$old_cpus" && "$(inspect_field "$beat" '{{.HostConfig.Memory}}')" == "$old_memory" ]] || die "Beat resource limits changed."
[[ "$(fingerprint "$beat")" == "$old_fingerprint" ]] || die "Beat image, command, environment, mounts or limits changed."
[[ "$(schedule_fingerprint)" == "$schedule_before" ]] || die "Beat schedules changed."
dc exec -T beat python manage.py deploycheck --check beat
[[ "$(service_snapshot)" == "$snapshot_before" ]] || die "Another service changed during the update."
bash "$ROOT/scripts/healthcheck.sh" --public-if-configured
record_current "$revision"
applying=false
rm -f -- "$MARKER"
log "Beat updated at $revision. Image, database, volumes and other services were not touched."
