"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import {
  documentFileUrl,
  getDocumentResult,
  patchDocumentResult,
  reprocessDocument,
} from "@/lib/api";
import type {
  CorrectionLineItemInput,
  DocumentResultResponse,
  ValidationIssue,
} from "@/lib/types";

interface FormState {
  invoice_number: string;
  invoice_date: string;
  supplier_name: string;
  customer_name: string;
  subtotal: string;
  tax: string;
  total: string;
  currency: string;
  line_items: CorrectionLineItemInput[];
}

function toFormState(data: DocumentResultResponse): FormState {
  const res = data.extraction?.result;
  return {
    invoice_number: res?.invoice_number.value ?? "",
    invoice_date: res?.invoice_date.value ?? "",
    supplier_name: res?.supplier_name.value ?? "",
    customer_name: res?.customer_name.value ?? "",
    subtotal: res?.subtotal.value !== null && res?.subtotal.value !== undefined ? String(res.subtotal.value) : "",
    tax: res?.tax.value !== null && res?.tax.value !== undefined ? String(res.tax.value) : "",
    total: res?.total.value !== null && res?.total.value !== undefined ? String(res.total.value) : "",
    currency: res?.currency.value ?? "",
    line_items: (res?.line_items || []).map((li) => ({
      description: li.description ?? "",
      quantity: li.quantity !== null && li.quantity !== undefined ? String(li.quantity) : "",
      unit_price: li.unit_price !== null && li.unit_price !== undefined ? String(li.unit_price) : "",
      amount: li.amount !== null && li.amount !== undefined ? String(li.amount) : "",
    })),
  };
}

