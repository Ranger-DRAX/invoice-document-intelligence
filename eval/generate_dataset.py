"""Seeded synthetic invoice dataset generator across PDF, image, and spreadsheet formats."""

from __future__ import annotations

import csv
import io
import json
import random
import shutil
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pymupdf
import xlwt
from faker import Faker
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

SEED = 42
ROOT = Path(__file__).resolve().parent.parent
SYNTH_DIR = ROOT / "eval" / "dataset" / "synthetic"

CURRENCIES = ("USD", "EUR", "GBP")
ITEMS_CATALOG = (
    "Surgical Nitrile Gloves (Box)",
    "Digital Diagnostic Thermometer",
    "Sterile Gauze Dressing Pack",
    "Blood Pressure Cuff Adult",
    "Infusion Pump Tubing Set",
    "Pulse Oximeter Sensor",
    "Lab Reagent Assay Kit",
    "Disposable Syringe 10ml Pack",
)


def _generate_invoice_spec(
    rng: random.Random,
    fake: Faker,
    idx: int,
    *,
    missing_tax: bool = False,
    missing_invoice_no: bool = False,
    wrong_math: bool = False,
) -> dict[str, Any]:
    inv_no = None if missing_invoice_no else f"INV-2026-{1000 + idx}"
    inv_date = date(2026, 1, 1) + timedelta(days=rng.randint(0, 300))
    supplier = fake.company()
    customer = "CareGuide Health Systems"
    currency = rng.choice(CURRENCIES)

    n_items = rng.randint(1, 3)
    chosen_descs = rng.sample(ITEMS_CATALOG, n_items)
    line_items: list[dict[str, Any]] = []
    subtotal = Decimal("0.00")
    for desc in chosen_descs:
        qty = Decimal(rng.randint(1, 12))
        unit_price = Decimal(f"{rng.randint(15, 180)}.{rng.choice(['00', '50', '25'])}")
        amount = (qty * unit_price).quantize(Decimal("0.01"))
        subtotal += amount
        line_items.append(
            {
                "description": desc,
                "quantity": str(qty),
                "unit_price": f"{unit_price:.2f}",
                "amount": f"{amount:.2f}",
            }
        )

    tax = None if missing_tax else (subtotal * Decimal("0.10")).quantize(Decimal("0.01"))
    if tax is None:
        total = subtotal
    elif wrong_math:
        total = (subtotal + tax + Decimal("25.00")).quantize(Decimal("0.01"))
    else:
        total = (subtotal + tax).quantize(Decimal("0.01"))

    return {
        "invoice_number": inv_no,
        "invoice_date": inv_date.isoformat(),
        "supplier_name": supplier,
        "customer_name": customer,
        "subtotal": f"{subtotal:.2f}",
        "tax": f"{tax:.2f}" if tax is not None else None,
        "total": f"{total:.2f}",
        "currency": currency,
        "line_items": line_items,
    }


def _spec_lines(spec: dict[str, Any]) -> list[str]:
    lines = ["INVOICE"]
    if spec["invoice_number"] is not None:
        lines.append(f"Invoice Number: {spec['invoice_number']}")
    lines.extend(
        [
            f"Invoice Date: {spec['invoice_date']}",
            f"Supplier: {spec['supplier_name']}",
            f"Customer: {spec['customer_name']}",
            f"Currency: {spec['currency']}",
            "Description | Qty | Unit Price | Amount",
        ]
    )
    for li in spec["line_items"]:
        lines.append(f"{li['description']} | {li['quantity']} | {li['unit_price']} | {li['amount']}")
    lines.append(f"Subtotal: {spec['subtotal']}")
    if spec["tax"] is not None:
        lines.append(f"Tax: {spec['tax']}")
    lines.append(f"Total: {spec['total']} {spec['currency']}")
    return lines


