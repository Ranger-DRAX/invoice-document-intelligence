export type DocumentStatus =
  | "queued"
  | "extracting"
  | "ocr"
  | "ai_extraction"
  | "validating"
  | "completed"
  | "needs_review"
  | "failed";

export interface ExtractedField<T> {
  value: T | null;
  confidence: number;
  evidence: string | null;
  page: number | null;
}

export interface LineItemExtracted {
  description: string | null;
  quantity: string | number | null;
  unit_price: string | number | null;
  amount: string | number | null;
  confidence: number;
  evidence: string | null;
  page: number | null;
}

export interface ExtractionResult {
  invoice_number: ExtractedField<string>;
  invoice_date: ExtractedField<string>;
  supplier_name: ExtractedField<string>;
  customer_name: ExtractedField<string>;
  subtotal: ExtractedField<string | number>;
  tax: ExtractedField<string | number>;
  total: ExtractedField<string | number>;
  currency: ExtractedField<string>;
  line_items: LineItemExtracted[];
  warnings?: string[];
}

export interface DocumentUploadItem {
  id: string;
  filename: string;
  mime_type: string;
  file_type: string;
  sha256: string;
  status: DocumentStatus;
  uploaded_at: string;
}

export interface DocumentSummaryItem {
  id: string;
  filename: string;
  file_type: string;
  status: DocumentStatus;
  uploaded_at: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  total_amount: string | null;
  currency: string | null;
  overall_confidence: number | null;
  issue_count: number;
}

export interface DocumentListResponse {
  items: DocumentSummaryItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ValidationIssue {
  id: string;
  code: string;
  field: string;
  severity: "error" | "warning";
  message: string;
}

export interface DocumentPage {
  page_no: number;
  text: string;
  method: string;
  ocr_confidence: number | null;
}

export interface CorrectionRecord {
  id: string;
  extraction_id: string;
  field: string;
  old_value: string | null;
  new_value: string | null;
  corrected_by: string;
  created_at: string;
}

export interface ExtractionOut {
  id: string;
  version: number;
  is_current: boolean;
  model: string;
  overall_confidence: number;
  created_at: string;
  result: ExtractionResult;
}

export interface DocumentResultResponse {
  id: string;
  filename: string;
  mime_type: string;
  file_type: string;
  sha256: string;
  status: DocumentStatus;
  uploaded_at: string;
  last_error: string | null;
  extraction: ExtractionOut | null;
  issues: ValidationIssue[];
  pages: DocumentPage[];
  corrections: CorrectionRecord[];
}

export interface ProcessingEvent {
  id: string;
  stage: string;
  message: string;
  created_at: string;
}

export interface DocumentStatusResponse {
  id: string;
  filename: string;
  mime_type: string;
  file_type: string;
  sha256: string;
  status: DocumentStatus;
  uploaded_at: string;
  attempts: number;
  last_error: string | null;
  events: ProcessingEvent[];
}

export interface CorrectionLineItemInput {
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
}

export interface CorrectionPatchPayload {
  invoice_number?: string | null;
  invoice_date?: string | null;
  supplier_name?: string | null;
  customer_name?: string | null;
  subtotal?: string | null;
  tax?: string | null;
  total?: string | null;
  currency?: string | null;
  line_items?: CorrectionLineItemInput[];
  corrected_by?: string;
}

export type SearchMode = "hybrid" | "keyword" | "semantic";

export interface SearchHitItem {
  document_id: string;
  filename: string;
  status: DocumentStatus;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  total_amount: string | null;
  currency: string | null;
  score: number;
  snippet: string;
  page_no: number | null;
  matched_by: string[];
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  total: number;
  items: SearchHitItem[];
}
