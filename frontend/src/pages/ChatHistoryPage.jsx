import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  History,
  MessageSquareText,
  RefreshCw,
  Trash2,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import LoadingIndicator from "../components/LoadingIndicator";
import ConfirmationModal from "../components/ConfirmationModal";
import { chatApi } from "../api/endpoints";
import { formatUploadDate } from "../utils/documentMapper";

export default function ChatHistoryPage() {
  const [conversations, setConversations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [toDelete, setToDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const fetchSessions = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const { data } = await chatApi.listSessions();
      setConversations(data.items || []);
    } catch (err) {
      setError(err?.message || "Failed to load saved conversations.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchSessions();
  }, [fetchSessions]);

  const filtered = useMemo(
    () =>
      conversations.filter(
        (c) =>
          c.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
          (c.last_message_preview || "")
            .toLowerCase()
            .includes(searchQuery.toLowerCase())
      ),
    [conversations, searchQuery]
  );

  const handleDelete = async () => {
    if (!toDelete) return;
    setDeleting(true);
    try {
      await chatApi.deleteSession(toDelete.id);
      setConversations((prev) => prev.filter((c) => c.id !== toDelete.id));
      setToDelete(null);
    } catch (err) {
      setError(err?.message || "Failed to delete conversation.");
      setToDelete(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search saved conversations..."
    >
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">Chat History</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Revisit your persisted AI Q&amp;A sessions and restore cited passages.
          </p>
        </div>

        <button
          type="button"
          onClick={fetchSessions}
          className="inline-flex items-center gap-1.5 self-start rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-4 flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-4 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      <div className="mt-6 space-y-3">
        {loading ? (
          <LoadingIndicator label="Loading saved conversations..." variant="page" />
        ) : filtered.length > 0 ? (
          filtered.map((conv) => (
            <div
              key={conv.id}
              className="surface-card flex flex-col justify-between gap-4 rounded-2xl p-5 sm:flex-row sm:items-center"
            >
              <div className="flex min-w-0 items-start gap-3.5">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                  <MessageSquareText className="h-5 w-5" aria-hidden="true" />
                </span>
                <div className="min-w-0">
                  <h2 className="truncate text-base font-bold">{conv.title}</h2>
                  <p className="mt-0.5 text-xs font-medium text-[#C99B62]">
                    {conv.message_count} messages · Updated{" "}
                    {formatUploadDate(conv.updated_at)}
                  </p>
                  {conv.last_message_preview && (
                    <p className="mt-1.5 line-clamp-1 text-xs text-[var(--text-secondary)]">
                      {conv.last_message_preview}
                    </p>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2 self-end sm:self-center">
                <Link
                  to={`/chat?session=${conv.id}`}
                  className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#113D30]"
                >
                  Open Chat
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
                <button
                  type="button"
                  onClick={() => setToDelete(conv)}
                  className="rounded-xl border border-[var(--border-subtle)] p-2 text-[var(--text-secondary)] hover:bg-red-500/10 hover:text-red-600"
                  aria-label={`Delete conversation ${conv.title}`}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          ))
        ) : (
          <EmptyState
            icon={History}
            title={
              searchQuery ? "No matching conversations" : "No saved conversations yet"
            }
            description={
              searchQuery
                ? "No saved chats matched your search query."
                : "Start a conversation in AI Chat to save questions, grounded answers, and citations."
            }
            actionLabel={searchQuery ? "Show All" : undefined}
            onAction={() => setSearchQuery("")}
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(toDelete)}
        destructive
        title="Delete Conversation"
        message={`Permanently delete "${toDelete?.title}" and all of its messages?`}
        confirmLabel={deleting ? "Deleting..." : "Delete"}
        onConfirm={handleDelete}
        onCancel={() => !deleting && setToDelete(null)}
      />
    </DashboardLayout>
  );
}
