import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import {
  ArrowRight,
  BookOpenCheck,
  FileCheck2,
  Files,
  FileText,
  Layers,
  Search,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import Navbar, { BrandLogo } from "../components/Navbar";

const FEATURES = [
  {
    icon: Search,
    title: "Smart Search",
    description:
      "Retrieve exact passages across dense technical PDFs using FAISS semantic similarity.",
  },
  {
    icon: Sparkles,
    title: "Summarize Docs",
    description:
      "Distill lengthy handbooks and research papers into structured takeaways and topics.",
  },
  {
    icon: FileCheck2,
    title: "Source Citations",
    description:
      "Every answer links directly to verified page numbers so you can inspect the source.",
  },
  {
    icon: Files,
    title: "Multiple PDFs",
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
      "Drop your research papers, reports, or textbooks and group them into clean collections.",
  },
  {
    step: "02",
    icon: Layers,
    title: "Semantic Vector Indexing",
    description:
      "Pages are parsed, chunked with page metadata, and indexed in FAISS using Gemini embeddings.",
  },
  {
    step: "03",
    icon: BookOpenCheck,
    title: "Ask & Verify Citations",
    description:
      "Chat in a unified three-panel workspace with instant page-level citations in the PDF viewer.",
  },
];

export default function LandingPage() {
  return (
    <div id="top" className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Navbar />

      {/* Hero Section */}
      <section className="relative overflow-hidden">
        <div className="mx-auto grid max-w-7xl items-center gap-12 px-4 pt-14 pb-20 sm:px-6 lg:grid-cols-12 lg:px-8 lg:pt-20">
          <motion.div
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45 }}
            className="lg:col-span-6"
          >
            <span className="inline-flex items-center gap-2 rounded-full border border-[#164E3D]/20 bg-[var(--bg-sage)]/70 px-3.5 py-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
              Powered by Google Gemini &amp; FAISS
            </span>

            <h1 className="font-editorial mt-6 text-5xl leading-[1.06] tracking-tight sm:text-6xl lg:text-[64px]">
              Your Documents.
              <br />
              Your Knowledge.
              <br />
              <span className="text-[#C99B62]">One AI.</span>
            </h1>

            <p className="mt-5 max-w-xl text-base leading-relaxed text-[var(--text-secondary)] sm:text-lg">
              An intelligent RAG-powered document workspace to search, summarize,
              and interrogate your PDFs with verifiable page citations.
            </p>

            <div className="mt-8 flex flex-wrap items-center gap-3.5">
              <Link
                to="/register"
                className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-6 py-3 text-sm font-semibold text-white shadow-sm transition-all hover:bg-[#113D30]"
              >
                Get Started
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/documents"
                className="inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-6 py-3 text-sm font-semibold text-[var(--text-primary)] transition-colors hover:border-[#164E3D]/40 hover:bg-[var(--bg-sage)]/35"
              >
                <UploadCloud className="h-4 w-4 text-[#164E3D] dark:text-[#C99B62]" aria-hidden="true" />
                Upload PDFs
              </Link>
            </div>
          </motion.div>

          {/* Clean architectural workspace preview card */}
          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, delay: 0.1 }}
            className="lg:col-span-6"
          >
            <div className="surface-card relative overflow-hidden rounded-3xl p-5 sm:p-7">
              <div className="flex items-center justify-between border-b border-[var(--border-subtle)] pb-4">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#164E3D] text-white">
                    <FileText className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-sm font-bold">Machine Learning Notes.pdf</p>
                    <p className="text-xs text-[var(--text-secondary)]">
                      248 pages · FAISS Indexed
                    </p>
                  </div>
                </div>
                <span className="rounded-full bg-[var(--bg-sage)] px-3 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                  3 Citations Found
                </span>
              </div>

              <div className="mt-5 space-y-3.5">
                <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-[#164E3D] px-4 py-2.5 text-xs font-medium text-white">
                  What are the key findings of this research paper?
                </div>

                <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 p-4 text-xs leading-relaxed">
                  <p className="font-semibold text-[var(--text-primary)]">
                    Grounded answer from indexed passages:
                  </p>
                  <ul className="mt-2 space-y-1.5 text-[var(--text-secondary)]">
                    <li>• Improved model accuracy by 15% with automated features</li>
                    <li>• Stronger generalization on large benchmark datasets</li>
                    <li>• Real-world vision and retrieval applications</li>
                  </ul>
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {["Page 3", "Page 7", "Page 12"].map((pg) => (
                      <span
                        key={pg}
                        className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]"
                      >
                        {pg}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* Feature Cards */}
      <section id="features" className="mx-auto max-w-7xl px-4 py-10 sm:px-6 lg:px-8">
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map(({ icon: Icon, title, description }, idx) => (
            <motion.div
              key={title}
              initial={{ opacity: 0, y: 12 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ duration: 0.35, delay: idx * 0.06 }}
              className="surface-card rounded-2xl p-6"
            >
              <div className="mb-4 flex h-11 w-11 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                <Icon className="h-5 w-5" aria-hidden="true" />
              </div>
              <h2 className="text-base font-bold text-[var(--text-primary)]">{title}</h2>
              <p className="mt-1.5 text-sm leading-relaxed text-[var(--text-secondary)]">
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
            Workflow
          </p>
          <h2 className="font-editorial mt-2 text-3xl sm:text-4xl">
            From raw PDFs to verified insights in three steps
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

      {/* Footer */}
      <footer className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)]">
        <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 px-4 py-10 sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <div>
            <BrandLogo />
            <p className="mt-2 text-xs text-[var(--text-secondary)]">
              AI-powered document intelligence with Gemini &amp; FAISS.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-6 text-sm text-[var(--text-secondary)]">
            <Link to="/dashboard" className="hover:text-[var(--text-primary)]">
              Dashboard Preview
            </Link>
            <Link to="/chat" className="hover:text-[var(--text-primary)]">
              AI Workspace
            </Link>
            <Link to="/login" className="hover:text-[var(--text-primary)]">
              Login
            </Link>
            <Link to="/register" className="hover:text-[var(--text-primary)]">
              Create Account
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
