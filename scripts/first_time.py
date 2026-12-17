"""Guided Ubuntu backend setup; never connects to a VPS or deploys the voice worker."""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import configure

ROOT = Path(__file__).resolve().parents[1]


def run(*arguments, capture=False):
    return subprocess.run(
        list(arguments), cwd=ROOT, check=True, text=True, capture_output=capture
    )


def environment_path():
    # Match the shell scripts, but refuse alternate env paths for this simple flow.
    if os.environ.get("VAANI_ENV_FILE"):
        raise configure.ConfigError(
            "Unset VAANI_ENV_FILE for this first-time workflow. "
            "Custom installations should use the individual deployment scripts."
        )
    folder = ROOT / "deploy"
    if folder.is_symlink():
        raise configure.ConfigError("The deployment directory cannot be a symlink.")
    return folder / ".env.production"


def verify_release(release):
    if not re.fullmatch(r"[0-9a-f]{40}", release or ""):
        raise configure.ConfigError(
            "Supply the approved full 40-character commit with --release."
        )
    head = run("git", "rev-parse", "HEAD", capture=True).stdout.strip()
    if head != release:
        raise configure.ConfigError(
            "HEAD differs from the approved release. Stop and review the checkout."
        )
    if run("git", "status", "--porcelain", capture=True).stdout.strip():
        raise configure.ConfigError(
            "Checkout has uncommitted files. Publish a reviewed release first."
        )


def prerequisites():
    commands = (
        "bash",
        "git",
        "docker",
        "nginx",
        "certbot",
        "curl",
        "ss",
        "free",
        "df",
        "awk",
        "stat",
        "getent",
        "flock",
        "openssl",
        "systemctl",
    )
    missing = [name for name in commands if not shutil.which(name)]
    if missing:
        raise configure.ConfigError(
            "Missing prerequisites: "
            + ", ".join(missing)
            + ". Install them separately after reviewing the existing VPS; nothing was installed."
            " On AWS EC2 see docs/AWS_EC2_DEPLOYMENT.md."
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "check", "install"))
    parser.add_argument(
        "--domain", help="Your confirmed public hostname (prepare only)"
    )
    parser.add_argument("--port", type=int, default=8003)
    parser.add_argument("--project", default="voice-agent")
    parser.add_argument(
        "--release", help="Approved full commit SHA (required for install)"
    )
    parser.add_argument(
        "--approved",
        action="store_true",
        help="Owner approved this backend installation",
    )
    args = parser.parse_args(argv)
    try:
        if sys.platform != "linux":
            raise configure.ConfigError(
                "Run this on the Ubuntu VPS through SSH, not on the Windows laptop."
            )
        path = environment_path()
        if args.step == "prepare":
            if not args.domain:
                raise configure.ConfigError(
                    "prepare requires --domain with your confirmed hostname."
                )
            if path.exists():
                existing = configure.read_env(path)
                if any(
                    existing.get(key) != value
                    for key, value in (
                        ("SITE_DOMAIN", args.domain),
                        ("APP_PORT", str(args.port)),
                        ("COMPOSE_PROJECT_NAME", args.project),
                    )
                ):
                    raise configure.ConfigError(
                        "Existing configuration differs; preserved unchanged. Review it privately."
                    )
            configure.initialise(path, args.domain, args.port, args.project)
            print(
                "Next: sudo nano deploy/.env.production and set ACME_EMAIL. Keep calling disabled."
            )
            print("Then: sudo python3 scripts/first_time.py check")
            print("No services started, packages installed, or existing data imported.")
            return 0

        values = configure.read_env(path)
        configure.secure_file(path)
        configure.validate(values)
        if args.step == "install":
            if not args.approved:
                raise configure.ConfigError(
                    "Installation requires owner approval and --approved. Read docs/HOME_DEPLOYMENT.md first."
                )
            verify_release(args.release)
            if (ROOT / "deploy/.state/current").exists():
                raise configure.ConfigError(
                    "Already installed. Use scripts/update.sh; this command is first-time only."
                )
        prerequisites()
        if args.step == "check":
            print(
                "Checking this host. Preflight can pull/start a temporary configuration container; it does not deploy services.",
                flush=True,
            )
            run("bash", "scripts/preflight.sh")
            print(
                "Host preflight passed. This does not clear image security, backup, or production approval gates."
            )
        else:
            print(
                "Installing the approved backend. Nginx/SSL publication and the voice worker remain separate.",
                flush=True,
            )
            run("bash", "scripts/deploy.sh")
            run("bash", "scripts/healthcheck.sh", "--local-only")
            print(
                "Backend installed on loopback. Next: review/apply Nginx and SSL using docs/HOME_DEPLOYMENT.md."
            )
        return 0
    except configure.ConfigError as error:
        print(f"Stopped: {error}", file=sys.stderr)
    except subprocess.CalledProcessError:
        print(
            "Stopped: a check or deployment command failed. Do not continue to the next step. "
            "Existing data is not cleaned up; follow docs/VPS_DEPLOYMENT.md recovery instructions.",
            file=sys.stderr,
        )
    except OSError:
        print(
            "Stopped: cannot access the required file or command. Check prerequisites and permissions. No cleanup performed.",
            file=sys.stderr,
        )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
