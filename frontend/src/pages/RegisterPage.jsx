import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  Eye,
  EyeOff,
  FileCheck2,
  Loader2,
  Lock,
  Mail,
  Search,
  ShieldCheck,
  UploadCloud,
  User,
  X,
} from "lucide-react";
import Navbar, { BrandLogo } from "../components/Navbar";
import {
  BotanicalLeaves,
  RegisterHeroIllustration,
} from "../components/BotanicalIllustration";
import { useAuth } from "../context/AuthContext";
import {
  evaluatePasswordStrength,
  submitRegisterFlow,
} from "../utils/registerFormState";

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

const STRENGTH_BAR_COLORS = {
  1: "bg-red-500",
  2: "bg-[#C99B62]",
  3: "bg-[#2B8A6D]",
  4: "bg-[#164E3D] dark:bg-[#38A17F]",
};

const STRENGTH_TEXT_COLORS = {
  1: "text-red-600 dark:text-red-400",
  2: "text-[#8A602B] dark:text-[#D5A86E]",
  3: "text-[#164E3D] dark:text-[#7CE0BE]",
  4: "text-[#164E3D] dark:text-[#7CE0BE]",
};

const POLICY_CONTENT = {
  terms: {
    title: "DocuSense AI Terms of Service",
    points: [
      "Upload only PDF documents you own or are authorized to analyze within your workspace.",
      "AI-generated answers, summaries, and insights cite retrieved passages for review and verification.",
      "Keep your account credentials confidential; workspace data remains isolated per authenticated account.",
    ],
  },
  privacy: {
    title: "DocuSense AI Privacy Policy",
    points: [
      "Your uploaded PDFs, extracted pages, chat history, and FAISS vector indexes are strictly isolated per user.",
      "Passwords are hashed with Argon2; sessions use HttpOnly cookies with CSRF token verification.",
      "Document excerpts are transmitted to configured Gemini models solely to generate requested answers and summaries.",
    ],
  },
};

function getInputClassName(hasError, extraRightPadding = "pr-4") {
  return `min-h-[44px] w-full rounded-xl border bg-[var(--bg-canvas)]/55 py-2.5 ${extraRightPadding} pl-10 text-sm text-[var(--text-primary)] transition-all duration-150 placeholder:text-[var(--text-secondary)]/65 focus:bg-[var(--bg-surface)] focus:outline-none focus:ring-3 ${
    hasError
      ? "border-red-400 focus:border-red-500 focus:ring-red-500/15"
      : "border-[var(--border-subtle)] hover:border-[#164E3D]/35 focus:border-[#164E3D] focus:ring-[#164E3D]/12 dark:hover:border-[#C99B62]/45 dark:focus:border-[#C99B62] dark:focus:ring-[#C99B62]/15"
  }`;
}

