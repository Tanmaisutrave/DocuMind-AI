import { Link } from "react-router-dom";
import {
  BookOpen,
  FileText,
  Folder,
  MessageSquareText,
  Sparkles,
  Trash2,
} from "lucide-react";

export function PdfThumbnail({ document }) {
  return (
    <div className="relative flex h-32 w-full flex-col justify-between overflow-hidden rounded-xl border border-[var(--border-subtle)] bg-gradient-to-br from-[#DCE9D9]/70 via-[#F7F5EC] to-[#FFFFFF] p-3.5 dark:from-[#213A2E] dark:via-[#172820] dark:to-[#15241D]">
      <div className="flex items-center justify-between">
        <span className="rounded-md bg-[#164E3D] px-2 py-0.5 text-[10px] font-bold tracking-wider text-white uppercase">
          PDF
        </span>
        <span className="rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
          {document.isIndexed ? "Indexed" : document.embeddingStatus || "Extracted"}
        </span>
      </div>

      <div className="space-y-1.5">
        <p className="font-editorial line-clamp-1 text-base text-[var(--text-primary)]">
          {document.title.replace(/\.pdf$/i, "")}
        </p>
        <div className="space-y-1 opacity-45">
          <div className="h-1 w-4/5 rounded-full bg-[#164E3D]/35 dark:bg-[#DCE9D9]/35" />
          <div className="h-1 w-3/5 rounded-full bg-[#164E3D]/25 dark:bg-[#DCE9D9]/25" />
        </div>
      </div>

      <div className="flex items-center justify-between text-[10px] font-semibold text-[#C99B62]">
        <span>{document.collectionName}</span>
        <span>{document.size}</span>
      </div>
    </div>
  );
}

export default function DocumentCard({
  document,
  variant = "grid",
  onDelete,
}) {
  if (variant === "compact") {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3 transition-all hover:border-[#164E3D]/35 hover:bg-[var(--bg-surface)]">
        <div className="flex min-w-0 items-center gap-3.5">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
            <FileText className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <Link
              to={`/chat?doc=${document.id}`}
              className="block truncate text-sm font-semibold text-[var(--text-primary)] hover:text-[#164E3D] dark:hover:text-[#DCE9D9]"
            >
              {document.title}
            </Link>
            <p className="text-xs text-[var(--text-secondary)]">
              Uploaded {document.uploadedAt} · {document.collectionName}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="rounded-full bg-[var(--bg-sage)] px-3 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
            {document.pages} pages
          </span>
          <Link
            to={`/viewer?doc=${document.id}`}
            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
          >
            View
          </Link>
        </div>
      </div>
    );
  }

  if (variant === "list") {
    return (
      <article className="surface-card flex flex-col justify-between gap-4 rounded-2xl p-4 transition-all hover:border-[#164E3D]/35 sm:flex-row sm:items-center">
        <div className="flex min-w-0 items-center gap-4">
          <div className="flex h-14 w-12 shrink-0 flex-col items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
            <FileText className="h-5 w-5" aria-hidden="true" />
            <span className="mt-0.5 text-[9px] font-bold uppercase">PDF</span>
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="truncate text-sm font-bold text-[var(--text-primary)] sm:text-base">
                {document.title}
              </h3>
              <span className="rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                {document.status}
              </span>
            </div>
            <p className="mt-0.5 line-clamp-1 text-xs text-[var(--text-secondary)]">
              {document.description}
            </p>
            <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[11px] text-[var(--text-secondary)]">
              <span>{document.pages} pages</span>
              <span>Uploaded {document.uploadedAt}</span>
              <span className="inline-flex items-center gap-1 font-medium text-[#C99B62]">
                <Folder className="h-3 w-3" aria-hidden="true" />
                {document.collectionName}
              </span>
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-2">
          <Link
            to={`/chat?doc=${document.id}`}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
          >
            <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
            Ask AI
          </Link>
          <Link
            to={`/viewer?doc=${document.id}`}
            className="inline-flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] px-3 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)]"
          >
            <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
            Read
          </Link>
          <Link
            to={`/summaries?doc=${document.id}`}
            className="inline-flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] px-3 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)]"
          >
            <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
            Summary
          </Link>
          {onDelete && (
            <button
              type="button"
              onClick={() => onDelete(document)}
              className="rounded-xl border border-[var(--border-subtle)] p-2 text-[var(--text-secondary)] hover:bg-red-500/10 hover:text-red-600"
              aria-label={`Delete ${document.title}`}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>
      </article>
    );
  }

  return (
    <article className="surface-card flex flex-col justify-between rounded-2xl p-4 transition-all duration-200 hover:-translate-y-0.5">
      <div>
        <PdfThumbnail document={document} />

        <div className="mt-4 flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="truncate text-base font-bold text-[var(--text-primary)]">
              {document.title}
            </h3>
            <p className="mt-0.5 text-xs text-[var(--text-secondary)]">
              {document.pages} pages · Uploaded {document.uploadedAt}
            </p>
          </div>

          {onDelete && (
            <button
              type="button"
              onClick={() => onDelete(document)}
              className="shrink-0 rounded-lg p-1.5 text-[var(--text-secondary)] transition-colors hover:bg-red-500/10 hover:text-red-600"
              aria-label={`Delete ${document.title}`}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>

        <p className="mt-2 line-clamp-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          {document.description}
        </p>
      </div>

      <div className="mt-4 flex items-center gap-2 border-t border-[var(--border-subtle)] pt-3.5">
        <Link
          to={`/chat?doc=${document.id}`}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-full bg-[#164E3D] px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
        >
          <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
          Ask AI
        </Link>
        <Link
          to={`/viewer?doc=${document.id}`}
          className="inline-flex items-center justify-center gap-1 rounded-xl border border-[var(--border-subtle)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
          aria-label={`Open ${document.title} in PDF viewer`}
        >
          <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
          Read
        </Link>
        <Link
          to={`/summaries?doc=${document.id}`}
          className="inline-flex items-center justify-center gap-1 rounded-xl border border-[var(--border-subtle)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
          aria-label={`View summary for ${document.title}`}
        >
          <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
          Summary
        </Link>
      </div>
    </article>
  );
}
