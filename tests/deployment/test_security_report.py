import importlib.util
import json
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "security_report",
    Path(__file__).resolve().parents[2] / "scripts/security_report.py",
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_complete_report_keeps_unfixed_findings_and_counts_matches(tmp_path):
    finding = {"VulnerabilityID": "CVE-example", "Severity": "HIGH", "FixedVersion": ""}
    report = {
        "SchemaVersion": 2,
        "ArtifactName": "synthetic",
        "Metadata": {"OS": {"Family": "debian", "Name": "13"}},
        "Results": [{"Vulnerabilities": [finding, finding]}],
    }
    path = tmp_path / "scan.json"
    path.write_text(json.dumps(report))
    summary = module.summarize(report)
    assert summary["distinct_ids"] == 1
    assert summary["high_or_critical"] == 2
    assert module.main([str(path)]) == 1


def test_missing_or_incomplete_reports_fail(tmp_path):
    path = tmp_path / "scan.json"
    assert module.main([]) == 2
    assert module.main([str(path)]) == 2
    path.write_text("{}")
    assert module.main([str(path)]) == 2


def test_zero_findings_in_completed_image_scan_pass(tmp_path):
    path = tmp_path / "scan.json"
    path.write_text(
        json.dumps(
            {
                "SchemaVersion": 2,
                "ArtifactName": "synthetic",
                "Metadata": {"OS": {"Family": "alpine", "Name": "3.24"}},
                "Results": [],
            }
        )
    )
    assert module.main([str(path)]) == 0
