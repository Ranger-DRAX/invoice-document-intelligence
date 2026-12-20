"use client";

import Link from "next/link";
import { useState } from "react";

import { StatusBadge } from "@/components/StatusBadge";
import { searchInvoices } from "@/lib/api";
import type { SearchHitItem, SearchMode } from "@/lib/types";

export function SearchPanel() {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<SearchHitItem[] | null>(null);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await searchInvoices({
        q: query,
        mode,
        status: statusFilter || undefined,
      });
      setResults(res.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Search Invoices</h1>
        <p className="mt-1 text-sm text-slate-600">
          Combine PostgreSQL full-text search and ChromaDB semantic similarity via Reciprocal Rank
          Fusion.
        </p>
      </div>

      <form
        onSubmit={handleSearch}
        className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <input
          type="search"
          aria-label="Search query"
          placeholder="Search suppliers, items, invoice numbers, or concepts..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="min-w-[260px] flex-1 rounded-lg border border-slate-300 px-3.5 py-2 text-sm"
        />

        <select
          aria-label="Search mode"
          value={mode}
          onChange={(e) => setMode(e.target.value as SearchMode)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="hybrid">Hybrid (RRF)</option>
          <option value="keyword">Keyword (FTS)</option>
          <option value="semantic">Semantic (ChromaDB)</option>
        </select>

        <select
          aria-label="Filter status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="">All statuses</option>
          <option value="completed">Completed</option>
          <option value="needs_review">Needs Review</option>
        </select>

        <button
          type="submit"
          disabled={loading}
          className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {error}
        </div>
      )}

      {results === null ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Enter a query above to search indexed invoice content.
        </div>
      ) : results.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          No matching invoices found for &ldquo;{query}&rdquo;.
        </div>
      ) : (
        <ul className="space-y-3">
          {results.map((hit) => (
            <li
              key={hit.document_id}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-3">
                  <Link
                    href={`/documents/${hit.document_id}`}
                    className="font-semibold text-indigo-700 hover:underline"
                  >
                    {hit.filename}
                  </Link>
                  <StatusBadge status={hit.status} />
                  {hit.matched_by.map((m) => (
                    <span
                      key={m}
                      className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600"
                    >
                      {m}
                    </span>
                  ))}
                </div>
                <span className="font-mono text-xs text-slate-500">
                  score {hit.score.toFixed(4)}
                </span>
              </div>

              <div className="mt-1 text-xs text-slate-600">
                {hit.supplier_name || "Unknown supplier"} · {hit.invoice_number || "No #"} ·{" "}
                {hit.total_amount ? `${hit.total_amount} ${hit.currency || ""}` : "No total"}
              </div>
              <p className="mt-2 rounded bg-slate-50 p-2.5 text-xs text-slate-700">
                {hit.snippet}
              </p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
