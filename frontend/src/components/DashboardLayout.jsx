import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Bell, Menu, Moon, Sun } from "lucide-react";
import Sidebar from "./Sidebar";
import SearchBar from "./SearchBar";
import { useTheme } from "../context/ThemeContext";
import { useAuth } from "../context/AuthContext";

function getUserDisplayParts(user) {
  const fullName = user?.full_name?.trim() || "User";
  const parts = fullName.split(/\s+/);
  const firstName = parts[0] || "User";
  const initials =
    parts.length >= 2
      ? `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
      : fullName.slice(0, 2).toUpperCase();
  return { firstName, initials };
}

export default function DashboardLayout({
  children,
  searchQuery = "",
  onSearchChange,
  searchPlaceholder = "Search documents, topics, or citations...",
  fullBleed = false,
}) {
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const { resolvedTheme, toggleTheme } = useTheme();
  const { user } = useAuth();
  const navigate = useNavigate();

  const { firstName, initials } = getUserDisplayParts(user);

  const handleGlobalSearchSubmit = (value) => {
    if (onSearchChange) {
      onSearchChange(value);
      return;
    }
    navigate(`/documents?q=${encodeURIComponent(value)}`);
  };

  return (
    <div className="flex min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Sidebar mobileOpen={mobileNavOpen} onClose={() => setMobileNavOpen(false)} />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)]/90 backdrop-blur-md">
          <div className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-primary)] lg:hidden"
                aria-label="Open navigation menu"
              >
                <Menu className="h-5 w-5" />
              </button>

              <div className="w-full max-w-md">
                <SearchBar
                  value={searchQuery}
                  onChange={onSearchChange}
                  onSubmit={handleGlobalSearchSubmit}
                  placeholder={searchPlaceholder}
                />
              </div>
            </div>

            <div className="flex items-center gap-2.5 sm:gap-3">
              <button
                type="button"
                onClick={toggleTheme}
                className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
                aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} theme`}
                title="Toggle appearance"
              >
                {resolvedTheme === "dark" ? (
                  <Sun className="h-4 w-4 text-[#C99B62]" aria-hidden="true" />
                ) : (
                  <Moon className="h-4 w-4" aria-hidden="true" />
                )}
              </button>

              <Link
                to="/history"
                className="relative inline-flex h-10 w-10 items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
                aria-label="Chat history"
                title="Chat history"
              >
                <Bell className="h-4 w-4" aria-hidden="true" />
                <span className="absolute top-2.5 right-2.5 h-2 w-2 rounded-full bg-[#C99B62]" />
              </Link>

              <Link
                to="/profile"
                className="inline-flex items-center gap-2.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-1.5 pr-3.5 pl-1.5 transition-colors hover:border-[#164E3D]/40"
              >
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#164E3D] text-xs font-bold text-white">
                  {initials}
                </span>
                <span className="hidden text-sm font-semibold sm:inline">
                  {firstName}
                </span>
              </Link>
            </div>
          </div>
        </header>

        <main
          className={
            fullBleed
              ? "flex-1 p-4 sm:p-5 lg:p-6"
              : "mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8"
          }
        >
          {children}
        </main>
      </div>
    </div>
  );
}
