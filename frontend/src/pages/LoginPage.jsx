import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, CheckCircle2, Loader2, Lock, Mail } from "lucide-react";
import Navbar from "../components/Navbar";
import { useAuth } from "../context/AuthContext";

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
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      <div className="mx-auto flex max-w-md flex-col justify-center px-4 py-14 sm:py-20">
        <div className="surface-card rounded-3xl p-7 sm:p-8">
          <p className="text-xs font-bold uppercase tracking-widest text-[#C99B62]">
            Welcome Back
          </p>
          <h1 className="font-editorial mt-1 text-3xl sm:text-4xl">
            Sign in to DocuSense AI
          </h1>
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
      </div>
    </div>
  );
}
