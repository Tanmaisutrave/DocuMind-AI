import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import {
  AlertCircle,
  ArrowRight,
  FileCheck2,
  Loader2,
  Lock,
  Mail,
  Search,
  UploadCloud,
  User,
} from "lucide-react";
import Navbar, { BrandLogo } from "../components/Navbar";
import {
  BotanicalLeaves,
  RegisterHeroIllustration,
} from "../components/BotanicalIllustration";
import { useAuth } from "../context/AuthContext";

const ONBOARDING_HIGHLIGHTS = [
  {
    icon: UploadCloud,
    title: "Upload & Organize",
    detail: "Group PDFs into private collections",
  },
  {
    icon: Search,
    title: "Semantic Retrieval",
    detail: "Search ideas across every page",
  },
  {
    icon: FileCheck2,
    title: "Cited Insights",
    detail: "Summaries anchored to source pages",
  },
];

export default function RegisterPage() {
  const navigate = useNavigate();
  const { register, isAuthenticated } = useAuth();
  const prefersReducedMotion = useReducedMotion();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (isAuthenticated) {
      navigate("/dashboard", { replace: true });
    }
  }, [isAuthenticated, navigate]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");

    if (!fullName.trim() || !email.trim() || !password) {
      setError("All fields are required to create your account.");
      return;
    }
    if (fullName.trim().length < 2) {
      setError("Full name must be at least 2 characters.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const normalizedEmail = email.trim().toLowerCase();
      await register({
        fullName: fullName.trim(),
        email: normalizedEmail,
        password,
      });
      navigate("/login", {
        replace: true,
        state: { registered: true, email: normalizedEmail },
      });
    } catch (err) {
      setError(
        err?.message || "Unable to create account. Please verify your details."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      <main className="relative flex flex-1 items-center overflow-hidden">
        {/* Sophisticated botanical ambient depth */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-24 -left-24 hidden h-80 w-80 rounded-full bg-[var(--bg-sage)]/55 blur-3xl sm:block"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 -bottom-24 hidden h-80 w-80 rounded-full bg-[#C99B62]/14 blur-3xl sm:block"
        />

        <div className="relative z-10 mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8 lg:py-8">
          {/* Mobile Brand Lockup above registration card on < md screens */}
          <div className="mb-5 flex flex-col items-center gap-2 text-center md:hidden">
            <BrandLogo />
            <p className="text-xs font-semibold tracking-wide text-[#8A602B] dark:text-[#D5A86E]">
              Your Documents. Understood by AI.
            </p>
          </div>

          <div className="grid grid-cols-1 items-center gap-7 md:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)] md:gap-7 lg:grid-cols-[minmax(0,1.22fr)_minmax(0,1fr)] lg:gap-11">
            {/* LEFT SECTION (~55% desktop, ~52% tablet, below form on mobile) */}
            <motion.section
              initial={prefersReducedMotion ? false : { opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.45 }}
              aria-label="DocuSense AI document intelligence overview"
              className="order-2 flex flex-col justify-center gap-5 py-1 md:order-1 md:gap-4 lg:gap-5 lg:pr-3"
            >
              <div>
                <div className="hidden flex-wrap items-center gap-3 md:flex">
                  <BrandLogo />
                  <span className="inline-flex items-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs font-semibold text-[#8A602B] dark:text-[#D5A86E]">
                    Botanical Document Intelligence
                  </span>
                </div>

                <h1 className="font-editorial text-3xl leading-[1.08] md:mt-4 md:text-4xl lg:text-[48px]">
                  Your Documents.{" "}
                  <span className="text-[#C99B62]">Understood by AI.</span>
                </h1>

                <p className="mt-3 max-w-xl text-sm leading-relaxed text-[var(--text-secondary)] lg:text-base">
                  Upload PDFs into a private workspace, search across dense pages with
                  FAISS semantic retrieval, generate structured AI summaries, extract
                  insights, and verify every answer with source citations.
                </p>
              </div>

              {/* Botanical Document Illustration */}
              <RegisterHeroIllustration />

              {/* Onboarding Capabilities Strip */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 md:grid-cols-1 lg:grid-cols-3">
                {ONBOARDING_HIGHLIGHTS.map(({ icon: Icon, title, detail }) => (
                  <div
                    key={title}
                    className="surface-card flex items-start gap-3 rounded-2xl p-3.5 transition-transform duration-200 hover:-translate-y-0.5 lg:flex-col lg:gap-2"
                  >
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                      <h2 className="text-xs font-bold text-[var(--text-primary)] lg:text-sm">
                        {title}
                      </h2>
                      <p className="mt-0.5 text-xs leading-snug text-[var(--text-secondary)]">
                        {detail}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </motion.section>

            {/* RIGHT SECTION (~45% desktop, prominent first on mobile) */}
            <section
              aria-label="Registration form"
              className="order-1 relative flex items-center justify-center overflow-hidden rounded-3xl border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--bg-sage)]/45 via-[var(--bg-surface-muted)]/35 to-[var(--bg-sage)]/25 p-4 sm:p-6 md:order-2 md:p-6 lg:p-9 dark:from-[#15241D]/80 dark:via-[#15241D]/65 dark:to-[#1B2E25]/60"
            >
              <BotanicalLeaves className="pointer-events-none absolute -top-3 -right-4 hidden h-32 w-40 text-[#164E3D]/35 sm:block dark:text-[#DCE9D9]/20" />
              <BotanicalLeaves className="pointer-events-none absolute -bottom-3 -left-4 hidden h-32 w-40 rotate-180 text-[#164E3D]/30 sm:block dark:text-[#DCE9D9]/20" />

              <motion.div
                initial={prefersReducedMotion ? false : { opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.45, delay: 0.05 }}
                className="relative z-10 w-full max-w-md rounded-[1.75rem] border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 shadow-[0_16px_42px_-12px_rgba(22,78,61,0.14),0_2px_8px_rgba(38,53,46,0.04)] sm:p-8 lg:p-9 dark:shadow-[0_18px_46px_-12px_rgba(0,0,0,0.5)]"
              >
                <div className="mb-3 h-1 w-10 rounded-full bg-[#C99B62]/85" aria-hidden="true" />
                <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-[#8A602B] dark:text-[#D5A86E]">
                  GET STARTED
                </p>
                <h2 className="font-editorial mt-1.5 text-2xl leading-tight sm:text-3xl lg:text-[34px]">
                  Create your account
                </h2>
                <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
                  Start exploring your documents with the power of AI.
                </p>

                <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
                  <div>
                    <label
                      htmlFor="reg-name"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Full Name
                    </label>
                    <div className="relative">
                      <User
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-name"
                        type="text"
                        autoComplete="name"
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        placeholder="Tanmai Sutrave"
                        className="min-h-[44px] w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 py-2.5 pr-4 pl-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)]/65 focus:border-[#164E3D] focus:bg-[var(--bg-surface)] focus:outline-none dark:focus:border-[#C99B62]"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="reg-email"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Email Address
                    </label>
                    <div className="relative">
                      <Mail
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@domain.com"
                        className="min-h-[44px] w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 py-2.5 pr-4 pl-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)]/65 focus:border-[#164E3D] focus:bg-[var(--bg-surface)] focus:outline-none dark:focus:border-[#C99B62]"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="reg-password"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Password
                    </label>
                    <div className="relative">
                      <Lock
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-password"
                        type="password"
                        autoComplete="new-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Minimum 8 characters"
                        className="min-h-[44px] w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 py-2.5 pr-4 pl-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)]/65 focus:border-[#164E3D] focus:bg-[var(--bg-surface)] focus:outline-none dark:focus:border-[#C99B62]"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="reg-confirm"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Confirm Password
                    </label>
                    <div className="relative">
                      <Lock
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-confirm"
                        type="password"
                        autoComplete="new-password"
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="Re-enter password"
                        className="min-h-[44px] w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 py-2.5 pr-4 pl-10 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-secondary)]/65 focus:border-[#164E3D] focus:bg-[var(--bg-surface)] focus:outline-none dark:focus:border-[#C99B62]"
                      />
                    </div>
                  </div>

                  {error && (
                    <div
                      role="alert"
                      className="flex items-start gap-2.5 rounded-xl border border-red-300 bg-red-50/90 px-3.5 py-2.5 text-xs font-medium leading-relaxed text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
                    >
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                      <span>{error}</span>
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={submitting}
                    className="flex min-h-[46px] w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        Creating Account...
                      </>
                    ) : (
                      <>
                        Create Account
                        <ArrowRight className="h-4 w-4" aria-hidden="true" />
                      </>
                    )}
                  </button>
                </form>

                <div className="mt-6 border-t border-[var(--border-subtle)] pt-5 text-center text-xs text-[var(--text-secondary)]">
                  <p>
                    Already have an account?{" "}
                    <Link
                      to="/login"
                      className="font-semibold text-[#164E3D] underline-offset-4 transition-colors hover:text-[#8A602B] hover:underline dark:text-[#D5A86E] dark:hover:text-[#DCE9D9]"
                    >
                      Sign in
                    </Link>
                  </p>
                </div>
              </motion.div>
            </section>
          </div>
        </div>
      </main>

      <footer className="border-t border-[var(--border-subtle)]/80 bg-[var(--bg-surface)]/65 py-4 text-xs text-[var(--text-secondary)]">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-2 px-4 sm:flex-row sm:px-6 lg:px-8">
          <p>
            &copy; {new Date().getFullYear()} DocuSense AI &middot; Your Documents. Understood by AI.
          </p>
          <div className="flex items-center gap-4">
            <Link
              to="/"
              className="font-medium text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
            >
              Overview
            </Link>
            <Link
              to="/login"
              className="font-medium text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
            >
              Sign In
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
