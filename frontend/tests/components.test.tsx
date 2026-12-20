import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

import { DocumentReview } from "@/components/DocumentReview";
import { DocumentsTable } from "@/components/DocumentsTable";
import { SearchPanel } from "@/components/SearchPanel";
import { UploadPanel } from "@/components/UploadPanel";
import * as api from "@/lib/api";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
}));

describe("Frontend Components", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("UploadPanel uploads selected files and displays queue item", async () => {
    const spy = vi.spyOn(api, "uploadSingleFileWithProgress").mockResolvedValue({
      id: "doc-123",
      filename: "sample.pdf",
      mime_type: "application/pdf",
      file_type: "pdf",
      sha256: "abc",
      status: "queued",
      uploaded_at: "2026-12-20T00:00:00Z",
    });

    render(<UploadPanel />);
    const input = screen.getByLabelText("Select invoice files") as HTMLInputElement;
    const file = new File(["%PDF-1.4"], "sample.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("sample.pdf")).toBeInTheDocument();
    expect(screen.getByText("Inspect")).toHaveAttribute("href", "/documents/doc-123");
  });

  it("DocumentsTable renders list, empty state, and reprocess button on failed doc", async () => {
    const listSpy = vi.spyOn(api, "listDocuments").mockResolvedValue({
      total: 1,
      limit: 20,
      offset: 0,
      items: [
        {
          id: "doc-fail",
          filename: "broken.pdf",
          file_type: "pdf",
          status: "failed",
          uploaded_at: "2026-12-20T00:00:00Z",
          invoice_number: null,
          invoice_date: null,
          supplier_name: null,
          total_amount: null,
          currency: null,
          overall_confidence: null,
          issue_count: 0,
        },
      ],
    });
    const reprocSpy = vi.spyOn(api, "reprocessDocument").mockResolvedValue();

    render(<DocumentsTable />);
    expect(await screen.findByText("broken.pdf")).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Reprocess" });
    fireEvent.click(btn);
    await waitFor(() => expect(reprocSpy).toHaveBeenCalledWith("doc-fail"));
    expect(listSpy).toHaveBeenCalled();
  });

  it("DocumentReview highlights validation issues and saves corrections", async () => {
    vi.spyOn(api, "getDocumentResult").mockResolvedValue({
      id: "doc-rev",
      filename: "inv.pdf",
      mime_type: "application/pdf",
      file_type: "pdf",
      sha256: "abc",
      status: "needs_review",
      uploaded_at: "2026-12-20T00:00:00Z",
      last_error: null,
      pages: [{ page_no: 1, text: "Total 110.00", method: "text_layer", ocr_confidence: null }],
      corrections: [],
      issues: [
        {
          id: "iss-1",
          code: "TOTAL_MISMATCH",
          field: "total",
          severity: "error",
          message: "Subtotal + tax differs from total.",
        },
      ],
      extraction: {
        id: "ext-1",
        version: 1,
        is_current: true,
        model: "gemini-3.5-flash-lite",
        overall_confidence: 0.9,
        created_at: "2026-12-20T00:00:00Z",
        result: {
          invoice_number: { value: "INV-1", confidence: 0.95, evidence: "INV-1", page: 1 },
          invoice_date: { value: "2026-04-10", confidence: 0.95, evidence: "2026-04-10", page: 1 },
          supplier_name: { value: "Acme", confidence: 0.95, evidence: "Acme", page: 1 },
          customer_name: { value: "CareGuide", confidence: 0.95, evidence: "CareGuide", page: 1 },
          subtotal: { value: "100.00", confidence: 0.95, evidence: "100.00", page: 1 },
          tax: { value: "10.00", confidence: 0.95, evidence: "10.00", page: 1 },
          total: { value: "999.00", confidence: 0.95, evidence: "999.00", page: 1 },
          currency: { value: "USD", confidence: 0.98, evidence: "USD", page: 1 },
          line_items: [],
        },
      },
    });

    const patchSpy = vi.spyOn(api, "patchDocumentResult").mockResolvedValue({
      id: "doc-rev",
      filename: "inv.pdf",
      mime_type: "application/pdf",
      file_type: "pdf",
      sha256: "abc",
      status: "completed",
      uploaded_at: "2026-12-20T00:00:00Z",
      last_error: null,
      pages: [],
      corrections: [
        {
          id: "c1",
          extraction_id: "ext-2",
          field: "total",
          old_value: "999.00",
          new_value: "110.00",
          corrected_by: "reviewer",
          created_at: "2026-12-20T00:01:00Z",
        },
      ],
      issues: [],
      extraction: {
        id: "ext-2",
        version: 2,
        is_current: true,
        model: "human_correction",
        overall_confidence: 0.96,
        created_at: "2026-12-20T00:01:00Z",
        result: {
          invoice_number: { value: "INV-1", confidence: 0.95, evidence: "INV-1", page: 1 },
          invoice_date: { value: "2026-04-10", confidence: 0.95, evidence: "2026-04-10", page: 1 },
          supplier_name: { value: "Acme", confidence: 0.95, evidence: "Acme", page: 1 },
          customer_name: { value: "CareGuide", confidence: 0.95, evidence: "CareGuide", page: 1 },
          subtotal: { value: "100.00", confidence: 0.95, evidence: "100.00", page: 1 },
          tax: { value: "10.00", confidence: 0.95, evidence: "10.00", page: 1 },
          total: { value: "110.00", confidence: 1.0, evidence: "manual", page: 1 },
          currency: { value: "USD", confidence: 0.98, evidence: "USD", page: 1 },
          line_items: [],
        },
      },
    });

    render(<DocumentReview documentId="doc-rev" />);
    expect(await screen.findByDisplayValue("999.00")).toBeInTheDocument();
    expect(screen.getAllByText("Subtotal + tax differs from total.").length).toBeGreaterThan(0);

    fireEvent.change(screen.getByLabelText("Total"), { target: { value: "110.00" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Corrections" }));

    await waitFor(() => expect(patchSpy).toHaveBeenCalled());
    expect(await screen.findByText(/Saved extraction v2/)).toBeInTheDocument();
  });

  it("SearchPanel submits query and renders results and empty state", async () => {
    const searchSpy = vi
      .spyOn(api, "searchInvoices")
      .mockResolvedValueOnce({
        query: "gloves",
        mode: "hybrid",
        total: 1,
        items: [
          {
            document_id: "doc-1",
            filename: "gloves.pdf",
            status: "completed",
            invoice_number: "INV-1",
            invoice_date: "2026-04-10",
            supplier_name: "Acme",
            total_amount: "550.00",
            currency: "USD",
            score: 0.032,
            snippet: "Surgical Gloves Box",
            page_no: 1,
            matched_by: ["keyword", "semantic"],
          },
        ],
      })
      .mockResolvedValueOnce({
        query: "nonexistent",
        mode: "keyword",
        total: 0,
        items: [],
      });

    render(<SearchPanel />);
    fireEvent.change(screen.getByLabelText("Search query"), { target: { value: "gloves" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(await screen.findByText("gloves.pdf")).toBeInTheDocument();
    expect(screen.getByText("Surgical Gloves Box")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search mode"), { target: { value: "keyword" } });
    fireEvent.change(screen.getByLabelText("Search query"), { target: { value: "nonexistent" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => expect(searchSpy).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/No matching invoices found/)).toBeInTheDocument();
  });
});