export function DocumentReview({ documentId }: { documentId: string }) {
  const [data, setData] = useState<DocumentResultResponse | null>(null);
  const [form, setForm] = useState<FormState | null>(null);
  const [previewTab, setPreviewTab] = useState<"file" | "text">("file");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getDocumentResult(documentId);
      setData(res);
      setForm(toFormState(res));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load document");
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setSaving(true);
    setError(null);
    setSaveMessage(null);
    try {
      const updated = await patchDocumentResult(documentId, {
        invoice_number: form.invoice_number.trim() || null,
        invoice_date: form.invoice_date.trim() || null,
        supplier_name: form.supplier_name.trim() || null,
        customer_name: form.customer_name.trim() || null,
        subtotal: form.subtotal.trim() || null,
        tax: form.tax.trim() || null,
        total: form.total.trim() || null,
        currency: form.currency.trim() || null,
        line_items: form.line_items.map((li) => ({
          description: li.description?.trim() || null,
          quantity: li.quantity?.trim() || null,
          unit_price: li.unit_price?.trim() || null,
          amount: li.amount?.trim() || null,
        })),
        corrected_by: "reviewer",
      });
      setData(updated);
      setForm(toFormState(updated));
      setSaveMessage(`Saved extraction v${updated.extraction?.version ?? "?"} and re-validated.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save corrections");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
        Loading document details...
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700" role="alert">
        {error}
      </div>
    );
  }

  if (!data || !form) return null;

  const issuesByField = new Map<string, ValidationIssue[]>();
  for (const iss of data.issues) {
    const list = issuesByField.get(iss.field) || [];
    list.push(iss);
    issuesByField.set(iss.field, list);
  }

  const scalarFields: Array<{
    key: keyof Omit<FormState, "line_items">;
    label: string;
    type?: string;
  }> = [
    { key: "invoice_number", label: "Invoice Number" },
    { key: "invoice_date", label: "Invoice Date", type: "date" },
    { key: "supplier_name", label: "Supplier Name" },
    { key: "customer_name", label: "Customer Name" },
    { key: "subtotal", label: "Subtotal" },
    { key: "tax", label: "Tax" },
    { key: "total", label: "Total" },
    { key: "currency", label: "Currency (ISO 4217)" },
  ];

  const isImage = data.mime_type.startsWith("image/");
  const isPdf = data.mime_type === "application/pdf";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <Link href="/documents" className="text-sm text-indigo-600 hover:underline">
              ← Documents
            </Link>
            <StatusBadge status={data.status} />
            {data.extraction && (
              <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                v{data.extraction.version} · {data.extraction.model} ·{" "}
                {(data.extraction.overall_confidence * 100).toFixed(0)}% conf
              </span>
            )}
          </div>
          <h1 className="mt-1 text-xl font-bold text-slate-900">{data.filename}</h1>
        </div>
        {data.status === "failed" && (
          <button
            type="button"
            onClick={async () => {
              await reprocessDocument(data.id);
              await load();
            }}
            className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-medium text-white hover:bg-rose-700"
          >
            Reprocess Failed Document
          </button>
        )}
      </div>

      {data.last_error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          <strong>Processing Error:</strong> {data.last_error}
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {error}
        </div>
      )}

      {saveMessage && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
          {saveMessage}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Left: Document Preview & Extracted Text */}
        <div className="flex flex-col rounded-xl border border-slate-200 bg-white overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5">
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setPreviewTab("file")}
                className={`rounded px-3 py-1 text-xs font-medium ${
                  previewTab === "file" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                }`}
              >
                Original Preview
              </button>
              <button
                type="button"
                onClick={() => setPreviewTab("text")}
                className={`rounded px-3 py-1 text-xs font-medium ${
                  previewTab === "text" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
                }`}
              >
                Extracted Text ({data.pages.length})
              </button>
            </div>
            <a
              href={documentFileUrl(data.id)}
              target="_blank"
              rel="noreferrer"
              className="text-xs text-indigo-600 hover:underline"
            >
              Download
            </a>
          </div>

          <div className="h-[640px] overflow-auto p-4">
            {previewTab === "file" ? (
              isPdf ? (
                <iframe
                  title="Document PDF Preview"
                  src={documentFileUrl(data.id)}
                  className="h-full w-full rounded border border-slate-200"
                />
              ) : isImage ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={documentFileUrl(data.id)}
                  alt={data.filename}
                  className="mx-auto max-h-full rounded border border-slate-200 object-contain"
                />
              ) : (
                <div className="space-y-3">
                  <p className="text-xs text-slate-500">
                    Spreadsheet preview rendered from parsed sheets:
                  </p>
                  {data.pages.map((p) => (
                    <pre
                      key={p.page_no}
                      className="overflow-x-auto rounded bg-slate-50 p-3 text-xs text-slate-800"
                    >
                      {p.text}
                    </pre>
                  ))}
                </div>
              )
            ) : data.pages.length === 0 ? (
              <p className="text-sm text-slate-500">No extracted text available yet.</p>
            ) : (
              <div className="space-y-4">
                {data.pages.map((p) => (
                  <div key={p.page_no} className="rounded-lg border border-slate-200 p-3">
                    <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                      <span>Page {p.page_no}</span>
                      <span>
                        {p.method}
                        {p.ocr_confidence !== null ? ` (${p.ocr_confidence.toFixed(1)}% OCR)` : ""}
                      </span>
                    </div>
                    <pre className="whitespace-pre-wrap font-mono text-xs text-slate-800">
                      {p.text || "(empty)"}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right: Editable Fields & Validation Issues */}
        <div className="space-y-4">
          {data.issues.length > 0 && (
            <div className="rounded-xl border border-orange-200 bg-orange-50 p-4">
              <h2 className="text-sm font-semibold text-orange-900">
                Validation Issues ({data.issues.length})
              </h2>
              <ul className="mt-2 space-y-1 text-xs text-orange-800">
                {data.issues.map((iss) => (
                  <li key={iss.id}>
                    <span className="font-semibold uppercase">[{iss.severity}]</span>{" "}
                    <span className="font-mono">{iss.field}</span>: {iss.message}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {!data.extraction ? (
            <div className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
              Extraction has not completed for this document yet (status: {data.status}).
            </div>
          ) : (
            <form
              onSubmit={handleSave}
              className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
            >
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                {scalarFields.map(({ key, label, type }) => {
                  const fieldIssues = issuesByField.get(key) || [];
                  const hasError = fieldIssues.some((i) => i.severity === "error");
                  const fieldMeta = data.extraction?.result[key];

                  return (
                    <div key={key}>
                      <div className="flex items-center justify-between">
                        <label
                          htmlFor={`field-${key}`}
                          className="block text-xs font-semibold text-slate-700"
                        >
                          {label}
                        </label>
                        {fieldMeta && (
                          <span className="text-[11px] text-slate-400">
                            {(fieldMeta.confidence * 100).toFixed(0)}%
                          </span>
                        )}
                      </div>
                      <input
                        id={`field-${key}`}
                        type={type || "text"}
                        value={form[key]}
                        onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                        className={`mt-1 w-full rounded-lg border px-3 py-2 text-sm ${
                          hasError
                            ? "border-rose-400 bg-rose-50/40"
                            : fieldIssues.length > 0
                              ? "border-amber-400 bg-amber-50/40"
                              : "border-slate-300"
                        }`}
                      />
                      {fieldIssues.map((iss) => (
                        <p key={iss.id} className="mt-1 text-xs text-rose-600">
                          {iss.message}
                        </p>
                      ))}
                    </div>
                  );
                })}
              </div>

              <div className="border-t border-slate-200 pt-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-slate-800">
                    Line Items ({form.line_items.length})
                  </h3>
                  <button
                    type="button"
                    onClick={() =>
                      setForm({
                        ...form,
                        line_items: [
                          ...form.line_items,
                          { description: "", quantity: "", unit_price: "", amount: "" },
                        ],
                      })
                    }
                    className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  >
                    + Add Line
                  </button>
                </div>

                {form.line_items.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">No line items extracted.</p>
                ) : (
                  <div className="mt-2 space-y-2">
                    {form.line_items.map((li, idx) => (
                      <div key={idx} className="grid grid-cols-12 gap-2">
                        <input
                          aria-label={`Line ${idx + 1} description`}
                          placeholder="Description"
                          value={li.description ?? ""}
                          onChange={(e) => {
                            const next = [...form.line_items];
                            next[idx] = { ...next[idx], description: e.target.value };
                            setForm({ ...form, line_items: next });
                          }}
                          className="col-span-5 rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                        <input
                          aria-label={`Line ${idx + 1} quantity`}
                          placeholder="Qty"
                          value={li.quantity ?? ""}
                          onChange={(e) => {
                            const next = [...form.line_items];
                            next[idx] = { ...next[idx], quantity: e.target.value };
                            setForm({ ...form, line_items: next });
                          }}
                          className="col-span-2 rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                        <input
                          aria-label={`Line ${idx + 1} unit price`}
                          placeholder="Price"
                          value={li.unit_price ?? ""}
                          onChange={(e) => {
                            const next = [...form.line_items];
                            next[idx] = { ...next[idx], unit_price: e.target.value };
                            setForm({ ...form, line_items: next });
                          }}
                          className="col-span-2 rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                        <input
                          aria-label={`Line ${idx + 1} amount`}
                          placeholder="Amount"
                          value={li.amount ?? ""}
                          onChange={(e) => {
                            const next = [...form.line_items];
                            next[idx] = { ...next[idx], amount: e.target.value };
                            setForm({ ...form, line_items: next });
                          }}
                          className="col-span-2 rounded border border-slate-300 px-2 py-1 text-xs"
                        />
                        <button
                          type="button"
                          aria-label={`Remove line ${idx + 1}`}
                          onClick={() =>
                            setForm({
                              ...form,
                              line_items: form.line_items.filter((_, i) => i !== idx),
                            })
                          }
                          className="col-span-1 rounded text-xs text-rose-600 hover:bg-rose-50"
                        >
                          ×
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="flex justify-end pt-2">
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {saving ? "Saving & Re-validating..." : "Save Corrections"}
                </button>
              </div>
            </form>
          )}

          {data.corrections.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Correction Audit Log
              </h3>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {data.corrections.map((c) => (
                  <li key={c.id}>
                    <span className="font-mono font-medium text-slate-800">{c.field}</span>:{" "}
                    <span className="line-through">{c.old_value ?? "null"}</span> →{" "}
                    <span className="font-medium text-emerald-700">{c.new_value ?? "null"}</span>{" "}
                    (by {c.corrected_by})
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
