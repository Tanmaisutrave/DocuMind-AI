import { motion } from "framer-motion";

export default function StatsCard({
  icon: Icon,
  label,
  value,
  subtitle,
  trend,
  delay = 0,
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, delay }}
      className="surface-card relative overflow-hidden rounded-2xl p-5"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
            {Icon && <Icon className="h-5 w-5" aria-hidden="true" />}
          </div>
          <div>
            <p className="text-3xl font-bold tracking-tight text-[var(--text-primary)]">
              {value}
            </p>
            <p className="text-sm font-medium text-[var(--text-secondary)]">
              {label}
            </p>
          </div>
        </div>

        {trend && (
          <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
            {trend}
          </span>
        )}
      </div>

      {subtitle && (
        <p className="mt-3 text-xs text-[var(--text-secondary)]">{subtitle}</p>
      )}

      {/* Subtle decorative curve echoing the reference stat cards */}
      <svg
        aria-hidden="true"
        viewBox="0 0 120 36"
        className="pointer-events-none absolute right-2 bottom-2 h-9 w-24 text-[#164E3D]/10 dark:text-[#DCE9D9]/15"
        fill="none"
      >
        <path
          d="M4 28C22 26 30 12 48 16C66 20 74 6 92 10C104 12 112 6 116 4"
          stroke="currentColor"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
      </svg>
    </motion.div>
  );
}
