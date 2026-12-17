#!/usr/bin/env bash
# Read-only inventory: no image pulls, containers, installs or service changes.
set -uo pipefail
domain="${1:-voice.sandeepwebsolutions.in}"
[[ $# -le 1 && "$domain" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]+$ ]] || { printf 'Usage: bash scripts/host-audit.sh [hostname]\n' >&2; exit 2; }
failed=0
check() {
    printf '\n>>> %s\n' "$*"
    if ! "$@"; then
        printf 'CHECK FAILED: inspect this result before deployment.\n' >&2
        failed=1
    fi
}
check date -u
check cat /etc/os-release
check uname -rm
check nproc
check uptime
check free -m
check swapon --show
check vmstat 1 11
check df -hT
check df -ih
check docker version --format 'client={{.Client.Version}} server={{.Server.Version}} arch={{.Server.Arch}}'
check docker compose version
check docker info --format 'root={{.DockerRootDir}} driver={{.Driver}} cpus={{.NCPU}} memory={{.MemTotal}} cgroup={{.CgroupVersion}}'
check docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Status}}'
check docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}'
check docker system df
check ss -lntp
check nginx -t
check systemctl is-active nginx docker
check timedatectl show -p NTPSynchronized
check systemctl list-timers --all --no-pager
check getent ahosts "$domain"
printf '\nRepeat during EduNexa peak use. A snapshot does not certify capacity.\n'
printf 'Port 8002 belongs to EduNexa and must stay untouched. Review port 8003, Docker filesystem/inodes, swap churn, DNS and existing service load.\n'
printf 'Do not share env files, private keys, docker inspect or nginx -T output.\n'
exit "$failed"
