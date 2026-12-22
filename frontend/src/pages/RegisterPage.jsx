import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, Lock, Mail, User } from "lucide-react";
import Navbar from "../components/Navbar";

export default function RegisterPage() {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const handleSubmit = (event) => {
    event.preventDefault();
    setError("");
    setInfo("");

    if (!name.trim() || !email.trim() || !password) {
      setError("All fields are required to create your account.");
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

    setInfo(
      "UI preview mode: Account registration connects once backend auth endpoints are active."
    );
  };

  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      <div className="mx-auto flex max-w-md flex-col justify-center px-4 py-12 sm:py-16">
        <div className="surface-card rounded-3xl p-7 sm:p-8">
          <p className="text-xs font-bold uppercase tracking-widest text-[#C99B62]">
            Get Started
          </p>
          <h1 className="font-editorial mt-1 text-3xl sm:text-4xl">
            Create your workspace
          </h1>
          <p className="mt-1.5 text-sm text-[var(--text-secondary)]">
            Organize PDFs, build collections, and search with Gemini AI.
          </p>

          <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
            <div>
              <label
                htmlFor="reg-name"
                className="mb-1.5 block text-xs font-semibold"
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
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Tanmai Sutrave"
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 py-2.5 pr-4 pl-10 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="reg-email"
                className="mb-1.5 block text-xs font-semibold"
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
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@domain.com"
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 py-2.5 pr-4 pl-10 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="reg-password"
                className="mb-1.5 block text-xs font-semibold"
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
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 py-2.5 pr-4 pl-10 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="reg-confirm"
                className="mb-1.5 block text-xs font-semibold"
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
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter password"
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
              <div className="rounded-xl border border-[#164E3D]/25 bg-[var(--bg-sage)]/55 px-3.5 py-2.5 text-xs leading-relaxed">
                {info}
              </div>
            )}

            <button
              type="submit"
              className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-3 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
            >
              Create Account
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
              Already have an account?{" "}
              <Link to="/login" className="font-semibold text-[#C99B62] hover:underline">
                Sign in
              </Link>
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
