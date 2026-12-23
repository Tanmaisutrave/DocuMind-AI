import { ArrowRight, BookOpen, FileText } from "lucide-react";

export function CitationPill({ citation, active = false, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={
        citation.documentTitle
          ? `${citation.documentTitle} — Page ${citation.page}`
          : `Page ${citation.page}`
      }
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold transition-all ${
        active
          ? "border-[#164E3D] bg-[#164E3D] text-white"
          : "border-[#164E3D]/25 bg-[var(--bg-sage)]/60 text-[#164E3D] hover:bg-[var(--bg-sage)] dark:border-[#DCE9D9]/25 dark:text-[#DCE9D9]"
      }`}
    >
      <FileText className="h-3 w-3" aria-hidden="true" />
      <span>Page {citation.page}</span>
    </button>
  );
}

export default function SourceCitation({
  citation,
  isActive = false,
  onViewInPdf,
}) {
  return (
    <div
      className={`rounded-xl border p-3.5 transition-all ${
        isActive
          ? "border-[#164E3D] bg-[var(--bg-sage)]/45 shadow-xs"
          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[#164E3D]/35"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
          <div>
            <p className="text-xs font-bold text-[var(--text-primary)]">
              Page {citation.page}
            </p>
            {citation.documentTitle && (
              <p className="max-w-[170px] truncate text-[11px] text-[var(--text-secondary)]">
                {citation.documentTitle}
              </p>
            )}
          </div>
        </div>

        {onViewInPdf && (
          <button
            type="button"
            onClick={() => onViewInPdf(citation)}
            className="inline-flex items-center gap-1 rounded-full bg-[#164E3D] px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-[#113D30]"
          >
            View
            <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </button>
        )}
      </div>

      <p className="mt-2.5 line-clamp-3 text-xs leading-relaxed text-[var(--text-secondary)]">
        &ldquo;{citation.snippet}&rdquo;
      </p>
    </div>
  );
}
