# Invoice Document Intelligence System

## 1. Overview

An end-to-end AI-powered invoice ingestion, extraction, validation, human review, and hybrid search platform. It accepts multi-file uploads across PDFs (digital, scanned, and mixed), images (JPG, PNG, multi-frame TIFF), and spreadsheets (XLSX, XLS, CSV), extracts structured invoice fields and line items without inventing missing values, verifies every extracted value against source evidence, validates financial arithmetic and duplicates, indexes text into PostgreSQL (`tsvector`) and ChromaDB for Reciprocal Rank Fusion hybrid search, and provides a Next.js UI for upload, progress monitoring, side-by-side manual correction, and search.

![Invoice Review Screen](docs/screenshots/review.png)

---

## 2. Features

- **Supported Document Formats (magic-byte sniffed):**
  - **PDF:** digital text-layer (`PyMuPDF`), scanned (`Poppler` 300 DPI + `Tesseract`), and mixed PDFs with per-page fallback, plus password-protected/corrupt detection.
  - **Images:** `PNG`, `JPEG`, and multi-frame `TIFF` with OpenCV preprocessing (grayscale, upscaling, OSD/rotation fallback, CLAHE), blur/contrast quality detection (`low_ocr_quality`), and word-level OCR confidence.
  - **Spreadsheets:** multi-sheet `XLSX`, legacy BIFF8 `XLS`, and `CSV` with automatic encoding (`chardet`) and delimiter (`;`, `,`, `\t`, `|`) detection plus empty-sheet warnings.
- **Structured AI Extraction Fields:**
  - `invoice_number`, `invoice_date` (ISO 8601), `supplier_name`, `customer_name`, `subtotal`, `tax`, `total` (`Decimal`), `currency` (ISO 4217), and `line_items[]` (`description`, `quantity`, `unit_price`, `amount`), each carrying `confidence`, verbatim `evidence`, and `page`.
  - Null-first prompt contract, JSON repair & retry, regex cross-check, and evidence verification that nulls unverifiable hallucinations.
- **Validation Rules Engine:**
  - Required fields, negative/non-finite numeric sanity, `quantity * unit_price = amount`, `sum(line_items) = subtotal`, `subtotal + tax = total` (`±0.01` tolerance), exact SHA-256 duplicate, fuzzy supplier + invoice number + total duplicate, future invoice dates, ISO 4217 currency check, implausible tax rates (`>35%` warning, `>50%` error), and low-confidence review flagging (`needs_review`).
- **Search Modes:**
  - `keyword` (PostgreSQL `tsvector` with GIN index), `semantic` (ChromaDB cosine similarity via `GeminiEmbedder` / `SentenceTransformerEmbedder`), and `hybrid` (Reciprocal Rank Fusion) with structured metadata filters.

---

## 3. Setup Instructions (Native)

### Prerequisites

| Tool | Minimum Version | Tested Version |
|---|---|---|
| Python | 3.11+ | `3.14.4` |
| Node.js / npm | Node 20+ | `v24.14.0` / `11.19.0` |
| PostgreSQL | 15+ | `18.6` |
| Redis | 6+ | `8.12.2` |
| Tesseract OCR | 5+ (`eng` + `osd` traineddata) | `5.5.6` |
| Poppler | `pdftoppm` | `26.09.0` |
| GNU Make | 4+ | `4.4.1` |

#### Install Prerequisites by OS

- **Ubuntu / WSL2:**
  ```bash
  sudo apt-get update && sudo apt-get install -y \
    python3.12 python3.12-venv nodejs npm postgresql redis-server \
    tesseract-ocr tesseract-ocr-eng poppler-utils make
  sudo service postgresql start && sudo service redis-server start
  ```
- **macOS (Homebrew):**
  ```bash
  brew install python@3.12 node postgresql@16 redis tesseract poppler make
  brew services start postgresql@16 && brew services start redis
  ```
