import { NavLink, useNavigate } from "react-router-dom";
import {
  FileText,
  FolderKanban,
  GitCompareArrows,
  History,
  LayoutDashboard,
  LogOut,
  MessageSquareText,
  BookOpen,
  Settings,
  Sparkles,
  UserCircle,
  X,
} from "lucide-react";
import { BrandLogo } from "./Navbar";
import { useAuth } from "../context/AuthContext";

const NAV_ITEMS = [
  { label: "Dashboard", to: "/dashboard", icon: LayoutDashboard },
  { label: "My Documents", to: "/documents", icon: FileText },
  { label: "AI Chat", to: "/chat", icon: MessageSquareText },
  { label: "Compare PDFs", to: "/compare", icon: GitCompareArrows },
  { label: "PDF Viewer", to: "/viewer", icon: BookOpen },
  { label: "Summaries", to: "/summaries", icon: Sparkles },
  { label: "Collections", to: "/collections", icon: FolderKanban },
  { label: "Chat History", to: "/history", icon: History },
  { label: "Settings", to: "/settings", icon: Settings },
  { label: "Profile", to: "/profile", icon: UserCircle },
];

export default function Sidebar({ mobileOpen, onClose }) {
  const navigate = useNavigate();
  const { logout } = useAuth();

  const handleLogout = async () => {
    await logout();
    if (onClose) onClose();
    navigate("/login", { replace: true });
  };

  const navContent = (
    <div className="relative flex h-full w-64 flex-col justify-between overflow-hidden bg-[var(--bg-sidebar)] px-4 py-6 text-white">
      <div className="relative z-10">
        <div className="mb-8 flex items-center justify-between px-2">
          <BrandLogo inverted />
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-white/80 hover:bg-white/10 hover:text-white lg:hidden"
              aria-label="Close navigation sidebar"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        <nav aria-label="Workspace navigation" className="space-y-1.5">
          {NAV_ITEMS.map(({ label, to, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={onClose}
              className={({ isActive }) =>
                `group flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition-all ${
                  isActive
                    ? "bg-[#226B55] text-white shadow-sm ring-1 ring-white/15"
                    : "text-[#DCE9D9]/85 hover:bg-white/10 hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0 opacity-90" aria-hidden="true" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="relative z-10 border-t border-white/15 pt-4">
        <button
          type="button"
          onClick={handleLogout}
          className="flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium text-[#DCE9D9]/90 transition-colors hover:bg-white/10 hover:text-white"
        >
          <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>Logout</span>
        </button>
      </div>

      {/* Subtle botanical silhouette accent matching reference design */}
      <svg
        aria-hidden="true"
        viewBox="0 0 220 140"
        className="pointer-events-none absolute -bottom-2 -left-4 h-32 w-48 text-[#DCE9D9]/[0.07]"
        fill="currentColor"
      >
        <path d="M25 140C35 95 72 62 125 48C105 88 74 118 25 140Z" />
        <path d="M75 140C92 108 130 85 182 82C155 112 118 132 75 140Z" />
      </svg>
    </div>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <aside className="hidden shrink-0 lg:block" aria-label="Primary sidebar">
        <div className="sticky top-0 h-screen">{navContent}</div>
      </aside>

      {/* Mobile & tablet drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true">
          <div
            className="fixed inset-0 bg-black/45 backdrop-blur-xs"
            onClick={onClose}
            aria-hidden="true"
          />
          <div className="relative z-10 h-full">{navContent}</div>
        </div>
      )}
    </>
  );
}
