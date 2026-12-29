import { Link, useLocation } from "react-router-dom";
import {
  ArrowRight,
  ArrowUp,
  BookOpen,
  BookOpenCheck,
  FileText,
  FolderKanban,
  GitCompareArrows,
  Info,
  Layers,
  LayoutDashboard,
  Leaf,
  LogIn,
  MessageSquareText,
  Settings,
  Sparkles,
  UserCircle,
  UserPlus,
} from "lucide-react";
import { BotanicalLeaves } from "./BotanicalIllustration";
import { useAuth } from "../context/AuthContext";

const FOOTER_COLUMNS = [
  {
    id: "footer-product",
    title: "Product",
    links: [
      { label: "Features", to: "#features", icon: Sparkles, isAnchor: true },
      { label: "How It Works", to: "#how-it-works", icon: Layers, isAnchor: true },
      { label: "AI Workspace", to: "/chat", icon: MessageSquareText, protected: true },
      { label: "Document Library", to: "/documents", icon: FileText, protected: true },
    ],
  },
  {
    id: "footer-explore",
    title: "Explore",
    links: [
      { label: "Dashboard", to: "/dashboard", icon: LayoutDashboard, protected: true },
      { label: "AI Chat", to: "/chat", icon: MessageSquareText, protected: true },
      { label: "AI Summaries & Insights", to: "/summaries", icon: Sparkles, protected: true },
      { label: "Compare PDFs", to: "/compare", icon: GitCompareArrows, protected: true },
    ],
  },
  {
    id: "footer-resources",
    title: "Resources",
    links: [
      { label: "PDF Viewer", to: "/viewer", icon: BookOpen, protected: true },
      { label: "Collections", to: "/collections", icon: FolderKanban, protected: true },
      { label: "About", to: "#about", icon: Info, isAnchor: true },
    ],
  },
  {
    id: "footer-account",
    title: "Account",
    links: [
      { label: "Login", to: "/login", icon: LogIn },
      { label: "Register", to: "/register", icon: UserPlus },
      { label: "Profile", to: "/profile", icon: UserCircle, protected: true },
      { label: "Settings", to: "/settings", icon: Settings, protected: true },
    ],
  },
];