- **Windows (PowerShell + Scoop):**
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
  Invoke-RestMethod -Uri https://get.scoop.sh | Invoke-Expression
  scoop bucket add extras
  scoop install make tesseract poppler redis
  ```
  Download `eng.traineddata` and `osd.traineddata` from `tesseract-ocr/tessdata_fast` into `~\scoop\apps\tesseract\current\tessdata\` (or run `scoop install tesseract-languages`). Ensure PostgreSQL 15+ is installed and running.

### Clone and Install Dependencies

```bash
git clone <your-repo-url> CareGuide_Assesment
cd CareGuide_Assesment
make setup
```

### Configure `.env`

Copy `.env.example` to `.env` and populate your local settings:

| Variable | Purpose | Example | Required |
|---|---|---|---|
| `APP_ENV` | Runtime environment name | `development` | No |
| `LOG_LEVEL` | Structured log verbosity | `INFO` | No |
| `STORAGE_DIR` | Local uploaded file directory | `./storage` | Yes |
| `DATABASE_URL` | Primary PostgreSQL SQLAlchemy URL | `postgresql+psycopg://postgres:postgres@localhost:5432/invoice_intel` | Yes |
| `TEST_DATABASE_URL` | Test PostgreSQL database URL | `postgresql+psycopg://postgres:postgres@localhost:5432/invoice_intel_test` | Yes (tests) |
| `REDIS_URL` | Redis base URL | `redis://localhost:6379/0` | Yes |
| `CELERY_BROKER_URL` | Celery task broker | `redis://localhost:6379/0` | Yes |
| `CELERY_RESULT_BACKEND` | Celery result backend | `redis://localhost:6379/1` | Yes |
| `CHROMA_PERSIST_DIR` | Local persistent ChromaDB path | `./storage/chroma` | Yes |
| `CHROMA_COLLECTION_NAME` | ChromaDB collection name | `invoice_chunks` | No |
| `LLM_PROVIDER` | AI extraction provider | `gemini` | No |
| `GEMINI_API_KEY` | Google Gemini API key (never commit) | `your_gemini_api_key_here` | Yes (AI/eval) |
| `GEMINI_MODEL` | Gemini model ID | `gemini-3.5-flash-lite` | No |
| `EMBEDDER_PROVIDER` | `gemini`, `sentence_transformers`, or `hash` | `gemini` | No |
| `EMBEDDING_MODEL` | Embedding model name | `gemini-embedding-001` | No |
| `EMBEDDING_DIM` | Embedding vector size | `384` | No |
| `TESSERACT_CMD` | Explicit path to `tesseract` binary | *(empty = auto-detect)* | No |
| `POPPLER_PATH` | Explicit path to Poppler `bin` folder | *(empty = auto-detect)* | No |
| `NEXT_PUBLIC_API_URL` | Backend base URL used by frontend | `http://localhost:8000` | Yes |

### Create Databases and Migrate

```bash
createdb -U postgres invoice_intel
createdb -U postgres invoice_intel_test
make migrate
```

### Run the System (4 Terminals)

```bash
# Terminal 1: Redis (if not already running as a service)
redis-server

# Terminal 2: FastAPI backend (port 8000)
make api

# Terminal 3: Celery background worker
make worker

# Terminal 4: Next.js frontend (port 3000)
make web
```

### Smoke Test

Upload the sample fixture via curl or at `http://localhost:3000`:

```bash
curl -F "files=@backend/tests/fixtures/sample_invoice.pdf" http://localhost:8000/documents
```

Expected: HTTP `201` with `status: "queued"`, followed within seconds by `completed` when polling `GET /documents/{id}/status` and full extracted fields (`INV-2026-0001`, `Acme Medical Supplies LLC`, `550.00 USD`, 2 line items) at `GET /documents/{id}/result`.

### Troubleshooting

1. **Tesseract not on PATH / missing `eng.traineddata`:** Set `TESSERACT_CMD` in `.env` and ensure `eng.traineddata` + `osd.traineddata` exist in Tesseract's `tessdata` directory (`tesseract --list-langs` should list `eng` and `osd`).
2. **Poppler missing (`pdftoppm` error):** Install `poppler` and set `POPPLER_PATH` in `.env` to the folder containing `pdftoppm`.
3. **PostgreSQL database missing or auth failure:** Confirm PostgreSQL service is running, verify `DATABASE_URL` credentials in `.env`, and create `invoice_intel` + `invoice_intel_test` before `make migrate`.
4. **Redis connection refused:** Start `redis-server` on port `6379` before uploading files or starting `make worker`.
5. **Missing or deprecated Gemini API key/model:** Set a valid `GEMINI_API_KEY` in `.env` and use an active model (`gemini-3.5-flash-lite` for extraction, `gemini-embedding-001` for embeddings).

