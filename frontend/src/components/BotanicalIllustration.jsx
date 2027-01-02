import {
  CheckCircle2,
  Cpu,
  FileText,
  FolderKanban,
  Lightbulb,
  Search,
  Sparkles,
} from "lucide-react";
import { motion, useReducedMotion } from "framer-motion";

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

/**
 * Interactive SaaS product visualization for the Login Page hero (Left Section):
 * search bar, floating PDF previews, AI processing indicator, summary card,
 * insight notification, connected knowledge graph lines, and subtle botanical accents.
 */
export function LoginHeroIllustration() {
  const prefersReducedMotion = useReducedMotion();

  const floatPrimary = prefersReducedMotion
    ? {}
    : {
        y: [0, -5, 0],
        transition: { duration: 5.5, repeat: Infinity, ease: "easeInOut" },
      };

  const floatSecondary = prefersReducedMotion
    ? {}
    : {
        y: [0, 4, 0],
        transition: { duration: 6.2, repeat: Infinity, ease: "easeInOut", delay: 0.4 },
      };

  return (
    <div
      role="img"
      aria-label="DocuSense AI document intelligence workflow showing semantic search, PDF page citations, smart summary, and key insight extraction"
      className="sage-card relative overflow-hidden rounded-3xl p-4 md:p-4 lg:p-5"
    >
      {/* Subtle botanical framing (simplified on mobile) */}
      <BotanicalLeaves className="pointer-events-none absolute -top-3 -left-3 hidden h-28 w-36 rotate-180 text-[#164E3D]/35 sm:block dark:text-[#DCE9D9]/20" />
      <BotanicalLeaves className="pointer-events-none absolute -right-3 -bottom-4 h-28 w-36 text-[#164E3D]/45 sm:h-36 sm:w-44 sm:text-[#164E3D]/55 dark:text-[#DCE9D9]/25 dark:sm:text-[#DCE9D9]/30" />

      {/* Connected knowledge nodes SVG backdrop (hidden on mobile to reduce visual clutter) */}
      <svg
        aria-hidden="true"
        viewBox="0 0 600 260"
        fill="none"
        className="pointer-events-none absolute inset-0 hidden h-full w-full opacity-55 lg:block dark:opacity-35"
        preserveAspectRatio="none"
      >
        <path
          d="M175 132 C 250 132, 260 95, 325 95"
          stroke="#164E3D"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
        <path
          d="M195 162 C 265 162, 275 190, 345 190"
          stroke="#C99B62"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
        <circle cx="175" cy="132" r="3.5" fill="#164E3D" />
        <circle cx="325" cy="95" r="3.5" fill="#C99B62" />
        <circle cx="345" cy="190" r="3.5" fill="#164E3D" />
      </svg>

      <div className="relative z-10 space-y-3.5">
        {/* Top Search & AI Processing Bar */}
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/92 px-3.5 py-2.5 shadow-2xs"
        >
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
              <Search className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="truncate text-xs font-medium text-[var(--text-primary)]">
              &ldquo;Summarize benchmark findings &amp; cite pages&rdquo;
            </span>
          </div>

          <div className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#164E3D] px-2.5 py-1 text-[11px] font-semibold text-white">
            <span
              className="h-1.5 w-1.5 rounded-full bg-[#C99B62]"
              aria-hidden="true"
            />
            <Cpu className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
            <span>AI Indexing · Ready</span>
          </div>
        </motion.div>

        {/* Main Layered Product Visualization */}
        <div className="grid grid-cols-1 items-center gap-3.5 sm:grid-cols-12 md:grid-cols-1 lg:grid-cols-12">
          {/* Floating PDF Document Stack (7 cols on sm/lg+) */}
          <div className="relative pt-1 sm:col-span-7 sm:pt-2 md:col-span-1 lg:col-span-7">
            {/* Background secondary PDF sheet (hidden on mobile for clarity) */}
            <div
              aria-hidden="true"
              className="surface-card absolute top-0 right-3 left-4 hidden h-24 -rotate-2 rounded-2xl opacity-75 sm:block"
            />

            <motion.div
              animate={floatPrimary}
              whileHover={prefersReducedMotion ? undefined : { y: -3 }}
              className="surface-card relative rounded-2xl p-4"
            >
              <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#164E3D] text-[#F7F5EC]">
                    <FileText className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-xs font-bold text-[var(--text-primary)]">
                      Annual_Intelligence.pdf
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      148 pages · FAISS vectors
                    </p>
                  </div>
                </div>
                <span className="shrink-0 rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                  Grounded
                </span>
              </div>

              {/* Stylized Document Preview Text Lines */}
              <div className="mt-3 space-y-2">
                <div className="h-2 w-4/5 rounded-full bg-[var(--bg-sage)]" />
                <div className="h-2 w-full rounded-full bg-[var(--bg-surface-muted)]" />
                <div className="flex items-center gap-1.5">
                  <div className="h-2 w-2/3 rounded-full bg-[#C99B62]/45" />
                  <span className="rounded bg-[#C99B62]/20 px-1.5 py-0.5 text-[9px] font-bold text-[#164E3D] dark:text-[#D5A86E]">
                    Match
                  </span>
                </div>
                <div className="h-2 w-3/4 rounded-full bg-[var(--bg-surface-muted)]" />
              </div>

              {/* Page citation pills */}
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex items-center gap-1.5">
                  <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                    Page 4
                  </span>
                  <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                    Page 12
                  </span>
                </div>
                <span className="text-[10px] font-semibold text-[#8A602B] dark:text-[#D5A86E]">
                  2 Citations Verified
                </span>
              </div>
            </motion.div>
          </div>

          {/* Right Intelligence Stack: Summary Preview + Insight Notification */}
          <div className="space-y-3 sm:col-span-5 md:col-span-1 lg:col-span-5">
            {/* Summary Preview Card */}
            <motion.div
              animate={floatSecondary}
              whileHover={prefersReducedMotion ? undefined : { y: -2 }}
              className="surface-card rounded-2xl p-3.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-bold text-[#164E3D] dark:text-[#DCE9D9]">
                  <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                  Smart Summary
                </span>
                <span className="text-[10px] font-semibold text-[#8A602B] dark:text-[#D5A86E]">
                  Executive
                </span>
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--text-secondary)]">
                Retrieval precision improved by{" "}
                <span className="font-semibold text-[var(--text-primary)]">24%</span>{" "}
                across multi-chapter research reports.
              </p>
            </motion.div>

            {/* Insight Notification Card */}
            <motion.div
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.45, delay: 0.12 }}
              whileHover={prefersReducedMotion ? undefined : { y: -2 }}
              className="rounded-2xl border border-[#C99B62]/45 bg-[#164E3D] p-3 text-white shadow-sm dark:bg-[#0B261E]"
            >
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/12 text-[#C99B62]">
                  <Lightbulb className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <p className="text-[11px] font-bold">Key Insight Ready</p>
                    <CheckCircle2 className="h-3 w-3 text-[#DCE9D9]" aria-hidden="true" />
                  </div>
                  <p className="mt-0.5 text-[10px] leading-snug text-[#DCE9D9]/90">
                    4 topics &amp; 6 verified findings linked to Page 12.
                  </p>
                </div>
              </div>
            </motion.div>
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Botanical SaaS product illustration for the Register Page hero (Left Section):
 * subtle sage-ivory gradient backdrop, floating PDF cards, collection workspace card,
 * AI summary/citation preview, connected knowledge lines, and botanical leaf accents.
 */
export function RegisterHeroIllustration() {
  const prefersReducedMotion = useReducedMotion();

  const floatPrimary = prefersReducedMotion
    ? {}
    : {
        y: [0, -5, 0],
        transition: { duration: 5.8, repeat: Infinity, ease: "easeInOut" },
      };

  const floatSecondary = prefersReducedMotion
    ? {}
    : {
        y: [0, 4, 0],
        transition: { duration: 6.4, repeat: Infinity, ease: "easeInOut", delay: 0.35 },
      };

  return (
    <div
      role="img"
      aria-label="DocuSense AI workspace preview showing uploaded PDFs, organized collections, AI summaries, and page-verified citations"
      className="relative overflow-hidden rounded-3xl border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--bg-sage)]/85 via-[var(--bg-surface)]/75 to-[#C99B62]/15 p-4 shadow-[var(--shadow-card)] md:p-4 lg:p-5 dark:from-[#213A2E]/90 dark:via-[#15241D]/90 dark:to-[#1B2E25]/85"
    >
      {/* Subtle botanical corner framing */}
      <BotanicalLeaves className="pointer-events-none absolute -top-3 -right-3 hidden h-28 w-36 text-[#164E3D]/35 sm:block dark:text-[#DCE9D9]/20" />
      <BotanicalLeaves className="pointer-events-none absolute -bottom-4 -left-3 h-28 w-36 rotate-180 text-[#164E3D]/45 sm:h-36 sm:w-44 dark:text-[#DCE9D9]/25" />

      {/* Subtle connected workflow curves (desktop) */}
      <svg
        aria-hidden="true"
        viewBox="0 0 600 250"
        fill="none"
        className="pointer-events-none absolute inset-0 hidden h-full w-full opacity-50 lg:block dark:opacity-35"
        preserveAspectRatio="none"
      >
        <path
          d="M190 120 C 260 120, 270 82, 340 82"
          stroke="#164E3D"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
        <path
          d="M190 158 C 260 158, 275 188, 345 188"
          stroke="#C99B62"
          strokeWidth="1.5"
          strokeDasharray="4 4"
        />
        <circle cx="190" cy="120" r="3.5" fill="#164E3D" />
        <circle cx="340" cy="82" r="3.5" fill="#C99B62" />
        <circle cx="345" cy="188" r="3.5" fill="#164E3D" />
      </svg>

      <div className="relative z-10 space-y-3.5">
        {/* Top Workspace Header */}
        <motion.div
          initial={prefersReducedMotion ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/92 px-3.5 py-2.5 shadow-2xs"
        >
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
              <FolderKanban className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <span className="truncate text-xs font-semibold text-[var(--text-primary)]">
              Personal Research Workspace
            </span>
          </div>

          <div className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[#164E3D] px-2.5 py-1 text-[11px] font-semibold text-white">
            <Cpu className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
            <span>Gemini · FAISS Ready</span>
          </div>
        </motion.div>

        {/* Floating Document & AI Cards */}
        <div className="grid grid-cols-1 items-center gap-3.5 sm:grid-cols-12 md:grid-cols-1 lg:grid-cols-12">
          {/* Primary Floating Document Card */}
          <div className="relative pt-1 sm:col-span-7 sm:pt-2 md:col-span-1 lg:col-span-7">
            <div
              aria-hidden="true"
              className="surface-card absolute top-0 right-3 left-4 hidden h-24 rotate-2 rounded-2xl opacity-75 sm:block"
            />

            <motion.div
              animate={floatPrimary}
              whileHover={prefersReducedMotion ? undefined : { y: -3 }}
              className="surface-card relative rounded-2xl p-4"
            >
              <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-2.5">
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#164E3D] text-[#F7F5EC]">
                    <FileText className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-xs font-bold text-[var(--text-primary)]">
                      Quarterly_Research.pdf
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      86 pages · Indexed &amp; searchable
                    </p>
                  </div>
                </div>
                <span className="shrink-0 rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                  Cited
                </span>
              </div>

              <div className="mt-3 space-y-2">
                <div className="h-2 w-3/4 rounded-full bg-[var(--bg-sage)]" />
                <div className="h-2 w-full rounded-full bg-[var(--bg-surface-muted)]" />
                <div className="flex items-center gap-1.5">
                  <div className="h-2 w-3/5 rounded-full bg-[#C99B62]/45" />
                  <span className="rounded bg-[#C99B62]/20 px-1.5 py-0.5 text-[9px] font-bold text-[#8A602B] dark:text-[#D5A86E]">
                    Excerpt
                  </span>
                </div>
                <div className="h-2 w-2/3 rounded-full bg-[var(--bg-surface-muted)]" />
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex items-center gap-1.5">
                  <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                    Page 2
                  </span>
                  <span className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2 py-0.5 text-[10px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                    Page 9
                  </span>
                </div>
                <span className="text-[10px] font-semibold text-[#8A602B] dark:text-[#D5A86E]">
                  Verified Source
                </span>
              </div>
            </motion.div>
          </div>

          {/* Side AI Capability Cards */}
          <div className="space-y-3 sm:col-span-5 md:col-span-1 lg:col-span-5">
            <motion.div
              animate={floatSecondary}
              whileHover={prefersReducedMotion ? undefined : { y: -2 }}
              className="surface-card rounded-2xl p-3.5"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-bold text-[#164E3D] dark:text-[#DCE9D9]">
                  <Search className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                  Semantic Discovery
                </span>
                <span className="text-[10px] font-semibold text-[#8A602B] dark:text-[#D5A86E]">
                  Instant
                </span>
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-[var(--text-secondary)]">
                Ask across multiple PDFs and jump straight to supporting passages.
              </p>
            </motion.div>

            <motion.div
              initial={prefersReducedMotion ? false : { opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.45, delay: 0.12 }}
              whileHover={prefersReducedMotion ? undefined : { y: -2 }}
              className="rounded-2xl border border-[#C99B62]/45 bg-[#164E3D] p-3 text-white shadow-sm dark:bg-[#0B261E]"
            >
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/12 text-[#C99B62]">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <p className="text-[11px] font-bold">AI Summaries &amp; Insights</p>
                    <CheckCircle2 className="h-3 w-3 text-[#DCE9D9]" aria-hidden="true" />
                  </div>
                  <p className="mt-0.5 text-[10px] leading-snug text-[#DCE9D9]/90">
                    Brief, detailed &amp; executive synthesis generated automatically.
                  </p>
                </div>
              </div>
            </motion.div>
          </div>
        </div>
      </div>
    </div>
  );
}
