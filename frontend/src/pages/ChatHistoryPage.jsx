import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, History, MessageSquareText, Trash2 } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import ConfirmationModal from "../components/ConfirmationModal";
import { DEMO_CONVERSATIONS } from "../data/demoData";

export default function ChatHistoryPage() {
  const [conversations, setConversations] = useState(DEMO_CONVERSATIONS);
  const [searchQuery, setSearchQuery] = useState("");
  const [toDelete, setToDelete] = useState(null);

  const filtered = useMemo(
    () =>
      conversations.filter(
        (c) =>
          c.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
          c.documentTitle.toLowerCase().includes(searchQuery.toLowerCase())
      ),
    [conversations, searchQuery]
  );

  const handleDelete = () => {
    if (!toDelete) return;
    setConversations((prev) => prev.filter((c) => c.id !== toDelete.id));
    setToDelete(null);
  };

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search past conversations..."
    >
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">Chat History</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Revisit previous AI Q&amp;A sessions and jump straight back to cited passages.
        </p>
      </div>

      <div className="mt-6 space-y-3">
        {filtered.length > 0 ? (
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
                    {conv.documentTitle} · {conv.messageCount} messages · {conv.updatedAt}
                  </p>
                  <p className="mt-1.5 line-clamp-1 text-xs text-[var(--text-secondary)]">
                    {conv.preview}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 self-end sm:self-center">
                <Link
                  to={`/chat?doc=${conv.documentId}`}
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
            title="No matching conversations"
            description="No saved chats matched your search query."
            actionLabel="Show All"
            onAction={() => setSearchQuery("")}
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(toDelete)}
        destructive
        title="Delete Conversation"
        message={`Delete "${toDelete?.title}" from this preview history?`}
        confirmLabel="Delete"
        onConfirm={handleDelete}
        onCancel={() => setToDelete(null)}
      />
    </DashboardLayout>
  );
}
