"""Generate reports/TEST_RESULTS.md from JUnit XML and Cobertura coverage XML."""

from __future__ import annotations

import datetime as dt
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = ROOT / "reports"
BACKEND_JUNIT = REPORTS_DIR / "junit-backend.xml"
FRONTEND_JUNIT = REPORTS_DIR / "junit-frontend.xml"
BACKEND_COV = REPORTS_DIR / "coverage-backend.xml"
OUT_MD = REPORTS_DIR / "TEST_RESULTS.md"


def _run_version(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, cwd=ROOT)
        return out.strip().splitlines()[0] if out.strip() else "unknown"
    except Exception:
        return "unknown"


def _parse_junit(path: Path) -> dict[str, object]:
    if not path.exists():
        return {
            "exists": False,
            "total": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
            "duration": 0.0,
            "issues": [],
        }

    tree = ET.parse(path)
    root = tree.getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall(".//testsuite"))

    total = 0
    failures = 0
    errors = 0
    skipped = 0
    duration = 0.0
    issues: list[tuple[str, str, str]] = []

    for suite in suites:
        total += int(suite.attrib.get("tests", 0))
        failures += int(suite.attrib.get("failures", 0))
        errors += int(suite.attrib.get("errors", 0))
        skipped += int(suite.attrib.get("skipped", 0))
        duration += float(suite.attrib.get("time", 0.0))

        for case in suite.findall("testcase"):
            classname = case.attrib.get("classname", "")
            name = case.attrib.get("name", "")
            full_name = f"{classname}::{name}" if classname else name

            for tag in ("failure", "error"):
                elem = case.find(tag)
                if elem is not None:
                    msg = elem.attrib.get("message", "") or (elem.text or "").strip()
                    issues.append((full_name, tag.upper(), msg.splitlines()[0] if msg else ""))
            skip_elem = case.find("skipped")
            if skip_elem is not None:
                msg = skip_elem.attrib.get("message", "") or (skip_elem.text or "").strip()
                issues.append((full_name, "SKIPPED", msg or "no reason provided"))

    failed = failures + errors
    passed = max(0, total - failed - skipped)
    return {
        "exists": True,
        "total": total,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "duration": duration,
        "issues": issues,
    }


def _parse_coverage(path: Path) -> tuple[float, list[tuple[str, float, int, int]]]:
    if not path.exists():
        return 0.0, []
    tree = ET.parse(path)
    root = tree.getroot()
    line_rate = float(root.attrib.get("line-rate", 0.0)) * 100.0

    modules: list[tuple[str, float, int, int]] = []
    for cls in root.findall(".//class"):
        filename = cls.attrib.get("filename", "unknown")
        lines = cls.findall("./lines/line")
        total_lines = len(lines)
        covered_lines = sum(1 for ln in lines if int(ln.attrib.get("hits", 0)) > 0)
        pct = (covered_lines / total_lines * 100.0) if total_lines else 100.0
        modules.append((filename, pct, covered_lines, total_lines))

    modules.sort(key=lambda item: (item[1], -item[3]))
    return line_rate, modules[:5]


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    git_hash = _run_version(["git", "rev-parse", "--short", "HEAD"])
    python_ver = platform.python_version()
    node_ver = _run_version(["node", "--version"])

    be = _parse_junit(BACKEND_JUNIT)
    fe = _parse_junit(FRONTEND_JUNIT)
    cov_pct, least_cov = _parse_coverage(BACKEND_COV)

    lines = [
        "# Test Results",
        "",
        f"- **Generated at:** {now}",
        f"- **Git commit:** `{git_hash}`",
        f"- **Python:** `{python_ver}`",
        f"- **Node.js:** `{node_ver}`",
        "",
        "## Summary by Layer",
        "",
        "| Layer | Passed | Failed | Skipped | Total | Duration (s) |",
        "|---|---:|---:|---:|---:|---:|",
        f"| Backend (pytest) | {be['passed']} | {be['failed']} | {be['skipped']} | {be['total']} | {be['duration']:.2f} |",
        f"| Frontend (Vitest) | {fe['passed']} | {fe['failed']} | {fe['skipped']} | {fe['total']} | {fe['duration']:.2f} |",
        "",
        "## Backend Coverage",
        "",
        f"- **Overall line coverage:** `{cov_pct:.2f}%`",
        "",
        "### 5 Least-Covered Modules",
        "",
        "| Module | Coverage | Covered / Total Lines |",
        "|---|---:|---:|",
    ]
    if least_cov:
        for mod, pct, cov, tot in least_cov:
            lines.append(f"| `{mod}` | {pct:.2f}% | {cov} / {tot} |")
    else:
        lines.append("| *(no coverage data)* | 0.00% | 0 / 0 |")

    all_issues = [("backend", *i) for i in be["issues"]] + [("frontend", *i) for i in fe["issues"]]  # type: ignore[misc]
    lines.extend(["", "## Failing or Skipped Tests", ""])
    if all_issues:
        lines.append("| Layer | Test | Status | Reason |")
        lines.append("|---|---|---|---|")
        for layer, test_name, status, reason in all_issues:
            safe_reason = reason.replace("|", "\\|")
            lines.append(f"| {layer} | `{test_name}` | {status} | {safe_reason} |")
    else:
        lines.append("None — all executed tests passed with 0 skipped tests.")

    lines.append("")
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT_MD}")


if __name__ == "__main__":
    main()
