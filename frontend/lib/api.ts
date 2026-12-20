import type {
  CorrectionPatchPayload,
  DocumentListResponse,
  DocumentResultResponse,
  DocumentStatusResponse,
  DocumentUploadItem,
  SearchMode,
  SearchResponse,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") || "http://localhost:8000";

async function parseErrorMessage(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: string; error?: string };
    return data.detail || data.error || `Request failed (${resp.status})`;
  } catch {
    return `Request failed (${resp.status})`;
  }
}

export async function uploadSingleFileWithProgress(
  file: File,
  onProgress: (pct: number) => void
): Promise<DocumentUploadItem> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/documents`);
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0) {
        onProgress(Math.round((ev.loaded / ev.total) * 100));
      }
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const parsed = JSON.parse(xhr.responseText) as { documents: DocumentUploadItem[] };
          if (!parsed.documents?.[0]) {
            reject(new Error("Server returned empty upload response"));
            return;
          }
          onProgress(100);
          resolve(parsed.documents[0]);
        } catch {
          reject(new Error("Invalid JSON response from server"));
        }
      } else {
        try {
          const err = JSON.parse(xhr.responseText) as { detail?: string };
          reject(new Error(err.detail || `Upload failed (${xhr.status})`));
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      }
    };
    xhr.onerror = () => reject(new Error("Network error while uploading file"));

    const formData = new FormData();
    formData.append("files", file);
    xhr.send(formData);
  });
}

export interface ListDocumentsParams {
  status?: string;
  supplier?: string;
  date_from?: string;
  date_to?: string;
  min_amount?: string;
  max_amount?: string;
  limit?: number;
  offset?: number;
}

export async function listDocuments(
  params: ListDocumentsParams = {}
): Promise<DocumentListResponse> {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      qs.set(k, String(v));
    }
  });
  const resp = await fetch(`${API_BASE}/documents?${qs.toString()}`, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as DocumentListResponse;
}

export async function getDocumentStatus(id: string): Promise<DocumentStatusResponse> {
  const resp = await fetch(`${API_BASE}/documents/${id}/status`, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as DocumentStatusResponse;
}

export async function getDocumentResult(id: string): Promise<DocumentResultResponse> {
  const resp = await fetch(`${API_BASE}/documents/${id}/result`, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as DocumentResultResponse;
}

export async function patchDocumentResult(
  id: string,
  payload: CorrectionPatchPayload
): Promise<DocumentResultResponse> {
  const resp = await fetch(`${API_BASE}/documents/${id}/result`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as DocumentResultResponse;
}

export async function reprocessDocument(id: string): Promise<void> {
  const resp = await fetch(`${API_BASE}/documents/${id}/reprocess`, { method: "POST" });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
}

export async function searchInvoices(params: {
  q: string;
  mode: SearchMode;
  status?: string;
  supplier?: string;
}): Promise<SearchResponse> {
  const qs = new URLSearchParams({ q: params.q, mode: params.mode });
  if (params.status) qs.set("status", params.status);
  if (params.supplier) qs.set("supplier", params.supplier);
  const resp = await fetch(`${API_BASE}/search?${qs.toString()}`, { cache: "no-store" });
  if (!resp.ok) {
    throw new Error(await parseErrorMessage(resp));
  }
  return (await resp.json()) as SearchResponse;
}

export function documentFileUrl(id: string): string {
  return `${API_BASE}/documents/${id}/file`;
}
