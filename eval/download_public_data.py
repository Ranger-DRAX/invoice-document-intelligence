"""Attempt to download a small public sample of real receipt/invoice images if reachable."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL_DIR = ROOT / "eval" / "dataset" / "real"
LABELS_DIR = REAL_DIR / "labels"

# Public sample invoices/receipts from open-source OCR test fixtures (best-effort)
PUBLIC_SAMPLES: list[tuple[str, str]] = [
    (
        "sroie_sample_01.jpg",
        "https://raw.githubusercontent.com/zzzDavid/ICDAR-2019-SROIE/master/data/img/000.jpg",
    ),
    (
        "sroie_sample_02.jpg",
        "https://raw.githubusercontent.com/zzzDavid/ICDAR-2019-SROIE/master/data/img/001.jpg",
    ),
]


def main() -> None:
    REAL_DIR.mkdir(parents=True, exist_ok=True)
    LABELS_DIR.mkdir(parents=True, exist_ok=True)

    downloaded = 0
    for filename, url in PUBLIC_SAMPLES:
        dest = REAL_DIR / filename
        if dest.exists():
            downloaded += 1
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "invoice-intel-eval/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    dest.write_bytes(resp.read())
                    downloaded += 1
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"Could not download {url}: {exc}")

    status_file = REAL_DIR / "README.json"
    status_file.write_text(
        json.dumps(
            {
                "downloaded_files": downloaded,
                "labels_dir": str(LABELS_DIR),
                "note": "Place hand-labeled *.truth.json files in labels/ to include real samples in eval.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Public download complete: {downloaded} file(s) present in {REAL_DIR}")


if __name__ == "__main__":
    main()
