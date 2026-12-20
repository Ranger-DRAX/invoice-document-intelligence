import type { DocumentStatus } from "@/lib/types";

const STATUS_STYLES: Record<DocumentStatus, string> = {
  queued: "bg-slate-100 text-slate-700 border-slate-200",
  extracting: "bg-sky-50 text-sky-700 border-sky-200",
  ocr: "bg-cyan-50 text-cyan-700 border-cyan-200",
  ai_extraction: "bg-violet-50 text-violet-700 border-violet-200",
  validating: "bg-amber-50 text-amber-700 border-amber-200",
  completed: "bg-emerald-50 text-emerald-700 border-emerald-200",
  needs_review: "bg-orange-50 text-orange-800 border-orange-300",
  failed: "bg-rose-50 text-rose-700 border-rose-200",
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  const cls = STATUS_STYLES[status] || STATUS_STYLES.queued;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${cls}`}
    >
      {status.replace("_", " ")}
    </span>
  );
}