### Optional: Docker Setup

*(Dockerfiles and Compose added in Phase 10; requires Docker Desktop / Engine.)*

```bash
cp .env.example .env   # add your GEMINI_API_KEY
docker compose up --build
```

Services exposed: Frontend (`http://localhost:3000`), FastAPI (`http://localhost:8000/docs`), PostgreSQL (`5432`), Redis (`6379`).

---

## 4. Architecture

```mermaid
flowchart LR
    U[User / Browser] --> FE[Next.js Frontend]
    FE -->|REST| API[FastAPI]
    API -->|store file + metadata| FS[(Local file storage)]
    API --> PG[(PostgreSQL 18 + tsvector)]
    API -->|enqueue job| R[(Redis)]
    R --> W[Celery Worker]
    W --> EX[Extraction layer]
    EX -->|text layer| PDF[PyMuPDF]
    EX -->|scans / images| OCR[OpenCV + Tesseract]
    EX -->|xlsx xls csv| SP[pandas / openpyxl / xlrd]
    W --> AI[LLM extraction + evidence check]
    AI --> LLM[(Gemini LLM API)]
    W --> VAL[Validation engine]
    W --> EMB[Chunk + Embed]
    EMB --> PG
    EMB --> CH[(ChromaDB)]
    W -->|results, issues, events| PG
    API -->|search: FTS + ChromaDB + RRF| PG
    API -->|semantic vectors| CH
```

### Pipeline & Status Machine

`queued -> extracting -> ocr (if scanned/image) -> ai_extraction -> validating -> completed | needs_review | failed`

- **FastAPI (`app/api/`):** Handles uploads, status/result retrieval, inline file streaming, paginated filtering, versioned corrections, failed-job reprocessing, and hybrid search.
- **Celery Worker (`app/workers/` & `app/services/pipeline.py`):** Executes extraction, AI parsing, validation, and chunk indexing asynchronously with exponential backoff retries for transient `LLMError`s and immediate `failed` recording for permanent errors.

---

## 5. Database Schema

```mermaid
erDiagram
    documents ||--o{ processing_jobs : has
    documents ||--o{ processing_events : logs
    documents ||--o{ document_pages : contains
    documents ||--o{ extractions : produces
    documents ||--o{ chunks : indexed_as
    extractions ||--o{ line_items : has
    extractions ||--o{ validation_issues : raises
    extractions ||--o{ corrections : revised_by

    documents {
        uuid id PK
        text filename
        text mime_type
        text file_type
        text sha256 "indexed"
        text storage_path
        text status "indexed"
        timestamptz uploaded_at
    }
    processing_jobs {
        uuid id PK
        uuid document_id FK
        int attempts
        text last_error
        timestamptz started_at
        timestamptz finished_at
    }
    processing_events {
        uuid id PK
        uuid document_id FK
        text stage
        text message
        timestamptz created_at
    }
    document_pages {
        uuid id PK
        uuid document_id FK
        int page_no
        text text
        text method
        float ocr_confidence
    }
    extractions {
        uuid id PK
        uuid document_id FK
        int version
        bool is_current "indexed"
        jsonb result
        text model
        float overall_confidence
        text invoice_number "indexed"
        date invoice_date "indexed"
        text supplier_name "indexed"
        numeric total_amount "indexed"
        text currency
        timestamptz created_at
    }
    line_items {
        uuid id PK
        uuid extraction_id FK
        text description
        numeric quantity
        numeric unit_price
        numeric amount
    }
    validation_issues {
        uuid id PK
        uuid extraction_id FK
        text code
        text field
        text severity
        text message
    }
    corrections {
        uuid id PK
        uuid extraction_id FK
        text field
        text old_value
        text new_value
        text corrected_by
        timestamptz created_at
    }
    chunks {
        uuid id PK
        uuid document_id FK
        int chunk_no
        int page_no
        text text
        text chroma_id "indexed"
        tsvector tsv "GIN index"
    }
```

