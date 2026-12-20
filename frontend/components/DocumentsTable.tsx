"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { listDocuments, reprocessDocument } from "@/lib/api";
import type { DocumentStatus, DocumentSummaryItem } from "@/lib/types";

const ACTIVE_STATUSES = new Set<DocumentStatus>([
  "queued",
  "extracting",
  "ocr",
  "ai_extraction",
  "validating",
]);

export function DocumentsTable() {
  const [items, setItems] = useState<DocumentSummaryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState("");
  const [supplierFilter, setSupplierFilter] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 20;

  const fetchDocs = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setError(null);
      try {
        const res = await listDocuments({
          status: statusFilter,
          supplier: supplierFilter,
          date_from: dateFrom,
          date_to: dateTo,
          limit,
          offset,
        });
        setItems(res.items);
        setTotal(res.total);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load documents");
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [statusFilter, supplierFilter, dateFrom, dateTo, offset]
  );

  useEffect(() => {
    void fetchDocs(false);
  }, [fetchDocs]);

  useEffect(() => {
    const hasActive = items.some((d) => ACTIVE_STATUSES.has(d.status));
    if (!hasActive) return;
    const timer = setInterval(() => {
      void fetchDocs(true);
    }, 2000);
    return () => clearInterval(timer);
  }, [items, fetchDocs]);

  const handleReprocess = async (id: string) => {
    try {
      await reprocessDocument(id);
      await fetchDocs(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reprocess failed");
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Documents</h1>
          <p className="mt-1 text-sm text-slate-600">
            Monitor extraction progress, inspect validation flags, and review invoices.
          </p>
        </div>
        <Link
          href="/"
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
        >
          + Upload Invoices
        </Link>
      </div>

      <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-5">
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            setOffset(0);
            setStatusFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="">All statuses</option>
          <option value="queued">Queued</option>
          <option value="extracting">Extracting</option>
          <option value="ocr">OCR</option>
          <option value="ai_extraction">AI Extraction</option>
          <option value="validating">Validating</option>
          <option value="completed">Completed</option>
          <option value="needs_review">Needs Review</option>
          <option value="failed">Failed</option>
        </select>

        <input
          type="text"
          aria-label="Filter by supplier"
          placeholder="Supplier name..."
          value={supplierFilter}
          onChange={(e) => {
            setOffset(0);
            setSupplierFilter(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />

        <input
          type="date"
          aria-label="Date from"
          value={dateFrom}
          onChange={(e) => {
            setOffset(0);
            setDateFrom(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />

        <input
          type="date"
          aria-label="Date to"
          value={dateTo}
          onChange={(e) => {
            setOffset(0);
            setDateTo(e.target.value);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        />

        <button
          type="button"
          onClick={() => {
            setStatusFilter("");
            setSupplierFilter("");
            setDateFrom("");
            setDateTo("");
            setOffset(0);
          }}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          Reset Filters
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading documents...
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          No documents match the current filters.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-xs">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-600">
              <tr>
                <th className="px-4 py-3">File</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Invoice #</th>
                <th className="px-4 py-3">Supplier</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3 text-right">Total</th>
                <th className="px-4 py-3 text-center">Issues</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((doc) => (
                <tr key={doc.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 font-medium text-slate-900">
                    <Link href={`/documents/${doc.id}`} className="hover:text-indigo-600">
                      {doc.filename}
                    </Link>
                    <div className="text-xs text-slate-400">{doc.file_type}</div>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={doc.status} />
                  </td>
                  <td className="px-4 py-3 text-slate-700">{doc.invoice_number || "—"}</td>
                  <td className="px-4 py-3 text-slate-700">{doc.supplier_name || "—"}</td>
                  <td className="px-4 py-3 text-slate-700">{doc.invoice_date || "—"}</td>
                  <td className="px-4 py-3 text-right font-mono text-slate-900">
                    {doc.total_amount ? `${doc.total_amount} ${doc.currency || ""}` : "—"}
                  </td>
                  <td className="px-4 py-3 text-center">
                    {doc.issue_count > 0 ? (
                      <span className="rounded-full bg-orange-100 px-2 py-0.5 text-xs font-semibold text-orange-800">
                        {doc.issue_count}
                      </span>
                    ) : (
                      <span className="text-slate-400">0</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right space-x-2">
                    <Link
                      href={`/documents/${doc.id}`}
                      className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                    >
                      Review
                    </Link>
                    {doc.status === "failed" && (
                      <button
                        type="button"
                        onClick={() => void handleReprocess(doc.id)}
                        className="rounded bg-rose-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-rose-700"
                      >
                        Reprocess
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > limit && (
        <div className="flex items-center justify-between text-sm text-slate-600">
          <span>
            Showing {offset + 1}–{Math.min(offset + limit, total)} of {total}
          </span>
          <div className="space-x-2">
            <button
              type="button"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - limit))}
              className="rounded border border-slate-300 px-3 py-1 disabled:opacity-50"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={offset + limit >= total}
              onClick={() => setOffset(offset + limit)}
              className="rounded border border-slate-300 px-3 py-1 disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
