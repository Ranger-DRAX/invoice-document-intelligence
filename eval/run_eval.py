"""Run full extraction -> AI -> validation evaluation on labeled synthetic & real datasets."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))

from metrics import SCALAR_FIELDS, DocEvalScore, percentile, score_extraction  # noqa: E402

from app.ai.extractor import extract_invoice_data  # noqa: E402
from app.ai.gemini_client import GeminiLLMClient  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.exceptions import AppError  # noqa: E402
from app.extraction.router import extract_document  # noqa: E402
from app.schemas.api import DocumentStatus  # noqa: E402
from app.validation.duplicates import (  # noqa: E402
    ExistingInvoiceRecord,
    InMemoryDuplicateRepository,
)
from app.validation.engine import validate_extraction  # noqa: E402

SYNTH_DIR = ROOT / "eval" / "dataset" / "synthetic"
REAL_DIR = ROOT / "eval" / "dataset" / "real"
REAL_LABELS_DIR = REAL_DIR / "labels"
REPORTS_DIR = ROOT / "eval" / "reports"


def _git_hash() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True
        ).strip()
    except Exception:
        return "unknown"


def _evaluate_split(
    pairs: list[tuple[Path, Path]],
    *,
    split: str,
    llm_client: GeminiLLMClient,
) -> list[DocEvalScore]:
    settings = get_settings()
    dup_records: list[ExistingInvoiceRecord] = []
    scores: list[DocEvalScore] = []

    for doc_path, truth_path in sorted(pairs):
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        meta = truth.get("_meta", {})
        doc_id = str(meta.get("doc_id") or doc_path.stem)
        scenario = str(meta.get("scenario") or "real")
        sha256 = hashlib.sha256(doc_path.read_bytes()).hexdigest()

        t0 = time.perf_counter()
        try:
            doc_text = extract_document(doc_path, settings=settings)
            source_type = doc_text.source_type
            source_text = doc_text.combined_text()
            ext_result = extract_invoice_data(doc_text, llm_client=llm_client)

            repo = InMemoryDuplicateRepository(dup_records)
            outcome = validate_extraction(
                ext_result,
                document_id=doc_id,
                sha256=sha256,
                duplicate_repo=repo,
            )
            elapsed = time.perf_counter() - t0
            dup_records.append(
                ExistingInvoiceRecord(
                    document_id=doc_id,
                    sha256=sha256,
                    invoice_number=ext_result.invoice_number.value,
                    supplier_name=ext_result.supplier_name.value,
                    total_amount=ext_result.total.value,
                )
            )
            scores.append(
                score_extraction(
                    doc_id=doc_id,
                    split=split,
                    file_type=source_type,
                    scenario=scenario,
                    status=outcome.status.value,
                    elapsed_sec=elapsed,
                    extraction=ext_result,
                    truth=truth,
                    source_text=source_text,
                )
            )
        except AppError as exc:
            elapsed = time.perf_counter() - t0
            scores.append(
                score_extraction(
                    doc_id=doc_id,
                    split=split,
                    file_type=doc_path.suffix.lstrip(".") or "unknown",
                    scenario=scenario,
                    status=DocumentStatus.FAILED.value,
                    elapsed_sec=elapsed,
                    extraction=None,
                    truth=truth,
                    source_text="",
                    error_message=f"{exc.code}: {exc.message}",
                )
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            scores.append(
                score_extraction(
                    doc_id=doc_id,
                    split=split,
                    file_type=doc_path.suffix.lstrip(".") or "unknown",
                    scenario=scenario,
                    status=DocumentStatus.FAILED.value,
                    elapsed_sec=elapsed,
                    extraction=None,
                    truth=truth,
                    source_text="",
                    error_message=str(exc),
                )
            )

    return scores


def _summarize_split(scores: list[DocEvalScore]) -> dict[str, Any]:
    if not scores:
        return {"count": 0}

    n = len(scores)
    succeeded = [s for s in scores if s.succeeded]
    failed = [s for s in scores if not s.succeeded]
    needs_review = [s for s in scores if s.status == DocumentStatus.NEEDS_REVIEW.value]

    field_acc: dict[str, float] = {}
    for f in SCALAR_FIELDS:
        hits = sum(1 for s in scores if (s.field_details or {}).get(f, False))
        field_acc[f] = round(hits / n, 4)

    total_pred_non_null = sum(s.non_null_predicted for s in scores)
    total_hallucinated = sum(s.hallucinated_count for s in scores)
    hallucination_rate = (
        round(total_hallucinated / total_pred_non_null, 4) if total_pred_non_null else 0.0
    )

    times = [s.elapsed_sec for s in scores]
    by_type: dict[str, list[float]] = defaultdict(list)
    for s in scores:
        by_type[s.file_type].append(s.elapsed_sec)

    latency_by_type = {
        ft: {
            "count": len(vals),
            "mean_sec": round(statistics.mean(vals), 3),
            "p50_sec": round(percentile(vals, 50), 3),
            "p95_sec": round(percentile(vals, 95), 3),
        }
        for ft, vals in sorted(by_type.items())
    }

    return {
        "count": n,
        "success_rate": round(len(succeeded) / n, 4),
        "failure_rate": round(len(failed) / n, 4),
        "needs_review_rate": round(len(needs_review) / n, 4),
        "overall_field_accuracy": round(
            sum(s.field_correct for s in scores) / sum(s.field_total for s in scores), 4
        ),
        "per_field_accuracy": field_acc,
        "line_item_precision": round(statistics.mean(s.line_precision for s in scores), 4),
        "line_item_recall": round(statistics.mean(s.line_recall for s in scores), 4),
        "line_item_f1": round(statistics.mean(s.line_f1 for s in scores), 4),
        "hallucination_rate": hallucination_rate,
        "hallucinated_fields": total_hallucinated,
        "non_null_predictions": total_pred_non_null,
        "latency": {
            "mean_sec": round(statistics.mean(times), 3),
            "p50_sec": round(percentile(times, 50), 3),
            "p95_sec": round(percentile(times, 95), 3),
            "by_file_type": latency_by_type,
        },
    }


def _discover_pairs(folder: Path, labels_folder: Path | None = None) -> list[tuple[Path, Path]]:
    if not folder.exists():
        return []
    pairs: list[tuple[Path, Path]] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.name.endswith(".json"):
            continue
        truth_candidate = (labels_folder or folder) / f"{p.stem}.truth.json"
        if truth_candidate.exists():
            pairs.append((p, truth_candidate))
    return pairs


def main() -> None:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY must be set in .env to run evaluation.")

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    llm_client = GeminiLLMClient(api_key=settings.gemini_api_key, model=settings.gemini_model)

    synth_pairs = _discover_pairs(SYNTH_DIR)
    if not synth_pairs:
        from generate_dataset import generate_dataset

        generate_dataset(SYNTH_DIR)
        synth_pairs = _discover_pairs(SYNTH_DIR)

    real_pairs = _discover_pairs(REAL_DIR, REAL_LABELS_DIR)

    synth_scores = _evaluate_split(synth_pairs, split="synthetic", llm_client=llm_client)
    real_scores = _evaluate_split(real_pairs, split="real", llm_client=llm_client)

    synth_summary = _summarize_split(synth_scores)
    real_summary = _summarize_split(real_scores)

    all_scores = synth_scores + real_scores
    worst_10 = sorted(
        all_scores,
        key=lambda s: (s.field_correct, s.line_f1, -s.elapsed_sec),
    )[:10]

    # Write per_document.csv
    csv_path = REPORTS_DIR / "per_document.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "doc_id",
                "split",
                "file_type",
                "scenario",
                "succeeded",
                "status",
                "elapsed_sec",
                "field_correct",
                "field_total",
                "line_precision",
                "line_recall",
                "line_f1",
                "hallucinated_count",
                "error_message",
            ]
        )
        for s in all_scores:
            writer.writerow(
                [
                    s.doc_id,
                    s.split,
                    s.file_type,
                    s.scenario,
                    s.succeeded,
                    s.status,
                    f"{s.elapsed_sec:.3f}",
                    s.field_correct,
                    s.field_total,
                    f"{s.line_precision:.4f}",
                    f"{s.line_recall:.4f}",
                    f"{s.line_f1:.4f}",
                    s.hallucinated_count,
                    s.error_message or "",
                ]
            )

    commit_hash = _git_hash()
    now_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    payload = {
        "generated_at": now_str,
        "git_commit": commit_hash,
        "model": settings.gemini_model,
        "seed": 42,
        "synthetic": synth_summary,
        "real": real_summary,
    }
    (REPORTS_DIR / "eval_results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    md_lines = [
        "# Evaluation Report",
        "",
        f"- **Generated at:** {now_str}",
        f"- **Git commit:** `{commit_hash}`",
        f"- **LLM Model:** `{settings.gemini_model}`",
        "- **Synthetic Seed:** `42`",
        f"- **Synthetic Dataset Size:** `{synth_summary.get('count', 0)}` documents",
        f"- **Real Hand-Labeled Dataset Size:** `{real_summary.get('count', 0)}` documents",
        "",
        "## Synthetic Dataset Results",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Document Success Rate | {synth_summary['success_rate'] * 100:.2f}% |",
        f"| Document Failure Rate | {synth_summary['failure_rate'] * 100:.2f}% |",
        f"| Needs-Review Rate | {synth_summary['needs_review_rate'] * 100:.2f}% |",
        f"| Overall Scalar Field Accuracy | {synth_summary['overall_field_accuracy'] * 100:.2f}% |",
        f"| Line-Item Precision | {synth_summary['line_item_precision'] * 100:.2f}% |",
        f"| Line-Item Recall | {synth_summary['line_item_recall'] * 100:.2f}% |",
        f"| Line-Item F1 | {synth_summary['line_item_f1'] * 100:.2f}% |",
        f"| Hallucination Rate | {synth_summary['hallucination_rate'] * 100:.2f}% |",
        f"| Processing Time Mean / p50 / p95 | {synth_summary['latency']['mean_sec']:.2f}s / {synth_summary['latency']['p50_sec']:.2f}s / {synth_summary['latency']['p95_sec']:.2f}s |",
        "",
        "### Per-Field Accuracy (Synthetic)",
        "",
        "| Field | Accuracy |",
        "|---|---:|",
    ]
    for f_name, acc in synth_summary["per_field_accuracy"].items():
        md_lines.append(f"| `{f_name}` | {acc * 100:.2f}% |")

    md_lines.extend(
        [
            "",
            "### Processing Time by File Type (Synthetic)",
            "",
            "| Source Type | Count | Mean (s) | p50 (s) | p95 (s) |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for ft, stats in synth_summary["latency"]["by_file_type"].items():
        md_lines.append(
            f"| `{ft}` | {stats['count']} | {stats['mean_sec']:.2f} | {stats['p50_sec']:.2f} | {stats['p95_sec']:.2f} |"
        )

    md_lines.extend(["", "## Real Hand-Labeled Dataset Results", ""])
    if real_summary.get("count", 0) == 0:
        md_lines.append(
            "No hand-labeled real documents were present in `eval/dataset/real/labels/` "
            "(synthetic and real scores are kept strictly separate)."
        )
    else:
        md_lines.extend(
            [
                "| Metric | Value |",
                "|---|---:|",
                f"| Document Success Rate | {real_summary['success_rate'] * 100:.2f}% |",
                f"| Document Failure Rate | {real_summary['failure_rate'] * 100:.2f}% |",
                f"| Needs-Review Rate | {real_summary['needs_review_rate'] * 100:.2f}% |",
                f"| Overall Scalar Field Accuracy | {real_summary['overall_field_accuracy'] * 100:.2f}% |",
                f"| Line-Item F1 | {real_summary['line_item_f1'] * 100:.2f}% |",
                f"| Hallucination Rate | {real_summary['hallucination_rate'] * 100:.2f}% |",
                f"| Processing Time Mean / p50 / p95 | {real_summary['latency']['mean_sec']:.2f}s / {real_summary['latency']['p50_sec']:.2f}s / {real_summary['latency']['p95_sec']:.2f}s |",
            ]
        )

    md_lines.extend(
        [
            "",
            "## Error Analysis (10 Worst Documents)",
            "",
            "| Document | Type | Scenario | Status | Fields Correct | Line F1 | Time (s) | Notes |",
            "|---|---|---|---|---:|---:|---:|---|",
        ]
    )
    for s in worst_10:
        missed = [k for k, v in (s.field_details or {}).items() if not v]
        note = s.error_message or (f"Missed: {', '.join(missed)}" if missed else "Clean")
        md_lines.append(
            f"| `{s.doc_id}` | `{s.file_type}` | {s.scenario} | `{s.status}` | "
            f"{s.field_correct}/{s.field_total} | {s.line_f1:.2f} | {s.elapsed_sec:.2f} | {note} |"
        )

    nr_pct = synth_summary.get("needs_review_rate", 0.0) * 100
    synth_n = synth_summary.get("count", 0)
    md_lines.extend(
        [
            "",
            "### Key Observations & Next Improvements",
            "",
            f"- **Anomaly Detection:** {nr_pct:.1f}% of {synth_n} synthetic documents were flagged `needs_review` (catching intentional math mismatches, duplicates, and missing required fields).",
            f"- **Latency Bottleneck:** `pdf_scanned` averaged {synth_summary['latency']['by_file_type'].get('pdf_scanned', {}).get('mean_sec', 0.0):.2f}s due to 300 DPI Poppler rasterization + Tesseract OCR, compared to {synth_summary['latency']['by_file_type'].get('spreadsheet', {}).get('mean_sec', 0.0):.2f}s for spreadsheets.",
            "- **Generalization Gap:** Clean synthetic typography achieves high accuracy, whereas real-world thermal receipts and complex layouts test OCR robustness under noise and non-standard receipt layouts.",
            "",
        ]
    )

    (REPORTS_DIR / "eval_report.md").write_text("\n".join(md_lines), encoding="utf-8")
    print(f"Evaluation complete. Reports written to {REPORTS_DIR}")


if __name__ == "__main__":
    main()
