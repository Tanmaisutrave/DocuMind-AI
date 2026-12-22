import { BookOpenCheck, CheckCheck } from "lucide-react";
import { CitationPill } from "./SourceCitation";

export default function ChatMessage({ message, onSelectCitation }) {
  const isUser = message.role === "user";

  if (isUser) {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-[#164E3D] px-4 py-3 text-sm text-white shadow-sm">
          <p className="whitespace-pre-line leading-relaxed">{message.content}</p>
          <div className="mt-1.5 flex items-center justify-end gap-1 text-[11px] text-[#DCE9D9]/80">
            <span>{message.timestamp}</span>
            <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex items-start gap-3">
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
        <BookOpenCheck className="h-4 w-4" aria-hidden="true" />
      </div>

      <div className="surface-card max-w-[88%] rounded-2xl rounded-tl-sm px-4 py-3.5 text-sm">
        <p className="whitespace-pre-line leading-relaxed text-[var(--text-primary)]">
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

        <p className="mt-2 text-right text-[11px] text-[var(--text-secondary)]">
          {message.timestamp}
        </p>
      </div>
    </div>
  );
}
