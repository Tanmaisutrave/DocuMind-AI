import { FileSearch } from "lucide-react";

export default function EmptyState({
  icon: Icon = FileSearch,
  title = "Nothing here yet",
  description = "Upload a PDF document or adjust your active filters.",
  actionLabel,
  onAction,
}) {
  return (
    <div className="surface-card flex flex-col items-center justify-center rounded-2xl px-6 py-12 text-center">
      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
        <Icon className="h-7 w-7" aria-hidden="true" />
      </div>
      <h3 className="text-base font-bold text-[var(--text-primary)]">{title}</h3>
      <p className="mt-1.5 max-w-sm text-sm text-[var(--text-secondary)]">
        {description}
      </p>
      {actionLabel && onAction && (
        <button
          type="button"
          onClick={onAction}
          className="mt-5 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}
