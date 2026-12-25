import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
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
import LoadingIndicator from "../components/LoadingIndicator";
import { BotanicalLeaves } from "../components/BotanicalIllustration";
import { chatApi, documentsApi } from "../api/endpoints";
import { formatUploadDate, mapApiDocumentToUi } from "../utils/documentMapper";
import { useAuth } from "../context/AuthContext";

export default function DashboardPage() {
  const { user } = useAuth();
  const [searchQuery, setSearchQuery] = useState("");
  const [docs, setDocs] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const firstName = user?.full_name?.trim().split(/\s+/)[0] || "there";

  const loadWorkspaceData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [docsRes, sessionsRes] = await Promise.all([
        documentsApi.list({ limit: 50 }),
        chatApi.listSessions(),
      ]);
      setDocs((docsRes.data.items || []).map((item) => mapApiDocumentToUi(item)));
      setSessions(sessionsRes.data.items || []);
    } catch (err) {
      setError(err?.message || "Unable to load dashboard workspace data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadWorkspaceData();
  }, [loadWorkspaceData]);

  const filteredDocs = docs.filter((doc) =>
    doc.title.toLowerCase().includes(searchQuery.toLowerCase())
  );

  const totalPages = docs.reduce((acc, doc) => acc + (doc.pages || 0), 0);

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search your documents..."
    >
      {/* Greeting & Botanical Quote Banner */}
      <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">
            Hello, {firstName}!
          </h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Explore your private documents with the power of grounded AI.
          </p>
        </div>

        <div className="sage-card relative overflow-hidden rounded-2xl px-6 py-4 text-sm italic text-[var(--text-primary)]">
          <BotanicalLeaves className="pointer-events-none absolute -right-2 -bottom-2 h-16 w-20 text-[#164E3D] dark:text-[#DCE9D9]" />
          <span className="relative z-10 font-medium">
            &ldquo;Knowledge is just a question away.&rdquo;
          </span>
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="mt-4 flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {/* Document Statistics */}
      <section className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <StatsCard
          icon={FileText}
          label="My Documents"
          value={String(docs.length)}
          subtitle="Private user-scoped PDFs"
          trend="Authenticated"
          delay={0}
        />
        <StatsCard
          icon={BookOpen}
          label="Pages Extracted"
          value={totalPages.toLocaleString()}
          subtitle="Parsed via PyPDF with page numbers"
          trend="Page-indexed"
          delay={0.06}
        />
        <StatsCard
          icon={MessageSquare}
          label="Saved Chats"
          value={String(sessions.length)}
          subtitle="Persistent RAG conversations"
          trend="MongoDB Atlas"
          delay={0.12}
        />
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

            {loading ? (
              <LoadingIndicator label="Loading documents..." />
            ) : (
              <div className="space-y-3">
                {filteredDocs.slice(0, 4).map((doc) => (
                  <DocumentCard key={doc.id} document={doc} variant="compact" />
                ))}
                {filteredDocs.length === 0 && (
                  <p className="py-6 text-center text-sm text-[var(--text-secondary)]">
                    {docs.length === 0
                      ? "No PDFs uploaded yet. Use the upload card to add your first document."
                      : `No documents match "${searchQuery}".`}
                  </p>
                )}
              </div>
            )}
          </div>

          {/* Recent Conversations */}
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

            {loading ? (
              <LoadingIndicator label="Loading conversations..." />
            ) : sessions.length === 0 ? (
              <p className="py-6 text-center text-sm text-[var(--text-secondary)]">
                No saved conversations yet. Start asking questions in AI Chat.
              </p>
            ) : (
              <div className="space-y-3">
                {sessions.slice(0, 4).map((conv) => (
                  <Link
                    key={conv.id}
                    to={`/chat?session=${conv.id}`}
                    className="flex items-start justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-3.5 transition-all hover:border-[#164E3D]/35 hover:bg-[var(--bg-surface)]"
                  >
                    <div className="flex min-w-0 items-start gap-3">
                      <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                        <MessageSquareText className="h-4 w-4" aria-hidden="true" />
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold">{conv.title}</p>
                        <p className="mt-0.5 truncate text-xs text-[var(--text-secondary)]">
                          {conv.last_message_preview || `${conv.message_count} messages`}
                        </p>
                      </div>
                    </div>
                    <span className="shrink-0 text-[11px] font-medium text-[var(--text-secondary)]">
                      {formatUploadDate(conv.updated_at)}
                    </span>
                  </Link>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Upload PDF Card */}
        <div className="lg:col-span-4">
          <UploadZone
            title="Upload Your PDF"
            subtitle="Extract text, preserve page numbers, and index into your private FAISS store."
            onUploadSuccess={(createdDoc) => {
              setDocs((prev) => [createdDoc, ...prev]);
            }}
          />
        </div>
      </section>
    </DashboardLayout>
  );
}
