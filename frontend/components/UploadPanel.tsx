"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { getDocumentStatus, uploadSingleFileWithProgress } from "@/lib/api";
import type { DocumentStatus } from "@/lib/types";

interface TrackedUpload {
  localId: string;
  filename: string;
  sizeBytes: number;
  uploadProgress: number;
  stage: "pending" | "uploading" | "done" | "error";
  documentId?: string;
  status?: DocumentStatus;
  error?: string;
}

const ACTIVE_STATUSES = new Set<DocumentStatus>([
  "queued",
  "extracting",
  "ocr",
  "ai_extraction",
  "validating",
]);

export function UploadPanel() {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [items, setItems] = useState<TrackedUpload[]>([]);
  const [isUploading, setIsUploading] = useState(false);

  const uploadFiles = useCallback(async (fileList: FileList | File[]) => {
    const files = Array.from(fileList);
    if (files.length === 0) return;

    const initial: TrackedUpload[] = files.map((file, idx) => ({
      localId: `${Date.now()}-${idx}-${file.name}`,
      filename: file.name,
      sizeBytes: file.size,
      uploadProgress: 0,
      stage: "pending",
    }));

    setItems((prev) => [...initial, ...prev]);
    setIsUploading(true);

    await Promise.all(
      files.map(async (file, idx) => {
        const lid = initial[idx].localId;
        setItems((prev) =>
          prev.map((it) => (it.localId === lid ? { ...it, stage: "uploading" } : it))
        );
        try {
          const uploaded = await uploadSingleFileWithProgress(file, (pct) => {
            setItems((prev) =>
              prev.map((it) => (it.localId === lid ? { ...it, uploadProgress: pct } : it))
            );
          });
          setItems((prev) =>
            prev.map((it) =>
              it.localId === lid
                ? {
                    ...it,
                    stage: "done",
                    uploadProgress: 100,
                    documentId: uploaded.id,
                    status: uploaded.status,
                  }
                : it
            )
          );
        } catch (err) {
          const message = err instanceof Error ? err.message : "Upload failed";
          setItems((prev) =>
            prev.map((it) => (it.localId === lid ? { ...it, stage: "error", error: message } : it))
          );
        }
      })
    );
    setIsUploading(false);
  }, []);

  // Poll active uploaded items every 2 seconds until terminal state
  useEffect(() => {
    const active = items.filter(
      (it) => it.documentId && it.status && ACTIVE_STATUSES.has(it.status)
    );
    if (active.length === 0) return;

    const timer = setInterval(async () => {
      await Promise.all(
        active.map(async (it) => {
          if (!it.documentId) return;
          try {
            const latest = await getDocumentStatus(it.documentId);
            setItems((prev) =>
              prev.map((row) =>
                row.documentId === it.documentId
                  ? { ...row, status: latest.status, error: latest.last_error || undefined }
                  : row
              )
            );
          } catch {
            // Keep polling on transient network blip
          }
        })
      );
    }, 2000);
    return () => clearInterval(timer);
  }, [items]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Upload Invoices</h1>
          <p className="mt-1 text-sm text-slate-600">
            Drop digital or scanned PDFs, JPG/PNG/TIFF images, or XLSX/XLS/CSV spreadsheets.
          </p>
        </div>
        <Link
          href="/documents"
          className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          View All Documents
        </Link>
      </div>

      <div
        role="button"
        tabIndex={0}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (e.dataTransfer.files?.length) {
            void uploadFiles(e.dataTransfer.files);
          }
        }}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") inputRef.current?.click();
        }}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-10 text-center transition ${
          dragging
            ? "border-indigo-500 bg-indigo-50"
            : "border-slate-300 bg-white hover:border-indigo-400 hover:bg-slate-50"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          aria-label="Select invoice files"
          accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.xlsx,.xls,.csv"
          className="hidden"
          onChange={(e) => {
            if (e.target.files?.length) {
              void uploadFiles(e.target.files);
              e.target.value = "";
            }
          }}
        />
        <div className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700">
          Multi-file Upload
        </div>
        <p className="mt-3 text-base font-medium text-slate-800">
          {isUploading ? "Uploading files..." : "Drag and drop files here, or click to browse"}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Supports PDF, PNG, JPG, TIFF (multi-frame), XLSX, XLS, and CSV
        </p>
      </div>

      {items.length === 0 ? (
        <div className="rounded-lg border border-slate-200 bg-white p-6 text-center text-sm text-slate-500">
          No files uploaded in this session yet. Select files above to start extraction.
        </div>
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xs">
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-3 text-xs font-semibold uppercase tracking-wide text-slate-600">
            Upload & Processing Queue ({items.length})
          </div>
          <ul className="divide-y divide-slate-200">
            {items.map((item) => (
              <li key={item.localId} className="flex flex-wrap items-center justify-between gap-4 p-4">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-3">
                    <span className="truncate font-medium text-slate-900">{item.filename}</span>
                    {item.status && <StatusBadge status={item.status} />}
                  </div>
                  <div className="mt-2 h-2 w-full max-w-md overflow-hidden rounded-full bg-slate-100">
                    <div
                      className={`h-full transition-all ${
                        item.stage === "error" || item.status === "failed"
                          ? "bg-rose-500"
                          : "bg-indigo-600"
                      }`}
                      style={{ width: `${item.uploadProgress}%` }}
                    />
                  </div>
                  {item.error && (
                    <p className="mt-1 text-xs text-rose-600" role="alert">
                      {item.error}
                    </p>
                  )}
                </div>

                <div className="flex items-center gap-3 text-sm">
                  <span className="text-xs text-slate-500">{item.uploadProgress}%</span>
                  {item.documentId && (
                    <Link
                      href={`/documents/${item.documentId}`}
                      className="rounded-md bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
                    >
                      Inspect
                    </Link>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
