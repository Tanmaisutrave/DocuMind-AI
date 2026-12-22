import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BookOpen,
  FileText,
  MessageSquare,
  MessageSquareText,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import StatsCard from "../components/StatsCard";
import DocumentCard from "../components/DocumentCard";
import UploadZone from "../components/UploadZone";
import { BotanicalLeaves } from "../components/BotanicalIllustration";
import {
  DEMO_CONVERSATIONS,
  DEMO_DOCUMENTS,
  DEMO_STATS,
  DEMO_USER,
} from "../data/demoData";

const STAT_ICONS = {
  documents: FileText,
  pages: BookOpen,
  questions: MessageSquare,
};

export default function DashboardPage() {
  const [searchQuery, setSearchQuery] = useState("");

  const filteredDocs = DEMO_DOCUMENTS.filter((doc) =>
    doc.title.toLowerCase().includes(searchQuery.toLowerCase())
  );

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search documents..."
    >
      {/* Greeting & Botanical Quote Banner */}
      <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">
            Hello, {DEMO_USER.firstName}!
          </h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Explore your documents with the power of grounded AI.
          </p>
        </div>

        <div className="sage-card relative overflow-hidden rounded-2xl px-6 py-4 text-sm italic text-[var(--text-primary)]">
          <BotanicalLeaves className="pointer-events-none absolute -right-2 -bottom-2 h-16 w-20 text-[#164E3D] dark:text-[#DCE9D9]" />
          <span className="relative z-10 font-medium">
            &ldquo;Knowledge is just a question away.&rdquo;
          </span>
        </div>
      </section>

      {/* Clear distinction between Demo UI and Live Backend */}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#C99B62]/35 bg-[#C99B62]/10 px-4 py-2 text-xs text-[var(--text-secondary)]">
        <span>
          <strong className="text-[var(--text-primary)]">Demo UI Preview:</strong>{" "}
          Showing sample documents and metrics until backend PDF &amp; RAG routes are connected.
        </span>
        <Link
          to="/settings"
          className="font-semibold text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
        >
          Check API Status →
        </Link>
      </div>

      {/* Document Statistics */}
      <section className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {DEMO_STATS.map((stat, index) => (
          <StatsCard
            key={stat.id}
            icon={STAT_ICONS[stat.id]}
            label={stat.label}
            value={stat.value}
            subtitle={stat.subtitle}
            trend={stat.trend}
            delay={index * 0.06}
          />
        ))}
      </section>

      {/* Main Grid: Recent Documents + Quick Upload + Recent Chats */}
      <section className="mt-6 grid gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-8">
          {/* Recent Documents */}
          <div className="surface-card rounded-2xl p-5 sm:p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-bold">Recent Documents</h2>
              <Link
                to="/documents"
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
              >
                View All
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>

            <div className="space-y-3">
              {filteredDocs.slice(0, 3).map((doc) => (
                <DocumentCard key={doc.id} document={doc} variant="compact" />
              ))}
              {filteredDocs.length === 0 && (
                <p className="py-6 text-center text-sm text-[var(--text-secondary)]">
                  No documents match &ldquo;{searchQuery}&rdquo;.
                </p>
              )}
            </div>
          </div>

          {/* Recent Chat Section */}
          <div className="surface-card rounded-2xl p-5 sm:p-6">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-bold">Recent Conversations</h2>
              <Link
                to="/history"
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#164E3D] hover:underline dark:text-[#DCE9D9]"
              >
                Chat History
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>

            <div className="space-y-3">
              {DEMO_CONVERSATIONS.map((conv) => (
                <Link
                  key={conv.id}
                  to={`/chat?doc=${conv.documentId}`}
                  className="flex items-start justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-3.5 transition-all hover:border-[#164E3D]/35 hover:bg-[var(--bg-surface)]"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                      <MessageSquareText className="h-4 w-4" aria-hidden="true" />
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold">{conv.title}</p>
                      <p className="mt-0.5 truncate text-xs text-[var(--text-secondary)]">
                        {conv.preview}
                      </p>
                    </div>
                  </div>
                  <span className="shrink-0 text-[11px] font-medium text-[var(--text-secondary)]">
                    {conv.updatedAt}
                  </span>
                </Link>
              ))}
            </div>
          </div>
        </div>

        {/* Upload PDF Card */}
        <div className="lg:col-span-4">
          <UploadZone
            title="Upload Your PDF"
            subtitle="Start asking questions about your documents."
          />
        </div>
      </section>
    </DashboardLayout>
  );
}
