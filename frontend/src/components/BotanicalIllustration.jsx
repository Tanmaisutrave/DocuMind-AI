import { Sparkles, FileText, Cpu } from "lucide-react";

/**
 * Subtle botanical leaf corner accent matching the WELLORA-inspired DocuSense AI identity.
 */
export function BotanicalLeaves({ className = "" }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 140 110"
      fill="none"
      className={className}
    >
      <path
        d="M128 96C95 92 67 74 52 45C84 48 111 66 128 96Z"
        fill="currentColor"
        opacity="0.22"
      />
      <path
        d="M108 106C82 96 63 72 58 40C84 52 101 76 108 106Z"
        fill="currentColor"
        opacity="0.16"
      />
      <path
        d="M132 68C108 66 86 52 74 30C98 32 119 46 132 68Z"
        fill="currentColor"
        opacity="0.14"
      />
    </svg>
  );
}

/**
 * Custom AI document illustration for the Landing Page hero, matching the reference concept:
 * stacked PDF sheets, botanical leaves, an emerald AI processor core, and warm gold orbit ring.
 */
export function HeroDocumentIllustration() {
  return (
    <div className="relative mx-auto flex max-w-lg items-center justify-center py-6">
      {/* Soft sage organic backdrop */}
      <div
        aria-hidden="true"
        className="absolute inset-4 rounded-[2.5rem] bg-[var(--bg-sage)]/75 blur-[1px]"
      />

      {/* Botanical corner silhouettes */}
      <BotanicalLeaves className="pointer-events-none absolute -top-2 right-2 h-28 w-36 text-[#164E3D] dark:text-[#DCE9D9]" />
      <BotanicalLeaves className="pointer-events-none absolute -bottom-2 left-2 h-28 w-36 rotate-180 text-[#164E3D] dark:text-[#DCE9D9]" />

      <div className="relative z-10 w-full max-w-md px-4">
        {/* Back document sheet */}
        <div
          aria-hidden="true"
          className="surface-card absolute top-3 right-8 left-12 h-56 -rotate-6 rounded-2xl opacity-75"
        />

        {/* Main document sheet */}
        <div className="surface-card relative rounded-3xl p-6 sm:p-7">
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-4">
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#164E3D] text-white">
                <FileText className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <p className="text-sm font-bold text-[var(--text-primary)]">
                  Research Knowledge.pdf
                </p>
                <p className="text-xs text-[var(--text-secondary)]">
                  248 pages · Indexed by FAISS
                </p>
              </div>
            </div>

            <span className="inline-flex items-center gap-1 rounded-full bg-[var(--bg-sage)] px-2.5 py-1 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              <Sparkles className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
              Cited
            </span>
          </div>

          {/* Stylized document lines */}
          <div className="mt-5 space-y-2.5">
            <div className="h-2.5 w-3/4 rounded-full bg-[var(--bg-sage)]" />
            <div className="h-2.5 w-full rounded-full bg-[var(--bg-surface-muted)]" />
            <div className="h-2.5 w-5/6 rounded-full bg-[var(--bg-surface-muted)]" />
            <div className="h-2.5 w-2/3 rounded-full bg-[var(--bg-surface-muted)]" />
          </div>

          {/* Grounded insight preview */}
          <div className="mt-5 rounded-2xl border border-[#C99B62]/35 bg-[#F7F5EC]/80 p-3.5 dark:bg-[#1B2E25]">
            <p className="text-[11px] font-bold uppercase tracking-wider text-[#C99B62]">
              Verified Answer
            </p>
            <p className="mt-1 text-xs leading-relaxed text-[var(--text-primary)]">
              Automated feature extraction improved benchmark accuracy by 15% across large datasets.
            </p>
            <div className="mt-2.5 flex gap-1.5">
              <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] shadow-2xs dark:bg-[#15241D] dark:text-[#DCE9D9]">
                Page 3
              </span>
              <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] shadow-2xs dark:bg-[#15241D] dark:text-[#DCE9D9]">
                Page 7
              </span>
            </div>
          </div>

          {/* Floating AI Core Chip inspired by reference illustration */}
          <div className="absolute -right-4 -bottom-5 flex items-center gap-2 rounded-2xl border-2 border-[#C99B62]/60 bg-[#164E3D] px-4 py-3 text-white shadow-lg">
            <Cpu className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
            <div className="leading-tight">
              <p className="text-xs font-bold tracking-wide">AI Engine</p>
              <p className="text-[10px] text-[#DCE9D9]">Gemini + FAISS</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
