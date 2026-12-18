"""Summarize complete Trivy JSON reports; fail on HIGH/CRITICAL without exclusions."""

import collections
import json
import sys
from pathlib import Path


def summarize(report):
    if report.get("SchemaVersion") != 2 or not report.get("Metadata", {}).get("OS"):
        raise ValueError("Expected a completed Trivy image report with OS metadata")
    findings = [
        v for r in report.get("Results", []) for v in r.get("Vulnerabilities", [])
    ]
    counts = collections.Counter(v["Severity"] for v in findings)
    return {
        "image": report["ArtifactName"],
        "image_id": report["Metadata"].get("ImageID"),
        "os": report["Metadata"]["OS"],
        "package_matches": dict(counts),
        "distinct_ids": len({v["VulnerabilityID"] for v in findings}),
        "high_or_critical": sum(counts[s] for s in ("HIGH", "CRITICAL")),
    }


def main(paths):
    if not paths:
        print(
            "Usage: python3 scripts/security_report.py REPORT.json [...]",
            file=sys.stderr,
        )
        return 2
    try:
        reports = [
            summarize(json.loads(Path(p).read_text(encoding="utf-8"))) for p in paths
        ]
    except (OSError, ValueError, KeyError, TypeError):
        print(
            "Missing or invalid scan report; security check did not pass.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(reports, indent=2))
    return int(any(r["high_or_critical"] for r in reports))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
