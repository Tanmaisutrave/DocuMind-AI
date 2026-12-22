import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  ArrowRight,
  BookOpenCheck,
  FileCheck2,
  Files,
  Layers,
  PlayCircle,
  Search,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import Navbar, { BrandLogo } from "../components/Navbar";
import {
  BotanicalLeaves,
  HeroDocumentIllustration,
} from "../components/BotanicalIllustration";

const FEATURES = [
  {
    icon: Search,
    title: "Smart Search",
    subtitle: "Find answers instantly",
    description:
      "Retrieve exact passages across dense PDFs using FAISS semantic vector search.",
  },
  {
    icon: Sparkles,
    title: "Summarize Documents",
    subtitle: "Get key insights",
    description:
      "Distill lengthy handbooks and research papers into structured takeaways and topics.",
  },
  {
    icon: FileCheck2,
    title: "Source Citations",
    subtitle: "Verify information",
    description:
      "Every generated answer links directly to verified page numbers in your PDFs.",
  },
  {
    icon: Files,
    title: "Multiple PDFs",
    subtitle: "Search across files",
    description:
      "Organize documents into collections and query across entire knowledge libraries.",
  },
];

const STEPS = [
  {
    step: "01",
    icon: UploadCloud,
    title: "Upload & Organize PDFs",
    description:
      "Drop your research papers, reports, or handbooks and group them into focused collections.",
  },
  {
    step: "02",
    icon: Layers,
    title: "Semantic Vector Indexing",
    description:
      "Pages are parsed with page metadata and indexed into FAISS using Gemini embeddings.",
  },
  {
    step: "03",
    icon: BookOpenCheck,
    title: "Ask & Verify Citations",
    description:
      "Converse in a unified AI workspace where every claim jumps straight to the cited PDF page.",
  },
];

export default function LandingPage() {
  return (
    <div id="top" className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      {/* Hero Section */}
      <section className="relative overflow-hidden">
        <div className="mx-auto grid max-w-7xl items-center gap-12 px-4 pt-12 pb-16 sm:px-6 lg:grid-cols-12 lg:px-8 lg:pt-18 lg:pb-20">
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45 }}
            className="lg:col-span-6"
          >
            <h1 className="font-editorial text-5xl leading-[1.05] sm:text-6xl lg:text-[64px]">
              Your Documents.
              <br />
              Your Knowledge.
              <br />
              <span className="text-[#C99B62]">One AI.</span>
            </h1>

            <p className="mt-5 max-w-xl text-base leading-relaxed text-[var(--text-secondary)] sm:text-lg">
              An intelligent RAG-powered document assistant to search, understand,
              summarize, and explore your PDFs with verifiable page citations.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <Link
                to="/register"
                className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-6 py-3 text-sm font-semibold text-white shadow-sm transition-all hover:bg-[#113D30]"
              >
                Get Started
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <a
                href="#how-it-works"
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-6 py-3 text-sm font-semibold text-[var(--text-primary)] transition-colors hover:border-[#164E3D]/40 hover:bg-[var(--bg-sage)]/40"
              >
                <PlayCircle className="h-4 w-4 text-[#164E3D] dark:text-[#C99B62]" aria-hidden="true" />
                Learn More
              </a>
            </div>
          </motion.div>

          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.08 }}
            className="lg:col-span-6"
          >
            <HeroDocumentIllustration />
          </motion.div>
        </div>
      </section>

      {/* Four Feature Cards matching reference bottom strip */}
      <section id="features" className="mx-auto max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map(({ icon: Icon, title, subtitle, description }, idx) => (
            <motion.div
              key={title}
              initial={{ opacity: 0, y: 12 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.35, delay: idx * 0.06 }}
              className="surface-card rounded-2xl p-5 transition-transform duration-200 hover:-translate-y-0.5"
            >
              <div className="mb-3.5 flex h-11 w-11 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                <Icon className="h-5 w-5" aria-hidden="true" />
              </div>
              <h2 className="text-base font-bold text-[var(--text-primary)]">{title}</h2>
              <p className="mt-0.5 text-xs font-semibold text-[#C99B62]">{subtitle}</p>
              <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
                {description}
              </p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="mb-10 max-w-2xl">
          <p className="text-xs font-bold uppercase tracking-widest text-[#C99B62]">
            How It Works
          </p>
          <h2 className="font-editorial mt-2 text-3xl sm:text-4xl">
            From raw PDFs to verified insights in three calm steps
          </h2>
        </div>

        <div className="grid gap-6 md:grid-cols-3">
          {STEPS.map(({ step, icon: Icon, title, description }) => (
            <div key={step} className="surface-card rounded-2xl p-6">
              <div className="flex items-center justify-between">
                <span className="font-editorial text-3xl text-[#C99B62]">{step}</span>
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                  <Icon className="h-5 w-5" aria-hidden="true" />
                </span>
              </div>
              <h3 className="mt-4 text-base font-bold">{title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
                {description}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* About / Botanical Intelligence Band */}
      <section id="about" className="mx-auto max-w-7xl px-4 pb-16 sm:px-6 lg:px-8">
        <div className="sage-card relative overflow-hidden rounded-3xl p-8 sm:p-10">
          <BotanicalLeaves className="pointer-events-none absolute -right-4 -bottom-4 h-36 w-44 text-[#164E3D] dark:text-[#DCE9D9]" />
          <div className="relative z-10 flex flex-col justify-between gap-6 md:flex-row md:items-center">
            <div className="max-w-2xl">
              <p className="text-xs font-bold uppercase tracking-widest text-[#164E3D] dark:text-[#C99B62]">
                About DocuMind AI
              </p>
              <h2 className="font-editorial mt-2 text-3xl sm:text-4xl">
                Built for clarity, provenance, and focused reading
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
                Instead of opaque answers, DocuMind AI pairs Google Gemini with local FAISS
                vector retrieval and page-anchored PDF inspection so every answer remains traceable.
              </p>
            </div>
            <Link
              to="/dashboard"
              className="inline-flex shrink-0 items-center gap-2 self-start rounded-full bg-[#164E3D] px-6 py-3 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] md:self-center"
            >
              Explore Workspace
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 px-4 py-10 sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <div>
            <BrandLogo />
            <p className="mt-2 text-xs text-[var(--text-secondary)]">
              Botanical Document Intelligence powered by Gemini &amp; FAISS.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-6 text-sm text-[var(--text-secondary)]">
            <Link to="/dashboard" className="hover:text-[var(--text-primary)]">
              Dashboard
            </Link>
            <Link to="/documents" className="hover:text-[var(--text-primary)]">
              Library
            </Link>
            <Link to="/chat" className="hover:text-[var(--text-primary)]">
              AI Workspace
            </Link>
            <Link to="/login" className="hover:text-[var(--text-primary)]">
              Login
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
