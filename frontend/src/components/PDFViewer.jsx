import { useEffect, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  FileText,
  Maximize2,
  Minimize2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import EmptyState from "./EmptyState";
import { documentsApi } from "../api/endpoints";

export default function PDFViewer({
  document,
  currentPage = 1,
  onPageChange,
  highlightedSnippet = "",
}) {
  const [zoom, setZoom] = useState(100);
  const [expanded, setExpanded] = useState(false);

  const pages = document?.samplePages || [];
  const totalPages = document?.pages || 1;
  const activePageObj =
    pages.find((p) => p.page === currentPage) ||
    pages[0] || {
      page: currentPage,
      heading: document?.title || "Document Preview",
      body: "Page content preview will render from the uploaded PDF stream once backend storage is connected.",
    };

  useEffect(() => {
    setZoom(100);
  }, [document?.id]);

  if (!document) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          icon={FileText}
          title="No PDF selected"
          description="Choose a document from your library or workspace sidebar to inspect pages and jump to citations."
        />
      </div>
    );
  }

  const goToPage = (nextPage) => {
    const clamped = Math.max(1, Math.min(totalPages, nextPage));
    onPageChange?.(clamped);
  };

  return (
    <div
      className={`surface-card flex h-full flex-col overflow-hidden rounded-2xl ${
        expanded ? "fixed inset-4 z-50" : ""
      }`}
    >
      {/* Top dark forest PDF toolbar matching concept design */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-[#164E3D] px-4 py-2.5 text-white">
        <div className="flex min-w-0 items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-[#DCE9D9]" aria-hidden="true" />
          <span className="truncate text-xs font-semibold sm:text-sm">
            {document.title}
          </span>
        </div>

        <div className="flex items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => goToPage(currentPage - 1)}
            disabled={currentPage <= 1}
            className="rounded-lg p-1 hover:bg-white/15 disabled:opacity-40"
            aria-label="Previous page"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="rounded-md bg-white/15 px-2.5 py-1 font-medium tabular-nums">
            {currentPage} / {totalPages}
          </span>
          <button
            type="button"
            onClick={() => goToPage(currentPage + 1)}
            disabled={currentPage >= totalPages}
            className="rounded-lg p-1 hover:bg-white/15 disabled:opacity-40"
            aria-label="Next page"
          >
            <ChevronRight className="h-4 w-4" />
          </button>

          <span className="mx-1 h-4 w-px bg-white/20" aria-hidden="true" />

          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(70, z - 15))}
            className="rounded-lg p-1 hover:bg-white/15"
            aria-label="Zoom out"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="min-w-[44px] text-center font-medium tabular-nums">
            {zoom}%
          </span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(160, z + 15))}
            className="rounded-lg p-1 hover:bg-white/15"
            aria-label="Zoom in"
          >
            <ZoomIn className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => setExpanded((prev) => !prev)}
            className="ml-1 rounded-lg p-1 hover:bg-white/15"
            aria-label={expanded ? "Exit expanded PDF view" : "Expand PDF view"}
          >
            {expanded ? (
              <Minimize2 className="h-4 w-4" />
            ) : (
              <Maximize2 className="h-4 w-4" />
            )}
          </button>
        </div>
      </div>

      {/* Viewer body: Thumbnail strip + Main page canvas */}
      <div className="flex min-h-0 flex-1 bg-[var(--bg-surface-muted)]">
        {/* Thumbnail strip */}
        <div className="hidden w-24 shrink-0 space-y-2.5 overflow-y-auto border-r border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 sm:block">
          {(pages.length > 0 ? pages : [{ page: 1, heading: "Page 1" }]).map(
            (item) => {
              const isSelected = item.page === currentPage;
              return (
                <button
                  key={item.page}
                  type="button"
                  onClick={() => goToPage(item.page)}
                  className={`flex w-full flex-col items-center gap-1 rounded-lg border p-1.5 text-left transition-all ${
                    isSelected
                      ? "border-[#164E3D] bg-[var(--bg-sage)]/55 ring-1 ring-[#164E3D]"
                      : "border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:border-[#164E3D]/40"
                  }`}
                >
                  <div className="flex h-16 w-full flex-col justify-between rounded bg-white p-1.5 text-[7px] text-[#26352E] shadow-2xs dark:bg-[#1B2B23] dark:text-[#DCE9D9]">
                    <span className="line-clamp-2 font-semibold">
                      {item.heading}
                    </span>
                    <div className="space-y-1 opacity-40">
                      <div className="h-0.5 w-full bg-current" />
                      <div className="h-0.5 w-4/5 bg-current" />
                      <div className="h-0.5 w-3/5 bg-current" />
                    </div>
                  </div>
                  <span className="text-[11px] font-semibold text-[var(--text-secondary)]">
                    p. {item.page}
                  </span>
                </button>
              );
            }
          )}
        </div>

        {/* Rendered PDF page surface */}
        <div className="flex-1 overflow-auto p-4 sm:p-6">
          <div
            style={{
              transform: `scale(${zoom / 100})`,
              transformOrigin: "top center",
            }}
            className="mx-auto max-w-xl rounded-xl border border-[var(--border-subtle)] bg-white p-6 text-[#26352E] shadow-md transition-transform duration-150 sm:p-8 dark:bg-[#192821] dark:text-[#F4F1E6]"
          >
            <div className="mb-6 flex items-center justify-between border-b border-[#E4E0CF] pb-3 text-xs text-[#586B61] dark:border-[#284236] dark:text-[#AFC1B8]">
              <span className="font-semibold">{document.title}</span>
              <span>Page {currentPage}</span>
            </div>

            <div className="rounded-xl bg-gradient-to-br from-[#DCE9D9]/65 to-[#F7F5EC] p-5 dark:from-[#223B30] dark:to-[#16261F]">
              <p className="text-xs font-semibold uppercase tracking-wider text-[#164E3D] dark:text-[#C99B62]">
                {document.isLive ? "Extracted Page Content" : "Document Preview"}
              </p>
              <h3 className="font-editorial mt-1 text-2xl font-normal tracking-tight sm:text-3xl">
                {activePageObj.heading}
              </h3>
            </div>

            <div className="mt-6 space-y-4 text-sm leading-relaxed">
              <p className="whitespace-pre-line">{activePageObj.body}</p>

              {highlightedSnippet && (
                <div className="rounded-xl border-l-4 border-[#C99B62] bg-[#DCE9D9]/45 px-4 py-3 text-xs leading-relaxed dark:bg-[#223B30]/75">
                  <span className="mb-1 block font-bold text-[#164E3D] dark:text-[#D5A86E]">
                    Cited Passage Match (Page {currentPage})
                  </span>
                  {highlightedSnippet}
                </div>
              )}

              {document.isLive ? (
                <div className="pt-2">
                  <a
                    href={documentsApi.fileUrl(document.id)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
                  >
                    Open Original PDF File ↗
                  </a>
                </div>
              ) : (
                <p className="text-xs text-[#586B61] dark:text-[#AFC1B8]">
                  Demo preview document. Upload a real PDF to inspect extracted pages and original file streaming.
                </p>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