def _render_image(lines: list[str], *, degrade: str | None = None, rng: random.Random) -> Image.Image:
    img = Image.new("RGB", (1400, 1000), color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=28)
    y = 60
    for line in lines:
        draw.text((60, y), line, fill="black", font=font)
        y += 48

    if degrade == "blur_low_contrast":
        img = img.filter(ImageFilter.GaussianBlur(radius=1.8))
        img = ImageEnhance.Contrast(img).enhance(0.65)
    elif degrade == "skew_noise":
        img = img.rotate(rng.uniform(-2.0, 2.0), fillcolor="white", expand=True)
    elif degrade == "rotated_90":
        img = img.rotate(90, expand=True)
    return img


def _write_digital_pdf(path: Path, lines: list[str], *, multipage: bool = False) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    split = len(lines) // 2 if multipage else len(lines)
    for chunk in ([lines[:split], lines[split:]] if multipage else [lines]):
        y = 740
        for line in chunk:
            c.drawString(64, y, line)
            y -= 22
        c.showPage()
    c.save()


def _write_scanned_pdf(path: Path, lines: list[str], rng: random.Random, *, mixed: bool = False) -> None:
    pdf = pymupdf.open()  # type: ignore[no-untyped-call]
    if mixed:
        split = len(lines) // 2
        p1 = pdf.new_page(width=612, height=792)
        y = 72
        for line in lines[:split]:
            p1.insert_text((50, y), line, fontsize=12)
            y += 20
        img = _render_image(lines[split:], degrade="skew_noise", rng=rng)
    else:
        img = _render_image(lines, degrade="skew_noise", rng=rng)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    p_scan = pdf.new_page(width=612, height=792)
    p_scan.insert_image(pymupdf.Rect(24, 24, 588, 650), stream=buf.getvalue())
    pdf.save(str(path))
    pdf.close()