export default function RegisterPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { register, isAuthenticated } = useAuth();
  const prefersReducedMotion = useReducedMotion();
  const submitInFlightRef = useRef(false);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [acceptedTerms, setAcceptedTerms] = useState(false);
  const [policyModal, setPolicyModal] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [errorField, setErrorField] = useState(null);

  const strength = evaluatePasswordStrength(password);
  const showMatchStatus = confirmPassword.length > 0;
  const passwordsMatch = Boolean(password && password === confirmPassword);

  useEffect(() => {
    if (isAuthenticated) {
      navigate("/dashboard", { replace: true });
    }
  }, [isAuthenticated, navigate]);

  useEffect(() => {
    if (!policyModal) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        setPolicyModal(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [policyModal]);

  const clearFieldError = (targetField) => {
    if (error && (errorField === targetField || errorField === "all")) {
      setError("");
      setErrorField(null);
    }
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    await submitRegisterFlow({
      fullName,
      email,
      password,
      confirmPassword,
      acceptedTerms,
      locationState: location.state,
      inFlightRef: submitInFlightRef,
      registerFn: register,
      setSubmittingFn: setSubmitting,
      setErrorFn: setError,
      setErrorFieldFn: setErrorField,
      navigateFn: navigate,
    });
  };

  const activePolicy = policyModal ? POLICY_CONTENT[policyModal] : null;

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
              className="order-2 flex flex-col justify-center gap-4 py-1 md:order-1 md:gap-4 lg:gap-5 lg:pr-3"
            >
              <div>
                <div className="hidden flex-wrap items-center gap-2.5 md:flex">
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
                    className="surface-card flex items-start gap-3 rounded-2xl p-3.5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md lg:flex-col lg:gap-2"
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
              className="order-1 relative flex items-center justify-center overflow-hidden rounded-3xl border border-[var(--border-subtle)] bg-gradient-to-br from-[var(--bg-sage)]/45 via-[var(--bg-surface-muted)]/35 to-[var(--bg-sage)]/25 p-4 sm:p-6 md:order-2 md:p-6 lg:p-8 dark:from-[#15241D]/80 dark:via-[#15241D]/65 dark:to-[#1B2E25]/60"
            >
              <BotanicalLeaves className="pointer-events-none absolute -top-3 -right-4 hidden h-32 w-40 text-[#164E3D]/35 sm:block dark:text-[#DCE9D9]/20" />
              <BotanicalLeaves className="pointer-events-none absolute -bottom-3 -left-4 hidden h-32 w-40 rotate-180 text-[#164E3D]/30 sm:block dark:text-[#DCE9D9]/20" />

              <motion.div
                initial={prefersReducedMotion ? false : { opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.45, delay: 0.05 }}
                className="relative z-10 w-full max-w-md rounded-[1.75rem] border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 shadow-[0_16px_42px_-12px_rgba(22,78,61,0.14),0_2px_8px_rgba(38,53,46,0.04)] sm:p-7 lg:p-8 dark:shadow-[0_18px_46px_-12px_rgba(0,0,0,0.5)]"
              >
                <div className="mb-3 h-1 w-10 rounded-full bg-[#C99B62]/85" aria-hidden="true" />
                <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-[#8A602B] dark:text-[#D5A86E]">
                  GET STARTED
                </p>
                <h2 className="font-editorial mt-1.5 text-2xl leading-tight sm:text-3xl lg:text-[34px]">
                  Create your account
                </h2>
                <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-secondary)]">
                  Start exploring your documents with the power of AI.
                </p>

                <form onSubmit={handleSubmit} className="mt-5 space-y-3.5" noValidate>
                  {/* 1. Full Name */}
                  <div>
                    <label
                      htmlFor="reg-name"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Full Name
                    </label>
                    <div className="group relative">
                      <User
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)] transition-colors group-focus-within:text-[#164E3D] dark:group-focus-within:text-[#C99B62]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-name"
                        type="text"
                        autoComplete="name"
                        value={fullName}
                        onChange={(e) => {
                          setFullName(e.target.value);
                          clearFieldError("fullName");
                        }}
                        aria-invalid={errorField === "fullName" || errorField === "all"}
                        aria-describedby={error ? "register-form-error" : undefined}
                        placeholder="Alex Morgan"
                        className={getInputClassName(
                          errorField === "fullName" || errorField === "all"
                        )}
                      />
                    </div>
                  </div>

                  {/* 2. Email Address */}
                  <div>
                    <label
                      htmlFor="reg-email"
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
                        id="reg-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={(e) => {
                          setEmail(e.target.value);
                          clearFieldError("email");
                        }}
                        aria-invalid={errorField === "email" || errorField === "all"}
                        aria-describedby={error ? "register-form-error" : undefined}
                        placeholder="you@domain.com"
                        className={getInputClassName(
                          errorField === "email" || errorField === "all"
                        )}
                      />
                    </div>
                  </div>

                  {/* 3. Password + Strength Meter + Visibility Toggle */}
                  <div>
                    <label
                      htmlFor="reg-password"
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
                        id="reg-password"
                        type={showPassword ? "text" : "password"}
                        autoComplete="new-password"
                        value={password}
                        onChange={(e) => {
                          setPassword(e.target.value);
                          clearFieldError("password");
                        }}
                        aria-invalid={errorField === "password" || errorField === "all"}
                        aria-describedby={
                          password ? "reg-password-strength" : error ? "register-form-error" : undefined
                        }
                        placeholder="Minimum 8 characters"
                        className={getInputClassName(
                          errorField === "password" || errorField === "all",
                          "pr-12"
                        )}
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((prev) => !prev)}
                        aria-label={showPassword ? "Hide password" : "Show password"}
                        aria-pressed={showPassword}
                        className="absolute top-1/2 right-1.5 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-lg text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-muted)] hover:text-[#164E3D] focus-visible:outline-2 focus-visible:outline-[#C99B62] dark:hover:text-[#F4F1E6]"
                      >
                        {showPassword ? (
                          <EyeOff className="h-4 w-4" aria-hidden="true" />
                        ) : (
                          <Eye className="h-4 w-4" aria-hidden="true" />
                        )}
                      </button>
                    </div>

                    {/* Password Strength Indicator */}
                    {password.length > 0 && (
                      <div
                        id="reg-password-strength"
                        aria-live="polite"
                        className="mt-2.5 space-y-1.5"
                      >
                        <div className="grid grid-cols-4 gap-1.5">
                          {[1, 2, 3, 4].map((segment) => (
                            <span
                              key={segment}
                              className={`h-1.5 rounded-full transition-all duration-200 ${
                                strength.score >= segment
                                  ? STRENGTH_BAR_COLORS[strength.score]
                                  : "bg-[var(--bg-surface-muted)]"
                              }`}
                            />
                          ))}
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <span
                            className={`font-semibold ${
                              STRENGTH_TEXT_COLORS[strength.score] || "text-[var(--text-secondary)]"
                            }`}
                          >
                            Strength: {strength.label}
                          </span>
                          <span className="text-[var(--text-secondary)]">
                            {strength.checks.minLength ? "8+ chars ok" : "Use at least 8 chars"}
                          </span>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* 4. Confirm Password + Match Feedback + Visibility Toggle */}
                  <div>
                    <label
                      htmlFor="reg-confirm"
                      className="mb-1.5 block text-xs font-semibold tracking-wide text-[var(--text-primary)]"
                    >
                      Confirm Password
                    </label>
                    <div className="group relative">
                      <Lock
                        className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[var(--text-secondary)] transition-colors group-focus-within:text-[#164E3D] dark:group-focus-within:text-[#C99B62]"
                        aria-hidden="true"
                      />
                      <input
                        id="reg-confirm"
                        type={showConfirmPassword ? "text" : "password"}
                        autoComplete="new-password"
                        value={confirmPassword}
                        onChange={(e) => {
                          setConfirmPassword(e.target.value);
                          clearFieldError("confirmPassword");
                        }}
                        aria-invalid={errorField === "confirmPassword" || errorField === "all"}
                        aria-describedby={
                          showMatchStatus
                            ? "reg-confirm-status"
                            : error
                            ? "register-form-error"
                            : undefined
                        }
                        placeholder="Re-enter your password"
                        className={getInputClassName(
                          errorField === "confirmPassword" || errorField === "all",
                          "pr-12"
                        )}
                      />
                      <button
                        type="button"
                        onClick={() => setShowConfirmPassword((prev) => !prev)}
                        aria-label={
                          showConfirmPassword
                            ? "Hide confirm password"
                            : "Show confirm password"
                        }
                        aria-pressed={showConfirmPassword}
                        className="absolute top-1/2 right-1.5 flex h-9 w-9 -translate-y-1/2 items-center justify-center rounded-lg text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-muted)] hover:text-[#164E3D] focus-visible:outline-2 focus-visible:outline-[#C99B62] dark:hover:text-[#F4F1E6]"
                      >
                        {showConfirmPassword ? (
                          <EyeOff className="h-4 w-4" aria-hidden="true" />
                        ) : (
                          <Eye className="h-4 w-4" aria-hidden="true" />
                        )}
                      </button>
                    </div>

                    {showMatchStatus && (
                      <p
                        id="reg-confirm-status"
                        aria-live="polite"
                        className={`mt-1.5 inline-flex items-center gap-1.5 text-[11px] font-medium ${
                          passwordsMatch
                            ? "text-[#164E3D] dark:text-[#7CE0BE]"
                            : "text-red-600 dark:text-red-400"
                        }`}
                      >
                        {passwordsMatch ? (
                          <>
                            <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Passwords match</span>
                          </>
                        ) : (
                          <>
                            <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Passwords do not match</span>
                          </>
                        )}
                      </p>
                    )}
                  </div>

                  {/* Terms of Service & Privacy Policy Agreement */}
                  <div
                    className={`rounded-xl border px-3.5 py-2.5 transition-colors ${
                      errorField === "terms"
                        ? "border-red-400 bg-red-50/40 dark:bg-red-950/20"
                        : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40"
                    }`}
                  >
                    <label
                      htmlFor="reg-terms"
                      className="flex cursor-pointer items-start gap-2.5 text-xs leading-relaxed text-[var(--text-secondary)]"
                    >
                      <span className="relative mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center">
                        <input
                          id="reg-terms"
                          type="checkbox"
                          checked={acceptedTerms}
                          onChange={(e) => {
                            setAcceptedTerms(e.target.checked);
                            clearFieldError("terms");
                          }}
                          aria-invalid={errorField === "terms"}
                          className="peer h-4 w-4 cursor-pointer appearance-none rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] transition-colors checked:border-[#164E3D] checked:bg-[#164E3D] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#C99B62] dark:checked:border-[#2B8A6D] dark:checked:bg-[#2B8A6D]"
                        />
                        <Check
                          className="pointer-events-none absolute h-3 w-3 text-white opacity-0 transition-opacity peer-checked:opacity-100"
                          aria-hidden="true"
                        />
                      </span>
                      <span>
                        I agree to DocuSense AI&apos;s{" "}
                        <button
                          type="button"
                          onClick={() => setPolicyModal("terms")}
                          className="font-semibold text-[#164E3D] underline-offset-4 hover:text-[#8A602B] hover:underline focus-visible:rounded dark:text-[#D5A86E]"
                        >
                          Terms of Service
                        </button>{" "}
                        and{" "}
                        <button
                          type="button"
                          onClick={() => setPolicyModal("privacy")}
                          className="font-semibold text-[#164E3D] underline-offset-4 hover:text-[#8A602B] hover:underline focus-visible:rounded dark:text-[#D5A86E]"
                        >
                          Privacy Policy
                        </button>
                        .
                      </span>
                    </label>
                  </div>

                  {error && (
                    <div
                      id="register-form-error"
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
                    className="group flex min-h-[48px] w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white shadow-sm transition-all duration-150 hover:bg-[#113D30] hover:shadow-md active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-65 dark:hover:bg-[#1D634E]"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                        <span>Creating Account...</span>
                      </>
                    ) : (
                      <>
                        <span>Create Account</span>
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
                    Already have an account?{" "}
                    <Link
                      to="/login"
                      state={location.state?.from ? { from: location.state.from } : undefined}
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

      {/* Accessible inline Terms / Privacy summary modal */}
      {activePolicy && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="policy-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 px-4 backdrop-blur-[2px]"
          onClick={() => setPolicyModal(null)}
        >
          <motion.div
            initial={prefersReducedMotion ? false : { opacity: 0, scale: 0.97, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            transition={{ duration: 0.2 }}
            className="surface-card w-full max-w-md rounded-3xl p-6 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </span>
                <h3 id="policy-modal-title" className="text-base font-bold text-[var(--text-primary)]">
                  {activePolicy.title}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setPolicyModal(null)}
                aria-label="Close dialog"
                className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-surface-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <ul className="mt-4 space-y-2.5 text-xs leading-relaxed text-[var(--text-secondary)]">
              {activePolicy.points.map((point) => (
                <li key={point} className="flex items-start gap-2">
                  <CheckCircle2
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#164E3D] dark:text-[#7CE0BE]"
                    aria-hidden="true"
                  />
                  <span>{point}</span>
                </li>
              ))}
            </ul>

            <div className="mt-5 flex justify-end">
              <button
                type="button"
                onClick={() => setPolicyModal(null)}
                className="rounded-full bg-[#164E3D] px-5 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
              >
                Close
              </button>
            </div>
          </motion.div>
        </div>
      )}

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