export default function Footer() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  const isLanding = location.pathname === "/";
  const currentYear = new Date().getFullYear();

  const handleLinkAction = (item) => {
    const label = item.label;
    const isProtectedHint = Boolean(item.protected && !isAuthenticated);
    const title = isProtectedHint
      ? `${label} (sign in required)`
      : undefined;

    const iconClass =
      "h-3.5 w-3.5 shrink-0 text-[#C99B62] transition-transform duration-150 group-hover:scale-105";
    const linkClass =
      "group inline-flex items-center gap-2 text-sm text-[var(--text-secondary)] transition-all duration-150 hover:translate-x-0.5 hover:text-[#164E3D] focus-visible:rounded-md dark:hover:text-[#F4F1E6]";
    const Icon = item.icon;

    if (item.isAnchor && isLanding) {
      return (
        <a href={item.to} className={linkClass}>
          <Icon className={iconClass} aria-hidden="true" />
          <span>{label}</span>
        </a>
      );
    }

    const target = item.isAnchor ? `/${item.to}` : item.to;

    return (
      <Link to={target} className={linkClass} title={title}>
        <Icon className={iconClass} aria-hidden="true" />
        <span>{label}</span>
      </Link>
    );
  };

  return (
    <footer
      aria-label="Site footer"
      className="relative overflow-hidden border-t border-[var(--border-subtle)] bg-[var(--bg-surface)]"
    >
      {/* Subtle ambient botanical texture */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-48 bg-gradient-to-b from-[var(--bg-sage)]/25 to-transparent"
      />
      <BotanicalLeaves className="pointer-events-none absolute -bottom-6 -left-6 h-44 w-56 rotate-12 text-[#164E3D]/45 dark:text-[#DCE9D9]/25" />

      <div className="relative z-10 mx-auto max-w-7xl px-4 pt-14 pb-10 sm:px-6 lg:px-8 lg:pt-20 lg:pb-12">
        {/* Call-To-Action Panel */}
        <div className="relative mb-14 overflow-hidden rounded-2xl border border-[#164E3D]/15 bg-[#164E3D] px-6 py-8 text-white sm:px-10 sm:py-10 lg:mb-16 dark:border-[#274034] dark:bg-[#0B261E]">
          <BotanicalLeaves className="pointer-events-none absolute -right-4 -bottom-6 h-44 w-52 text-[#DCE9D9]/35" />

          <div className="relative z-10 flex flex-col justify-between gap-6 lg:flex-row lg:items-center lg:gap-10">
            <div className="max-w-2xl">
              <p className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-[0.16em] text-[#DCE9D9]">
                <Leaf className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                DocuMind AI Workspace
              </p>
              <h2 className="font-editorial mt-2.5 text-2xl leading-tight text-white sm:text-3xl lg:text-[34px]">
                Make every document easier to understand.
              </h2>
              <p className="mt-2.5 text-sm leading-relaxed text-[#DCE9D9]/90 sm:text-base">
                Upload your PDFs, uncover important insights, and explore your documents
                with AI-powered intelligence.
              </p>
            </div>

            <div className="shrink-0">
              <Link
                to="/chat"
                title={
                  !isAuthenticated
                    ? "Sign in to access the AI Workspace"
                    : "Open AI Workspace"
                }
                className="inline-flex items-center gap-2 rounded-full bg-[#F7F5EC] px-6 py-3 text-sm font-semibold text-[#164E3D] transition-all duration-150 hover:bg-[#DCE9D9] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#C99B62]"
              >
                Explore Workspace
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>
          </div>
        </div>

        {/* Brand Presentation + Four Responsive Navigation Columns */}
        <div className="grid grid-cols-1 gap-12 border-b border-[var(--border-subtle)] pb-12 lg:grid-cols-12 lg:gap-10 lg:pb-14">
          {/* Brand Column */}
          <div className="lg:col-span-4">
            <Link
              to="/"
              className="inline-flex items-center gap-3 focus-visible:rounded-xl"
              aria-label="DocuMind AI Home"
            >
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#164E3D] text-[#F7F5EC] ring-1 ring-[#C99B62]/30 transition-transform duration-200 hover:scale-105">
                <BookOpenCheck className="h-6 w-6" aria-hidden="true" />
              </span>
              <span className="text-xl font-bold tracking-tight text-[var(--text-primary)]">
                DocuMind <span className="font-semibold text-[#C99B62]">AI</span>
              </span>
            </Link>

            <p className="mt-4 text-sm font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              Botanical Document Intelligence powered by Gemini &amp; FAISS.
            </p>

            <p className="mt-2.5 max-w-sm text-sm leading-relaxed text-[var(--text-secondary)]">
              Understand dense PDFs effortlessly through FAISS semantic search,
              structured AI summaries, and citation-grounded conversations linked to
              verified source pages.
            </p>

            <div className="mt-5 flex flex-wrap items-center gap-2 text-xs text-[var(--text-secondary)]">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1 font-medium">
                <Sparkles className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
                Gemini Intelligence
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-1 font-medium">
                <Layers className="h-3 w-3 text-[#164E3D] dark:text-[#DCE9D9]" aria-hidden="true" />
                FAISS Retrieval
              </span>
            </div>
          </div>

          {/* Navigation Columns: 4 cols desktop, 2 cols tablet, stacked mobile */}
          <div className="grid grid-cols-1 gap-8 sm:grid-cols-2 lg:col-span-8 lg:grid-cols-4 lg:gap-8">
            {FOOTER_COLUMNS.map((column) => (
              <nav key={column.id} aria-labelledby={column.id}>
                <h3
                  id={column.id}
                  className="text-xs font-bold uppercase tracking-[0.14em] text-[#164E3D] dark:text-[#D5A86E]"
                >
                  {column.title}
                </h3>
                <ul className="mt-4 space-y-3">
                  {column.links.map((item) => (
                    <li key={`${column.id}-${item.label}`}>
                      {handleLinkAction(item)}
                    </li>
                  ))}
                </ul>
              </nav>
            ))}
          </div>
        </div>

        {/* Bottom Bar */}
        <div className="flex flex-col items-start justify-between gap-4 pt-8 text-xs text-[var(--text-secondary)] sm:flex-row sm:items-center">
          <p>
            &copy; {currentYear}{" "}
            <span className="font-semibold text-[var(--text-primary)]">
              DocuMind AI
            </span>
            . All rights reserved.
          </p>

          <div className="flex flex-wrap items-center gap-5">
            <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
              <Leaf className="h-3.5 w-3.5 text-[#164E3D] dark:text-[#C99B62]" aria-hidden="true" />
              Page-verified PDF RAG workspace
            </span>

            {isLanding && (
              <a
                href="#top"
                className="inline-flex items-center gap-1 font-medium text-[#164E3D] transition-colors hover:text-[#113D30] focus-visible:rounded-md dark:text-[#DCE9D9] dark:hover:text-white"
              >
                Back to top
                <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
              </a>
            )}
          </div>
        </div>
      </div>
    </footer>
  );
}
