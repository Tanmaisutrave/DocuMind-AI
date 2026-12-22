import { useState } from "react";
import { Paperclip, Send } from "lucide-react";

export default function ChatInput({
  onSubmit,
  suggestedQuestions = [],
  disabled = false,
  placeholder = "Ask anything about your selected documents...",
}) {
  const [text, setText] = useState("");

  const handleSend = (event) => {
    event?.preventDefault();
    const trimmed = text.trim();
    if (!trimmed || disabled) return;
    onSubmit?.(trimmed);
    setText("");
  };

  const handleKeyDown = (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="space-y-2.5">
      {suggestedQuestions.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs font-medium text-[var(--text-secondary)]">
            Suggested:
          </span>
          {suggestedQuestions.map((question) => (
            <button
              key={question}
              type="button"
              onClick={() => setText(question)}
              className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs font-medium text-[var(--text-primary)] transition-colors hover:border-[#164E3D]/40 hover:bg-[var(--bg-sage)]/50"
            >
              {question}
            </button>
          ))}
        </div>
      )}

      <form
        onSubmit={handleSend}
        className="flex items-end gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2 shadow-xs focus-within:border-[#164E3D]/50"
      >
        <button
          type="button"
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-muted)] hover:text-[var(--text-primary)]"
          aria-label="Select document context"
          title="Document context selector"
        >
          <Paperclip className="h-4 w-4" aria-hidden="true" />
        </button>

        <textarea
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder={placeholder}
          aria-label="Ask a question about your documents"
          className="max-h-32 min-h-[36px] flex-1 resize-none bg-transparent py-1.5 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)] focus:outline-none"
        />

        <button
          type="submit"
          disabled={!text.trim() || disabled}
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#164E3D] text-white transition-all hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-45"
          aria-label="Send question"
        >
          <Send className="h-4 w-4" aria-hidden="true" />
        </button>
      </form>
    </div>
  );
}