def _write_xlsx(path: Path, spec: dict[str, Any]) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Summary"
    ws1.append(["InvoiceNumber", "InvoiceDate", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"])
    ws1.append(
        [
            spec["invoice_number"],
            spec["invoice_date"],
            spec["supplier_name"],
            spec["customer_name"],
            spec["subtotal"],
            spec["tax"],
            spec["total"],
            spec["currency"],
        ]
    )
    ws2 = wb.create_sheet("LineItems")
    ws2.append(["Description", "Quantity", "UnitPrice", "Amount"])
    for li in spec["line_items"]:
        ws2.append([li["description"], li["quantity"], li["unit_price"], li["amount"]])
    wb.save(path)


def _write_xls(path: Path, spec: dict[str, Any]) -> None:
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Invoice")
    headers = ["InvoiceNumber", "InvoiceDate", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"]
    for col, h in enumerate(headers):
        ws.write(0, col, h)
    vals = [
        spec["invoice_number"] or "",
        spec["invoice_date"],
        spec["supplier_name"],
        spec["customer_name"],
        spec["subtotal"],
        spec["tax"] or "",
        spec["total"],
        spec["currency"],
    ]
    for col, v in enumerate(vals):
        ws.write(1, col, v)
    row = 3
    ws.write(row, 0, "Description")
    ws.write(row, 1, "Quantity")
    ws.write(row, 2, "UnitPrice")
    ws.write(row, 3, "Amount")
    for li in spec["line_items"]:
        row += 1
        ws.write(row, 0, li["description"])
        ws.write(row, 1, li["quantity"])
        ws.write(row, 2, li["unit_price"])
        ws.write(row, 3, li["amount"])
    wb.save(str(path))


def _write_csv(path: Path, spec: dict[str, Any]) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        ["InvoiceNumber", "InvoiceDate", "Supplier", "Customer", "Description", "Quantity", "UnitPrice", "Amount", "Subtotal", "Tax", "Total", "Currency"]
    )
    for li in spec["line_items"]:
        writer.writerow(
            [
                spec["invoice_number"] or "",
                spec["invoice_date"],
                spec["supplier_name"],
                spec["customer_name"],
                li["description"],
                li["quantity"],
                li["unit_price"],
                li["amount"],
                spec["subtotal"],
                spec["tax"] or "",
                spec["total"],
                spec["currency"],
            ]
        )
    path.write_bytes(buf.getvalue().encode("cp1252", errors="replace"))


def generate_dataset(output_dir: Path = SYNTH_DIR, seed: int = SEED) -> list[dict[str, Any]]:
    """Generate deterministic multi-format synthetic invoice dataset with ground truth."""
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    fake = Faker()
    fake.seed_instance(seed)

    plan = [
        ("pdf_digital", ".pdf", "clean"),
        ("pdf_digital", ".pdf", "clean"),
        ("pdf_digital", ".pdf", "multipage"),
        ("pdf_digital", ".pdf", "missing_tax"),
        ("pdf_digital", ".pdf", "wrong_math"),
        ("pdf_digital", ".pdf", "duplicate_of_0"),
        ("pdf_scanned", ".pdf", "scanned"),
        ("pdf_scanned", ".pdf", "scanned"),
        ("pdf_mixed", ".pdf", "mixed"),
        ("image_png", ".png", "clean"),
        ("image_png", ".png", "missing_invoice_no"),
        ("image_jpg", ".jpg", "blur_low_contrast"),
        ("image_jpg", ".jpg", "skew_noise"),
        ("image_png", ".png", "rotated_90"),
        ("image_tiff", ".tiff", "multiframe"),
        ("xlsx", ".xlsx", "clean"),
        ("xlsx", ".xlsx", "wrong_math"),
        ("xls", ".xls", "clean"),
        ("csv", ".csv", "semicolon_cp1252"),
        ("csv", ".csv", "missing_tax"),
    ]

    manifest: list[dict[str, Any]] = []
    specs: list[dict[str, Any]] = []

    for idx, (fmt, ext, scenario) in enumerate(plan):
        if scenario == "duplicate_of_0":
            spec = dict(specs[0])
        else:
            spec = _generate_invoice_spec(
                rng,
                fake,
                idx,
                missing_tax=(scenario == "missing_tax"),
                missing_invoice_no=(scenario == "missing_invoice_no"),
                wrong_math=(scenario == "wrong_math"),
            )
        specs.append(spec)
        stem = f"inv_{idx:03d}_{fmt}_{scenario}"
        file_path = output_dir / f"{stem}{ext}"
        truth_path = output_dir / f"{stem}.truth.json"
        lines = _spec_lines(spec)

        if fmt == "pdf_digital":
            _write_digital_pdf(file_path, lines, multipage=(scenario == "multipage"))
        elif fmt in ("pdf_scanned", "pdf_mixed"):
            _write_scanned_pdf(file_path, lines, rng, mixed=(fmt == "pdf_mixed"))
        elif fmt == "image_png":
            degrade = "rotated_90" if scenario == "rotated_90" else None
            _render_image(lines, degrade=degrade, rng=rng).save(file_path, format="PNG")
        elif fmt == "image_jpg":
            img = _render_image(lines, degrade=scenario, rng=rng)
            img.save(file_path, format="JPEG", quality=65 if scenario == "blur_low_contrast" else 85)
        elif fmt == "image_tiff":
            split = len(lines) // 2
            f1 = _render_image(lines[:split], degrade=None, rng=rng)
            f2 = _render_image(lines[split:], degrade=None, rng=rng)
            f1.save(file_path, format="TIFF", save_all=True, append_images=[f2])
        elif fmt == "xlsx":
            _write_xlsx(file_path, spec)
        elif fmt == "xls":
            _write_xls(file_path, spec)
        elif fmt == "csv":
            _write_csv(file_path, spec)

        truth_payload = {
            **spec,
            "_meta": {"doc_id": stem, "format": fmt, "scenario": scenario, "seed": seed},
        }
        truth_path.write_text(json.dumps(truth_payload, indent=2), encoding="utf-8")
        manifest.append({"doc_id": stem, "file": str(file_path), "truth": str(truth_path)})

    print(f"Generated {len(manifest)} synthetic evaluation invoices in {output_dir} (seed={seed})")
    return manifest


if __name__ == "__main__":
    generate_dataset()
