import { AlertCircle, BookOpenCheck, CheckCheck, Info } from "lucide-react";
import { CitationPill } from "./SourceCitation";

export default function ChatMessage({ message, onSelectCitation }) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div
          className={`max-w-[85%] rounded-2xl rounded-br-sm px-4 py-3 text-sm text-white shadow-sm ${
            message.isFailed ? "bg-[#164E3D]/80 ring-1 ring-red-400/70" : "bg-[#164E3D]"
          }`}
        >
          <p className="whitespace-pre-line leading-relaxed">{message.content}</p>
          <div className="mt-1.5 flex items-center justify-end gap-1 text-[11px] text-[#DCE9D9]/80">
            <span>{message.timestamp}</span>
            {message.isFailed ? (
              <span className="inline-flex items-center gap-0.5 text-red-200">
                <AlertCircle className="h-3 w-3" aria-hidden="true" />
                Not delivered
              </span>
            ) : (
              <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-3">
      <div
        className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${
          message.isError
            ? "bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300"
            : "bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]"
        }`}
      >
        {message.isError ? (
          <AlertCircle className="h-4 w-4" aria-hidden="true" />
        ) : (
          <BookOpenCheck className="h-4 w-4" aria-hidden="true" />
        )}
      </div>

      <div
        className={`surface-card max-w-[88%] rounded-2xl rounded-tl-sm px-4 py-3.5 text-sm ${
          message.isError
            ? "border-red-300 bg-red-50/70 dark:border-red-900/50 dark:bg-red-950/25"
            : ""
        }`}
      >
        {message.insufficientContext && !message.isError && (
          <div className="mb-2.5 flex items-center gap-1.5 rounded-lg border border-[#C99B62]/40 bg-[#C99B62]/10 px-2.5 py-1.5 text-xs font-medium text-[var(--text-primary)]">
            <Info className="h-3.5 w-3.5 shrink-0 text-[#C99B62]" aria-hidden="true" />
            <span>
              Insufficient context in selected documents to verify a complete answer.
            </span>
          </div>
        )}

        <p
          className={`whitespace-pre-line leading-relaxed ${
            message.isError
              ? "text-red-700 dark:text-red-300"
              : "text-[var(--text-primary)]"
          }`}
        >
          {message.content}
        </p>

        {Array.isArray(message.citations) && message.citations.length > 0 && (
          <div className="mt-3 border-t border-[var(--border-subtle)] pt-2.5">
            <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-secondary)]">
              Sources
            </p>
            <div className="flex flex-wrap gap-1.5">
              {message.citations.map((citation) => (
                <CitationPill
                  key={citation.id}
                  citation={citation}
                  onClick={() => onSelectCitation?.(citation)}
                />
              ))}
            </div>
          </div>
        )}

        <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-[var(--text-secondary)]">
          <span>{message.model ? `Model: ${message.model}` : ""}</span>
          <span>{message.timestamp}</span>
        </div>
      </div>
    </div>
  );
}
