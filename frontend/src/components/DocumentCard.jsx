import { Link } from "react-router-dom";
import {
  BookOpen,
  FileText,
  Folder,
  MessageSquareText,
  Sparkles,
  Trash2,
} from "lucide-react";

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

  return (
    <article className="surface-card flex flex-col justify-between rounded-2xl p-5 transition-transform duration-200 hover:-translate-y-0.5">
      <div>
        <div className="mb-4 flex items-start justify-between gap-2">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
            <FileText className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="flex items-center gap-1.5">
            <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              {document.status}
            </span>
            {onDelete && (
              <button
                type="button"
                onClick={() => onDelete(document)}
                className="rounded-lg p-1.5 text-[var(--text-secondary)] transition-colors hover:bg-red-500/10 hover:text-red-600"
                aria-label={`Delete ${document.title}`}
              >
                <Trash2 className="h-4 w-4" aria-hidden="true" />
              </button>
            )}
          </div>
        </div>

        <h3 className="truncate text-base font-bold text-[var(--text-primary)]">
          {document.title}
        </h3>
        <p className="mt-1.5 line-clamp-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          {document.description}
        </p>

        <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
          <span className="rounded-md bg-[var(--bg-surface-muted)] px-2 py-1 font-medium">
            {document.pages} pages
          </span>
          <span className="rounded-md bg-[var(--bg-surface-muted)] px-2 py-1 font-medium">
            {document.size}
          </span>
          <span className="inline-flex items-center gap-1 rounded-md bg-[var(--bg-surface-muted)] px-2 py-1 font-medium">
            <Folder className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
            {document.collectionName}
          </span>
        </div>
      </div>

      <div className="mt-5 flex items-center gap-2 border-t border-[var(--border-subtle)] pt-4">
        <Link
          to={`/chat?doc=${document.id}`}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-[#164E3D] px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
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
