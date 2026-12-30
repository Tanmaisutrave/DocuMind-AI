import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  FileCheck2,
  Leaf,
  Loader2,
  Lock,
  Mail,
  MessageSquareText,
  Search,
  Sparkles,
} from "lucide-react";
import Navbar from "../components/Navbar";
import {
  BotanicalLeaves,
  LoginHeroIllustration,
} from "../components/BotanicalIllustration";
import { useAuth } from "../context/AuthContext";
import {
  resolveLoginRedirectTarget,
  submitLoginFlow,
} from "../utils/loginFormState";

const AUTH_HIGHLIGHTS = [
  {
    icon: Search,
    title: "Intelligent Document Search",
    detail: "Semantic FAISS passage retrieval",
  },
  {
    icon: MessageSquareText,
    title: "AI-Powered Conversations",
    detail: "Grounded Q&A across your PDFs",
  },
  {
    icon: Sparkles,
    title: "Smart Summaries & Insights",
    detail: "Brief, detailed & executive takeaways",
  },
  {
    icon: FileCheck2,
    title: "Contextual Answers with Citations",
    detail: "Every response anchored to PDF pages",
  },
];

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login, isAuthenticated, sessionExpired, clearSessionExpired } = useAuth();

  const [email, setEmail] = useState(location.state?.email || "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [errorField, setErrorField] = useState(null);

  const registeredBanner = Boolean(location.state?.registered);
  const expiredBanner = Boolean(location.state?.expired || sessionExpired);
  const redirectTarget = resolveLoginRedirectTarget(location.state);

  useEffect(() => {
    if (isAuthenticated) {
      navigate("/dashboard", { replace: true });
    }
  }, [isAuthenticated, navigate]);

  const handleEmailChange = (event) => {
    setEmail(event.target.value);
    if (error && (errorField === "email" || errorField === "both")) {
      setError("");
      setErrorField(null);
    }
  };

  const handlePasswordChange = (event) => {
    setPassword(event.target.value);
    if (error && (errorField === "password" || errorField === "both")) {
      setError("");
      setErrorField(null);
    }
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    await submitLoginFlow({
      email,
      password,
      locationState: location.state,
      loginFn: login,
      clearSessionExpiredFn: clearSessionExpired,
      setSubmittingFn: setSubmitting,
      setErrorFn: setError,
      setErrorFieldFn: setErrorField,
      navigateFn: navigate,
    });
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
            {/* LEFT SECTION (~55%): Hero / Branding, AI Illustration & Four Feature Highlights */}
            <motion.section
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.45 }}
              aria-label="DocuSense AI platform overview"
              className="flex flex-col justify-between gap-6 py-1 lg:pr-4"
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

                <h1 className="font-editorial mt-4 text-4xl leading-[1.08] sm:text-5xl lg:text-[50px]">
                  Your Documents,
                  <br />
                  Now{" "}
                  <span className="text-[#C99B62]">More Intelligent.</span>
                </h1>

                <p className="mt-3.5 max-w-xl text-base leading-relaxed text-[var(--text-secondary)]">
                  Turn static documents into searchable, conversational and actionable
                  knowledge with AI.
                </p>
              </div>

              {/* Custom SaaS Product Illustration */}
              <LoginHeroIllustration />

              {/* Four Feature Highlights */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {AUTH_HIGHLIGHTS.map(({ icon: Icon, title, detail }) => (
                  <div
                    key={title}
                    className="surface-card flex items-start gap-3 rounded-2xl p-3.5 transition-transform duration-200 hover:-translate-y-0.5"
                  >
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                      <h2 className="text-xs font-bold text-[var(--text-primary)] sm:text-sm">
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

            {/* RIGHT SECTION (~45%): Subtle Decorative Container + Centered Auth Card */}
            <section
              aria-label="Sign in form"
              className="relative flex items-center justify-center overflow-hidden rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-sage)]/35 p-5 sm:p-8 lg:p-10 dark:bg-[#15241D]/70"
            >
              <BotanicalLeaves className="pointer-events-none absolute -top-3 -right-4 h-32 w-40 text-[#164E3D]/35 dark:text-[#DCE9D9]/20" />
              <BotanicalLeaves className="pointer-events-none absolute -bottom-3 -left-4 h-32 w-40 rotate-180 text-[#164E3D]/30 dark:text-[#DCE9D9]/20" />

              <motion.div
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.45, delay: 0.05 }}
                className="relative z-10 w-full max-w-md rounded-[1.75rem] border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-7 shadow-[0_16px_42px_-12px_rgba(22,78,61,0.14),0_2px_8px_rgba(38,53,46,0.04)] sm:p-9 dark:shadow-[0_18px_46px_-12px_rgba(0,0,0,0.5)]"
              >
                <div className="mb-3 h-1 w-10 rounded-full bg-[#C99B62]/85" aria-hidden="true" />
                <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-[#C99B62]">
                  WELCOME BACK
                </p>
                <h2 className="font-editorial mt-1.5 text-3xl leading-tight sm:text-[34px]">
                  Sign in to DocuSense AI
                </h2>
                <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
                  Continue exploring your knowledge with DocuSense AI.
                </p>

                {registeredBanner && (
                  <div className="mt-5 flex items-center gap-2.5 rounded-xl border border-[#164E3D]/25 bg-[var(--bg-sage)]/60 px-3.5 py-2.5 text-xs font-medium text-[#164E3D] dark:text-[#DCE9D9]">
                    <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>Account created successfully. Please sign in to continue.</span>
                  </div>
                )}

                {expiredBanner && !error && (
                  <div
                    role="alert"
                    className="mt-5 flex items-center gap-2.5 rounded-xl border border-[#C99B62]/40 bg-[#C99B62]/15 px-3.5 py-2.5 text-xs font-medium text-[var(--text-primary)]"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0 text-[#C99B62]" aria-hidden="true" />
                    <span>Your session has expired. Please sign in again.</span>
                  </div>
                )}

                <form onSubmit={handleSubmit} className="mt-6 space-y-5" noValidate>
                  <div>
                    <label
                      htmlFor="login-email"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Email Address
                    </label>
                    <div className="group relative">
                      <Mail
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)] transition-colors group-focus-within:text-[#164E3D] dark:group-focus-within:text-[#C99B62]"
                        aria-hidden="true"
                      />
                      <input
                        id="login-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={handleEmailChange}
                        aria-invalid={errorField === "email" || errorField === "both"}
                        aria-describedby={error ? "login-form-error" : undefined}
                        placeholder="you@domain.com"
                        className={`w-full rounded-xl border bg-[var(--bg-canvas)]/55 py-2.5 pr-4 pl-10 text-sm text-[var(--text-primary)] transition-all duration-150 placeholder:text-[var(--text-secondary)]/65 focus:bg-[var(--bg-surface)] focus:outline-none focus:ring-3 ${
                          errorField === "email" || errorField === "both"
                            ? "border-red-400 focus:border-red-500 focus:ring-red-500/15"
                            : "border-[var(--border-subtle)] hover:border-[#164E3D]/35 focus:border-[#164E3D] focus:ring-[#164E3D]/12 dark:hover:border-[#C99B62]/45 dark:focus:border-[#C99B62] dark:focus:ring-[#C99B62]/15"
                        }`}
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="login-password"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Password
                    </label>
                    <div className="group relative">
                      <Lock
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)] transition-colors group-focus-within:text-[#164E3D] dark:group-focus-within:text-[#C99B62]"
                        aria-hidden="true"
                      />
                      <input
                        id="login-password"
                        type={showPassword ? "text" : "password"}
                        autoComplete="current-password"
                        value={password}
                        onChange={handlePasswordChange}
                        aria-invalid={errorField === "password" || errorField === "both"}
                        aria-describedby={error ? "login-form-error" : undefined}
                        placeholder="••••••••"
                        className={`w-full rounded-xl border bg-[var(--bg-canvas)]/55 py-2.5 pr-11 pl-10 text-sm text-[var(--text-primary)] transition-all duration-150 placeholder:text-[var(--text-secondary)]/65 focus:bg-[var(--bg-surface)] focus:outline-none focus:ring-3 ${
                          errorField === "password" || errorField === "both"
                            ? "border-red-400 focus:border-red-500 focus:ring-red-500/15"
                            : "border-[var(--border-subtle)] hover:border-[#164E3D]/35 focus:border-[#164E3D] focus:ring-[#164E3D]/12 dark:hover:border-[#C99B62]/45 dark:focus:border-[#C99B62] dark:focus:ring-[#C99B62]/15"
                        }`}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((prev) => !prev)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        aria-pressed={showPassword}
                        className="absolute top-1/2 right-2.5 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-muted)] hover:text-[#164E3D] focus-visible:outline-2 focus-visible:outline-[#C99B62] dark:hover:text-[#F4F1E6]"
                      >
                        {showPassword ? (
                          <EyeOff className="h-4 w-4" aria-hidden="true" />
                        ) : (
                          <Eye className="h-4 w-4" aria-hidden="true" />
                        )}
                      </button>
                    </div>
                  </div>

                  {error && (
                    <div
                      id="login-form-error"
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
                    aria-busy={submitting}
                    className="group flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white shadow-sm transition-all duration-150 hover:bg-[#113D30] hover:shadow-md disabled:cursor-not-allowed disabled:opacity-65"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        <span>Signing In...</span>
                      </>
                    ) : (
                      <>
                        <span>Sign In</span>
                        <ArrowRight
                          className="h-4 w-4 transition-transform duration-150 group-hover:translate-x-0.5"
                          aria-hidden="true"
                        />
                      </>
                    )}
                  </button>
                </form>

                <div className="mt-6 border-t border-[var(--border-subtle)] pt-5 text-center text-xs text-[var(--text-secondary)]">
                  <p>
                    Don&apos;t have an account?{" "}
                    <Link
                      to="/register"
                      className="font-semibold text-[#164E3D] underline-offset-4 transition-colors hover:text-[#C99B62] hover:underline dark:text-[#C99B62] dark:hover:text-[#DCE9D9]"
                    >
                      Create one
                    </Link>
                  </p>
                </div>
              </motion.div>
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
