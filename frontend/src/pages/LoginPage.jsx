import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, Lock, Mail } from "lucide-react";
import Navbar from "../components/Navbar";

export default function LoginPage() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const handleSubmit = (event) => {
    event.preventDefault();
    setError("");
    setInfo("");

    if (!email.trim() || !password.trim()) {
      setError("Please enter both your email address and password.");
      return;
    }

    setInfo(
      "UI preview mode: JWT authentication connects once the backend auth endpoints are implemented. You can explore the workspace directly below."
    );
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
            Sign in to DocuMind AI
          </h1>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Access your PDF collections, saved chats, and AI summaries.
          </p>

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

            {info && (
              <div className="rounded-xl border border-[#164E3D]/25 bg-[var(--bg-sage)]/55 px-3.5 py-2.5 text-xs leading-relaxed text-[var(--text-primary)]">
                {info}
              </div>
            )}

            <button
              type="submit"
              className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
            >
              Sign In
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </form>

          <div className="mt-5 flex flex-col gap-3 border-t border-[var(--border-subtle)] pt-5 text-center text-xs text-[var(--text-secondary)]">
            <button
              type="button"
              onClick={() => navigate("/dashboard")}
              className="font-semibold text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
            >
              Preview Dashboard Workspace →
            </button>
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
