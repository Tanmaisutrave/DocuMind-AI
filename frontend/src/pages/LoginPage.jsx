import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileCheck2,
  FileText,
  Leaf,
  Loader2,
  Lock,
  Mail,
  Search,
  Sparkles,
} from "lucide-react";
import Navbar from "../components/Navbar";
import { BotanicalLeaves } from "../components/BotanicalIllustration";
import { useAuth } from "../context/AuthContext";

const AUTH_HIGHLIGHTS = [
  {
    icon: Search,
    title: "Semantic Search",
    detail: "Instant FAISS passage retrieval",
  },
  {
    icon: Sparkles,
    title: "AI Summaries",
    detail: "Brief, detailed & executive insights",
  },
  {
    icon: FileCheck2,
    title: "Verified Citations",
    detail: "Page-anchored PDF provenance",
  },
];

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login, isAuthenticated, sessionExpired, clearSessionExpired } = useAuth();

  const [email, setEmail] = useState(location.state?.email || "");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const registeredBanner = Boolean(location.state?.registered);
  const expiredBanner = Boolean(location.state?.expired || sessionExpired);
  const redirectTarget = location.state?.from?.pathname
    ? `${location.state.from.pathname}${location.state.from.search || ""}`
    : "/dashboard";

  useEffect(() => {
    if (isAuthenticated) {
      navigate("/dashboard", { replace: true });
    }
  }, [isAuthenticated, navigate]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    clearSessionExpired();

    if (!email.trim() || !password) {
      setError("Please enter both your email address and password.");
      return;
    }

    setSubmitting(true);
    try {
      await login({ email: email.trim(), password });
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      setError(
        err?.message || "Invalid email address or password. Please try again."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      <main className="relative flex flex-1 items-center overflow-hidden">
        {/* Subtle ambient botanical depth */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-24 -left-24 h-80 w-80 rounded-full bg-[var(--bg-sage)]/50 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 -bottom-24 h-80 w-80 rounded-full bg-[#C99B62]/12 blur-3xl"
        />

        <div className="relative z-10 mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 lg:px-8 lg:py-12">
          <div className="grid grid-cols-1 items-stretch gap-10 lg:grid-cols-[minmax(0,1.22fr)_minmax(0,1fr)] lg:gap-12">
            {/* LEFT SECTION (~55%): Hero / Branding, Illustration Space & Feature Highlights */}
            <section
              aria-label="DocuSense AI platform overview"
              className="flex flex-col justify-between gap-7 py-2 lg:pr-4"
            >
              <div>
                <div className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-semibold tracking-wide text-[#164E3D] dark:text-[#DCE9D9]">
                  <Leaf className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                  <span>DocuSense AI</span>
                  <span className="text-[var(--border-subtle)]" aria-hidden="true">
                    ·
                  </span>
                  <span className="text-[#C99B62]">Your Documents. Understood by AI.</span>
                </div>

                <h1 className="font-editorial mt-5 text-4xl leading-[1.08] sm:text-5xl lg:text-[52px]">
                  Your Documents,
                  <br />
                  Now{" "}
                  <span className="text-[#C99B62]">More Intelligent.</span>
                </h1>

                <p className="mt-4 max-w-xl text-base leading-relaxed text-[var(--text-secondary)]">
                  Discover a smarter way to interact with your documents. Search,
                  understand, summarize and explore your knowledge with the power of AI.
                </p>
              </div>

              {/* Dedicated Illustration Canvas (prepared for Phase 2 AI document illustration) */}
              <div
                aria-label="AI document intelligence illustration area"
                className="sage-card relative overflow-hidden rounded-3xl p-6 sm:p-7"
              >
                <BotanicalLeaves className="pointer-events-none absolute -right-3 -bottom-4 h-36 w-44 text-[#164E3D]/70 dark:text-[#DCE9D9]/45" />
                <div className="relative z-10 flex min-h-[170px] flex-col justify-between gap-5 sm:min-h-[195px]">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-[0.14em] text-[#164E3D] dark:text-[#DCE9D9]">
                      <FileText className="h-4 w-4 text-[#C99B62]" aria-hidden="true" />
                      Document Intelligence Canvas
                    </span>
                    <span className="rounded-full bg-[var(--bg-surface)]/85 px-2.5 py-1 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                      Gemini + FAISS
                    </span>
                  </div>

                  {/* Balanced structural frame placeholder for Phase 2 illustration */}
                  <div className="surface-card rounded-2xl border-dashed p-4 sm:p-5">
                    <div className="flex items-center gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#164E3D] text-[#F7F5EC]">
                        <Sparkles className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
                      </div>
                      <div className="min-w-0 flex-1 space-y-2">
                        <div className="h-2.5 w-2/3 rounded-full bg-[var(--bg-sage)]" />
                        <div className="h-2 w-full rounded-full bg-[var(--bg-surface-muted)]" />
                        <div className="h-2 w-4/5 rounded-full bg-[var(--bg-surface-muted)]" />
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              {/* Feature Highlight Strip */}
              <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
                {AUTH_HIGHLIGHTS.map(({ icon: Icon, title, detail }) => (
                  <div
                    key={title}
                    className="surface-card rounded-2xl p-4"
                  >
                    <div className="mb-2.5 flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <h2 className="text-sm font-bold text-[var(--text-primary)]">
                      {title}
                    </h2>
                    <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
                      {detail}
                    </p>
                  </div>
                ))}
              </div>
            </section>

            {/* RIGHT SECTION (~45%): Subtle Decorative Container + Centered Auth Card */}
            <section
              aria-label="Sign in form"
              className="relative flex items-center justify-center overflow-hidden rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-sage)]/35 p-5 sm:p-8 lg:p-10 dark:bg-[#15241D]/70"
            >
              <BotanicalLeaves className="pointer-events-none absolute -top-3 -right-4 h-32 w-40 text-[#164E3D]/35 dark:text-[#DCE9D9]/20" />
              <BotanicalLeaves className="pointer-events-none absolute -bottom-3 -left-4 h-32 w-40 rotate-180 text-[#164E3D]/30 dark:text-[#DCE9D9]/20" />

              <div className="surface-card relative z-10 w-full max-w-md rounded-3xl p-7 sm:p-8">
                <p className="text-xs font-bold uppercase tracking-widest text-[#C99B62]">
                  Welcome Back
                </p>
                <h2 className="font-editorial mt-1 text-3xl sm:text-[34px]">
                  Sign in to DocuSense AI
                </h2>
                <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
                  Access your private PDF library, saved conversations, and AI insights.
                </p>

                {registeredBanner && (
                  <div className="mt-4 flex items-center gap-2 rounded-xl border border-[#164E3D]/30 bg-[var(--bg-sage)]/60 px-3.5 py-2.5 text-xs font-medium text-[#164E3D] dark:text-[#DCE9D9]">
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Account created successfully. Please sign in to continue.</span>
                  </div>
                )}

                {expiredBanner && !error && (
                  <div
                    role="alert"
                    className="mt-4 flex items-center gap-2 rounded-xl border border-[#C99B62]/40 bg-[#C99B62]/15 px-3.5 py-2.5 text-xs font-medium text-[var(--text-primary)]"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0 text-[#C99B62]" aria-hidden="true" />
                    <span>Your session has expired. Please sign in again.</span>
                  </div>
                )}

                <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
                  <div>
                    <label
                      htmlFor="login-email"
                      className="mb-1.5 block text-xs font-semibold text-[var(--text-primary)]"
                    >
                      Email Address
                    </label>
                    <div className="relative">
                      <Mail
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="login-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@domain.com"
                        className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 py-2.5 pr-4 pl-10 text-sm focus:border-[#164E3D] focus:outline-none"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="login-password"
                      className="mb-1.5 block text-xs font-semibold text-[var(--text-primary)]"
                    >
                      Password
                    </label>
                    <div className="relative">
                      <Lock
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)]"
                        aria-hidden="true"
                      />
                      <input
                        id="login-password"
                        type="password"
                        autoComplete="current-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="••••••••"
                        className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 py-2.5 pr-4 pl-10 text-sm focus:border-[#164E3D] focus:outline-none"
                      />
                    </div>
                  </div>

                  {error && (
                    <div
                      role="alert"
                      className="flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
                    >
                      <AlertCircle className="h-4 w-4 shrink-0" />
                      <span>{error}</span>
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={submitting}
                    className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        Signing In...
                      </>
                    ) : (
                      <>
                        Sign In
                        <ArrowRight className="h-4 w-4" aria-hidden="true" />
                      </>
                    )}
                  </button>
                </form>

                <div className="mt-5 border-t border-[var(--border-subtle)] pt-5 text-center text-xs text-[var(--text-secondary)]">
                  <p>
                    Don&apos;t have an account?{" "}
                    <Link to="/register" className="font-semibold text-[#C99B62] hover:underline">
                      Create one
                    </Link>
                  </p>
                </div>
              </div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
