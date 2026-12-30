import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ArrowRight, BookOpenCheck, Menu, Moon, Sun, X } from "lucide-react";
import { useTheme } from "../context/ThemeContext";
import { useAuth } from "../context/AuthContext";

export function BrandLogo({ inverted = false }) {
  return (
    <Link
      to="/"
      className="inline-flex items-center gap-2.5 focus-visible:rounded-lg"
      aria-label="DocuSense AI Home"
    >
      <span
        className={`flex h-9 w-9 items-center justify-center rounded-xl transition-transform duration-200 hover:scale-105 ${
          inverted
            ? "bg-white/15 text-[#DCE9D9] ring-1 ring-white/20"
            : "bg-[#164E3D] text-[#F7F5EC] shadow-sm"
        }`}
      >
        <BookOpenCheck className="h-5 w-5" aria-hidden="true" />
      </span>
      <span
        className={`text-lg font-bold tracking-tight ${
          inverted ? "text-white" : "text-[var(--text-primary)]"
        }`}
      >
        DocuSense <span className="font-semibold text-[#C99B62]">AI</span>
      </span>
    </Link>
  );
}

export default function Navbar() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const { resolvedTheme, toggleTheme } = useTheme();
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  const isLanding = location.pathname === "/";

  const navLinks = [
    { label: "Home", href: isLanding ? "#top" : "/" },
    { label: "Features", href: isLanding ? "#features" : "/#features" },
    { label: "How It Works", href: isLanding ? "#how-it-works" : "/#how-it-works" },
    { label: "About", href: isLanding ? "#about" : "/#about" },
  ];

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)]/92 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
        <BrandLogo />

        <nav className="hidden items-center gap-8 md:flex" aria-label="Main navigation">
          {navLinks.map((item) =>
            item.href.startsWith("#") ? (
              <a
                key={item.label}
                href={item.href}
                className="text-sm font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
              >
                {item.label}
              </a>
            ) : (
              <Link
                key={item.label}
                to={item.href}
                className="text-sm font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
              >
                {item.label}
              </Link>
            )
          )}
        </nav>

        <div className="hidden items-center gap-3 md:flex">
          <button
            type="button"
            onClick={toggleTheme}
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
            aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} mode`}
          >
            {resolvedTheme === "dark" ? (
              <Sun className="h-4 w-4 text-[#C99B62]" aria-hidden="true" />
            ) : (
              <Moon className="h-4 w-4" aria-hidden="true" />
            )}
          </button>

          {isAuthenticated ? (
            <Link
              to="/dashboard"
              className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-all hover:bg-[#113D30]"
            >
              Dashboard
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          ) : (
            <>
              <Link
                to="/register"
                className="rounded-xl px-3.5 py-2 text-sm font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
              >
                Register
              </Link>

              <Link
                to="/login"
                className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-all hover:bg-[#113D30]"
              >
                Login
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 md:hidden">
          <button
            type="button"
            onClick={toggleTheme}
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)]"
            aria-label="Toggle theme"
          >
            {resolvedTheme === "dark" ? (
              <Sun className="h-4 w-4 text-[#C99B62]" />
            ) : (
              <Moon className="h-4 w-4" />
            )}
          </button>
          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)]"
            aria-label={mobileOpen ? "Close menu" : "Open menu"}
            aria-expanded={mobileOpen}
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-4 md:hidden">
          <div className="flex flex-col gap-2.5">
            {navLinks.map((item) =>
              item.href.startsWith("#") ? (
                <a
                  key={item.label}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  className="rounded-lg px-3 py-2 text-sm font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-muted)]"
                >
                  {item.label}
                </a>
              ) : (
                <Link
                  key={item.label}
                  to={item.href}
                  onClick={() => setMobileOpen(false)}
                  className="rounded-lg px-3 py-2 text-sm font-medium text-[var(--text-primary)] hover:bg-[var(--bg-surface-muted)]"
                >
                  {item.label}
                </Link>
              )
            )}
            <div className="mt-2 flex gap-2 border-t border-[var(--border-subtle)] pt-3">
              <Link
                to="/dashboard"
                onClick={() => setMobileOpen(false)}
                className="flex-1 rounded-xl border border-[var(--border-subtle)] px-4 py-2 text-center text-sm font-semibold text-[var(--text-primary)]"
              >
                Workspace
              </Link>
              <Link
                to="/login"
                onClick={() => setMobileOpen(false)}
                className="flex-1 rounded-full bg-[#164E3D] px-4 py-2 text-center text-sm font-semibold text-white"
              >
                Login
              </Link>
            </div>
          </div>
        </div>
      )}
    </header>
  );
}