- **Indexes:** GIN index `ix_chunks_tsv` on generated `chunks.tsv`, B-tree indexes on `documents.sha256` (non-unique so exact duplicate uploads can be ingested and flagged during validation), `documents.status`, `chunks.chroma_id`, and `extractions` filter columns (`invoice_number`, `invoice_date`, `supplier_name`, `total_amount`, `is_current`).

---

## 6. API Overview

Full request/response contracts are documented in [`docs/API.md`](docs/API.md) and live OpenAPI at `http://localhost:8000/docs`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Service health check |
| `POST` | `/documents` | Multi-file upload, magic-byte sniffing, SHA-256, queue background task |
| `GET` | `/documents` | List & filter by `status`, `supplier`, `date_from`/`date_to`, `min_amount`/`max_amount`, pagination |
| `GET` | `/documents/{id}/status` | Current processing status, job attempts, last error, and event timeline |
| `GET` | `/documents/{id}/result` | Current versioned extraction, validation issues, page text, and correction log |
| `GET` | `/documents/{id}/file` | Inline stream/download of the original uploaded file |
| `PATCH` | `/documents/{id}/result` | Apply manual edits, create new extraction version, log corrections, re-validate |
| `POST` | `/documents/{id}/reprocess` | Re-queue a `failed` document (`409` otherwise) |
| `GET` | `/search` | Hybrid (`RRF`), `keyword` (`tsvector`), or `semantic` (`ChromaDB`) search with filters |

---

## 7. Testing

- Run full lint + backend + frontend test suite and regenerate [`reports/TEST_RESULTS.md`](reports/TEST_RESULTS.md):
  ```bash
  make lint
  make test
  ```
- Run specific backend test layers (`cd backend`):
  - Unit: `..\backend\.venv\Scripts\python.exe -m pytest tests/unit`
  - Integration: `..\backend\.venv\Scripts\python.exe -m pytest tests/integration`
  - API: `..\backend\.venv\Scripts\python.exe -m pytest tests/api`
  - Failure scenarios: `..\backend\.venv\Scripts\python.exe -m pytest tests/failure`
  - Live LLM (`GEMINI_API_KEY` required): `..\backend\.venv\Scripts\python.exe -m pytest -m live`
- Run frontend component & Playwright E2E smoke tests (`cd frontend`):
  - Vitest: `npm run test`
  - Playwright E2E (with Redis, API, Worker, and Next.js running): `npx playwright test`

### Latest Test Results (from [`reports/TEST_RESULTS.md`](reports/TEST_RESULTS.md))

| Layer | Passed | Failed | Skipped | Total | Duration (s) |
|---|---:|---:|---:|---:|---:|
| Backend (pytest) | 110 | 0 | 0 | 110 | 24.48 |
| Frontend (Vitest) | 5 | 0 | 0 | 5 | 0.54 |

- **Backend Overall Line Coverage:** `90.70%` (`ai/postprocess.py`: `95%`, `validation/*`: `95–97%`)
- **Playwright E2E Smoke:** `1 passed (25.5s)` covering upload → worker → review → correction → search against live services.

---

## 8. Evaluation Results

Run `make dataset && make eval` to reproduce [`eval/reports/eval_report.md`](eval/reports/eval_report.md), `eval/reports/eval_results.json`, and `eval/reports/per_document.csv`.

### Synthetic Dataset (`20` documents, `seed=42`, `gemini-3.5-flash-lite`)

Covers `pdf_digital`, `pdf_scanned`, `pdf_mixed`, `png`, `jpg` (blur/low-contrast/skew), `tiff` (multi-frame), `xlsx`, `xls`, and `csv` (`;` delimiter + `cp1252`), including intentional missing fields, wrong math, and duplicate uploads.

