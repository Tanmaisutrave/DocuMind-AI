import { Loader2 } from "lucide-react";

export default function LoadingIndicator({
  label = "Loading workspace...",
  variant = "inline",
}) {
  if (variant === "skeleton") {
    return (
      <div className="space-y-3" aria-busy="true" aria-label={label}>
        <div className="h-5 w-1/3 animate-pulse rounded-lg bg-[var(--bg-surface-muted)]" />
        <div className="h-24 w-full animate-pulse rounded-2xl bg-[var(--bg-surface-muted)]" />
        <div className="h-24 w-full animate-pulse rounded-2xl bg-[var(--bg-surface-muted)]" />
      </div>
    );
  }

  return (
    <div
      className={`flex items-center justify-center gap-2.5 text-sm font-medium text-[var(--text-secondary)] ${
        variant === "page" ? "min-h-[260px]" : "py-4"
      }`}
      role="status"
      aria-live="polite"
    >
      <Loader2
        className="h-5 w-5 animate-spin text-[#164E3D] dark:text-[#C99B62]"
        aria-hidden="true"
      />
      <span>{label}</span>
    </div>
  );
}