| Metric | Value |
|---|---:|
| Document Success Rate | 95.00% |
| Document Failure Rate | 5.00% |
| Needs-Review Rate | 20.00% |
| Overall Scalar Field Accuracy | 95.00% |
| Line-Item Precision / Recall / F1 | 95.00% / 95.00% / 95.00% |
| Hallucination Rate | 0.00% |
| Processing Time (Mean / p50 / p95) | 3.21s / 2.86s / 4.99s |

### Real Hand-Labeled SROIE Thermal Receipts (`2` documents, kept strictly separate)

| Metric | Value |
|---|---:|
| Document Success Rate | 100.00% |
| Document Failure Rate | 0.00% |
| Needs-Review Rate | 100.00% |
| Overall Scalar Field Accuracy | 50.00% |
| Line-Item F1 | 75.00% |
| Hallucination Rate | 0.00% |
| Processing Time (Mean / p50 / p95) | 4.07s / 4.07s / 4.35s |

**Honest Limitations:** On the synthetic benchmark, 19/20 documents succeeded with 8/8 scalar accuracy and 1.00 line-item F1, while 1 document (`inv_013_image_png_rotated_90`) hit a transient Gemini `503 UNAVAILABLE` error (`5.00%` failure in standalone eval script without Celery retry). On real-world dot-matrix thermal receipts (`sroie_sample_01`, `sroie_sample_02`), OCR degradation on faded merchant names, handwritten circled totals, and regional currency labels (`RM` vs `MYR`) lowered scalar accuracy to `50.00%`, while evidence verification prevented hallucinations (`0.00%`) and flagged both real receipts as `needs_review`.

---

## 9. Design Decisions

Full ADRs live in [`docs/DECISIONS.md`](docs/DECISIONS.md):

1. **FastAPI vs NestJS:** Chose FastAPI so OCR (`PyMuPDF`, `OpenCV`, `pytesseract`), spreadsheet parsing (`pandas`/`openpyxl`/`xlrd`), validation, and Gemini AI share one Python codebase and Pydantic contracts. Trade-off: separate TypeScript types on the frontend.
2. **Celery + Redis vs BullMQ:** Chose Celery + Redis for native Python worker integration and exception-typed retries with exponential backoff. Trade-off: requires `--pool=solo` on Windows dev.
3. **PostgreSQL (`tsvector`) + ChromaDB vs `pgvector`:** Chose PostgreSQL 18 for relational integrity + GIN `tsvector` FTS paired with persistent local ChromaDB for dense embeddings (per ADR-003, since `pgvector` is not bundled in local Windows PG 18). Trade-off: chunk writes synchronize across two stores and RRF runs in application code.
4. **Per-Page OCR Fallback:** Check text-layer density per page in `PyMuPDF` (`>= 30` non-whitespace chars) and rasterize only image/scanned pages at 300 DPI via Poppler. Trade-off: mixed PDFs keep crisp text on digital pages while avoiding full-doc OCR latency.
5. **Evidence Verification:** Every non-null scalar and line item is cross-checked against extracted source text (`rapidfuzz` + numeric/date format normalization) and nulled if untraceable. Trade-off: trades recall on severely garbled OCR tokens for zero silent hallucinations.
6. **Versioned Extractions:** `PATCH /documents/{id}/result` inserts a new `Extraction` version (`is_current=true`) and records per-field `Correction` rows rather than overwriting in place, preserving audit history.
7. **Hybrid Search with RRF:** Combines `ts_rank_cd` and ChromaDB cosine similarity via `sum(1 / (60 + rank))`, avoiding fragile score-scale normalization across lexical and dense rankers.

---

## 10. Known Limitations & Future Work

- **Docker verification on this host:** `backend/Dockerfile`, `frontend/Dockerfile`, and `docker-compose.yml` are provided for containerized deployment, though `docker compose up` was not executed locally because Docker is not installed on this Windows machine.
- **Currency symbol ambiguity & regional codes:** Non-ISO symbols like `RM` (MYR) or ambiguous `$` require regional context or currency-symbol normalization improvements.
- **Large 1000-page PDFs:** Currently processed sequentially inside a single Celery task; page-range chunked parallel map-reduce extraction would reduce latency for very large PDFs.
- **Cross-verification workflows:** Future work includes automated PDF-to-spreadsheet reconciliation rules across linked batch uploads.
