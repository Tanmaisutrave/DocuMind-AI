import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  BookOpen,
  Check,
  CheckSquare,
  Columns3,
  FileText,
  Globe,
  History,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import ChatMessage from "../components/ChatMessage";
import ChatInput from "../components/ChatInput";
import SourceCitation from "../components/SourceCitation";
import LoadingIndicator from "../components/LoadingIndicator";
import EmptyState from "../components/EmptyState";
import ConfirmationModal from "../components/ConfirmationModal";
import { chatApi, documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";
import {
  applyFailedChatTurn,
  applySuccessfulChatTurn,
  buildOptimisticUserMessage,
  createSubmissionLock,
  formatChatErrorMessage,
  isDailyQuotaError,
  prepareMessagesForRetry,
  revertCanceledChatTurn,
} from "../utils/chatSubmitState";

const LAYOUT_PRESETS = [
  { id: "balanced", label: "Balanced" },
  { id: "reader", label: "Focus PDF" },
  { id: "chat", label: "Focus Chat" },
];

function mapSessionMessageToUi(msg) {
  const mappedCitations = (msg.citations || []).map((cit, idx) => ({
    id: `msg-${msg.id}-cit-${cit.chunk_id}-${idx}`,
    documentId: cit.document_id,
    documentTitle: cit.original_filename,
    page: cit.page_number,
    chunkId: cit.chunk_id,
    snippet: cit.relevant_excerpt,
  }));

  return {
    id: `msg-${msg.id}`,
    role: msg.role,
    timestamp: new Date(msg.created_at).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    }),
    content: msg.content,
    citations: mappedCitations,
    model: msg.model_name,
    insufficientContext: Boolean(msg.insufficient_context),
  };
}

export default function AIChatWorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const requestedDocId = searchParams.get("doc") || "";
  const requestedSessionId = searchParams.get("session") || "";
  const requestedQuestion = searchParams.get("q") || "";
  const autoSubmittedRef = useRef(false);

  // Documents state
  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [docsError, setDocsError] = useState("");
  const [docDetailsById, setDocDetailsById] = useState({});
  const [indexingDocId, setIndexingDocId] = useState("");
  const [selectedDocIds, setSelectedDocIds] = useState([]);
  const [askAllMode, setAskAllMode] = useState(false);
  const [activePdfId, setActivePdfId] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [activeCitation, setActiveCitation] = useState(null);

  // Persistent chat sessions state
  const [sessions, setSessions] = useState([]);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [sessionsError, setSessionsError] = useState("");
  const [activeSessionId, setActiveSessionId] = useState(requestedSessionId);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [renamingId, setRenamingId] = useState("");
  const [renameDraft, setRenameDraft] = useState("");
  const [sessionToDelete, setSessionToDelete] = useState(null);
  const [deletingSession, setDeletingSession] = useState(false);

  // Conversation messages state
  const [messages, setMessages] = useState([]);
  const [asking, setAsking] = useState(false);
  const [chatError, setChatError] = useState("");
  const [lastFailedQuestion, setLastFailedQuestion] = useState("");
  const [lastFailedUserId, setLastFailedUserId] = useState("");
  const submissionLockRef = useRef(null);
  if (submissionLockRef.current === null) {
    submissionLockRef.current = createSubmissionLock();
  }
  const activeChatControllerRef = useRef(null);

  // Layout state
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [leftSection, setLeftSection] = useState("docs"); // "docs" | "chats"
  const [layoutPreset, setLayoutPreset] = useState("balanced");
  const [compactTab, setCompactTab] = useState("chat");
  const [docSearch, setDocSearch] = useState("");

  const messagesEndRef = useRef(null);

  const loadDocumentPages = useCallback(
    async (docId) => {
      if (!docId || docDetailsById[docId]) return;
      try {
        const { data } = await documentsApi.get(docId);
        const mapped = mapApiDocumentToUi(data.document, data.pages);
        setDocDetailsById((prev) => ({ ...prev, [docId]: mapped }));
      } catch {
        // Keep metadata fallback
      }
    },
    [docDetailsById]
  );

  const fetchDocuments = useCallback(async () => {
    setLoadingDocs(true);
    setDocsError("");
    try {
      const { data } = await documentsApi.list({ limit: 100 });
      const mapped = (data.items || []).map((item) => mapApiDocumentToUi(item));
      setDocuments(mapped);

      const indexedDocs = mapped.filter((d) => d.isIndexed);
      const preferredDoc =
        mapped.find((d) => d.id === requestedDocId) ||
        indexedDocs[0] ||
        mapped[0] ||
        null;

      if (preferredDoc) {
        setActivePdfId((prev) => prev || preferredDoc.id);
      }

      if (indexedDocs.length > 0) {
        const initialSelection =
          requestedDocId && indexedDocs.some((d) => d.id === requestedDocId)
            ? [requestedDocId]
            : [indexedDocs[0].id];
        setSelectedDocIds((prev) => (prev.length > 0 ? prev : initialSelection));
      } else {
        setSelectedDocIds([]);
      }
    } catch (err) {
      setDocsError(err?.message || "Unable to load your uploaded documents.");
    } finally {
      setLoadingDocs(false);
    }
  }, [requestedDocId]);

  const loadSessionMessages = useCallback(
    async (sessionId) => {
      if (activeChatControllerRef.current) {
        activeChatControllerRef.current.abort();
        activeChatControllerRef.current = null;
      }
      if (!sessionId) {
        setMessages([]);
        return;
      }
      setLoadingMessages(true);
      setChatError("");
      setLastFailedQuestion("");
      setLastFailedUserId("");
      try {
        const { data } = await chatApi.getSession(sessionId);
        const uiMessages = (data.messages || []).map(mapSessionMessageToUi);
        setMessages(uiMessages);
        setActiveSessionId(sessionId);

        // Focus the most recent citation's PDF page if available
        const allCits = uiMessages.flatMap((m) => m.citations || []);
        if (allCits.length > 0) {
          const lastCit = allCits[allCits.length - 1];
          setActiveCitation(lastCit);
          if (lastCit.documentId) {
            setActivePdfId(lastCit.documentId);
            loadDocumentPages(lastCit.documentId);
          }
          setCurrentPage(lastCit.page);
        } else {
          setActiveCitation(null);
        }
      } catch (err) {
        setChatError(err?.message || "Failed to load conversation messages.");
      } finally {
        setLoadingMessages(false);
      }
    },
    [loadDocumentPages]
  );

  const fetchSessions = useCallback(async () => {
    setLoadingSessions(true);
    setSessionsError("");
    try {
      const { data } = await chatApi.listSessions();
      const items = data.items || [];
      setSessions(items);

      if (requestedSessionId && items.some((s) => s.id === requestedSessionId)) {
        await loadSessionMessages(requestedSessionId);
      } else if (!requestedQuestion && items.length > 0 && !activeSessionId) {
        await loadSessionMessages(items[0].id);
      }
    } catch (err) {
      setSessionsError(err?.message || "Unable to load saved conversations.");
    } finally {
      setLoadingSessions(false);
    }
  }, [activeSessionId, loadSessionMessages, requestedQuestion, requestedSessionId]);

  useEffect(() => {
    fetchDocuments();
    fetchSessions();
    return () => {
      if (activeChatControllerRef.current) {
        activeChatControllerRef.current.abort();
        activeChatControllerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (activePdfId) {
      loadDocumentPages(activePdfId);
    }
  }, [activePdfId, loadDocumentPages]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, asking]);

  const indexedDocuments = useMemo(
    () => documents.filter((d) => d.isIndexed),
    [documents]
  );

  const activePdf = useMemo(() => {
    if (!activePdfId) return null;
    return (
      docDetailsById[activePdfId] ||
      documents.find((d) => d.id === activePdfId) ||
      null
    );
  }, [activePdfId, docDetailsById, documents]);

  const visibleDocs = useMemo(
    () =>
      documents.filter((d) =>
        d.title.toLowerCase().includes(docSearch.toLowerCase())
      ),
    [documents, docSearch]
  );

  const allCitations = useMemo(() => {
    const items = [];
    messages.forEach((m) => {
      if (Array.isArray(m.citations)) items.push(...m.citations);
    });
    return items;
  }, [messages]);

  const activeSessionObj = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) || null,
    [activeSessionId, sessions]
  );

  const toggleSelectedDoc = (doc) => {
    if (!doc.isIndexed) return;
    setAskAllMode(false);
    setSelectedDocIds((prev) => {
      if (prev.includes(doc.id)) {
        return prev.length > 1 ? prev.filter((id) => id !== doc.id) : prev;
      }
      return [...prev, doc.id];
    });
    setActivePdfId(doc.id);
    setCurrentPage(1);
  };

  const handleIndexDocument = async (docId) => {
    setIndexingDocId(docId);
    setDocsError("");
    try {
      await documentsApi.index(docId);
      await fetchDocuments();
      setSelectedDocIds((prev) =>
        prev.includes(docId) ? prev : [...prev, docId]
      );
      setActivePdfId(docId);
    } catch (err) {
      setDocsError(
        err?.message || "Failed to index document. Check Gemini API configuration."
      );
    } finally {
      setIndexingDocId("");
    }
  };

  const handleCreateNewChat = async () => {
    if (activeChatControllerRef.current) {
      activeChatControllerRef.current.abort();
      activeChatControllerRef.current = null;
    }
    setChatError("");
    setLastFailedQuestion("");
    setLastFailedUserId("");
    try {
      const { data } = await chatApi.createSession({});
      setSessions((prev) => [data, ...prev]);
      setActiveSessionId(data.id);
      setMessages([]);
      setActiveCitation(null);
      setLeftSection("chats");
    } catch (err) {
      setChatError(err?.message || "Unable to create a new conversation.");
    }
  };

  const handleSaveRename = async (sessionId) => {
    const trimmed = renameDraft.trim();
    if (!trimmed) {
      setRenamingId("");
      return;
    }
    try {
      const { data } = await chatApi.renameSession(sessionId, { title: trimmed });
      setSessions((prev) =>
        prev.map((s) => (s.id === sessionId ? data : s))
      );
      setRenamingId("");
    } catch (err) {
      setSessionsError(err?.message || "Failed to rename conversation.");
    }
  };

  const handleConfirmDeleteSession = async () => {
    if (!sessionToDelete) return;
    setDeletingSession(true);
    try {
      await chatApi.deleteSession(sessionToDelete.id);
      const remaining = sessions.filter((s) => s.id !== sessionToDelete.id);
      setSessions(remaining);
      if (activeSessionId === sessionToDelete.id) {
        if (remaining.length > 0) {
          await loadSessionMessages(remaining[0].id);
        } else {
          setActiveSessionId("");
          setMessages([]);
          setActiveCitation(null);
        }
      }
      setSessionToDelete(null);
    } catch (err) {
      setSessionsError(err?.message || "Failed to delete conversation.");
      setSessionToDelete(null);
    } finally {
      setDeletingSession(false);
    }
  };

  const handleCitationJump = (citation) => {
    if (citation.documentId) {
      setActivePdfId(citation.documentId);
      loadDocumentPages(citation.documentId);
    }
    setCurrentPage(citation.page);
    setActiveCitation(citation);
  };

  const handleSendQuestion = async (questionText, options = {}) => {
    const trimmedQuestion = (questionText || "").trim();
    if (!trimmedQuestion) return;
    if (asking || !submissionLockRef.current.tryAcquire()) return;

    const replaceFailedUserId = options?.replaceFailedUserId || "";

    if (indexedDocuments.length === 0) {
      submissionLockRef.current.release();
      setChatError("Upload and index at least one PDF document before asking questions.");
      return;
    }
    if (!askAllMode && selectedDocIds.length === 0) {
      submissionLockRef.current.release();
      setChatError("Select at least one indexed PDF or enable Search All Indexed.");
      return;
    }

    const controller = new AbortController();
    activeChatControllerRef.current = controller;

    setChatError("");
    setLastFailedQuestion("");
    setLastFailedUserId("");
    setAsking(true);

    let targetSessionId = activeSessionId;
    const nowTime = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });
    const optimisticMsg = buildOptimisticUserMessage(trimmedQuestion, nowTime);
    const optimisticUserId = optimisticMsg.id;

    setMessages((prev) => [
      ...prepareMessagesForRetry(prev, replaceFailedUserId),
      optimisticMsg,
    ]);

    try {
      if (!targetSessionId) {
        const created = await chatApi.createSession({});
        if (controller.signal.aborted) {
          return;
        }
        targetSessionId = created.data.id;
        setActiveSessionId(targetSessionId);
        setSessions((prev) => [created.data, ...prev]);
      }

      const { data } = await chatApi.sendSessionMessage(
        targetSessionId,
        {
          question: trimmedQuestion,
          document_ids: askAllMode ? null : selectedDocIds,
          ask_all: askAllMode,
          top_k: 5,
        },
        { signal: controller.signal }
      );

      if (controller.signal.aborted) {
        return;
      }

      const savedUserUi = mapSessionMessageToUi(data.user_message);
      const savedAssistantUi = mapSessionMessageToUi(data.assistant_message);

      setMessages((prev) =>
        applySuccessfulChatTurn(prev, optimisticUserId, savedUserUi, savedAssistantUi)
      );

      setSessions((prev) => {
        const without = prev.filter((s) => s.id !== data.session.id);
        return [data.session, ...without];
      });

      if (savedAssistantUi.citations.length > 0) {
        handleCitationJump(savedAssistantUi.citations[0]);
      }
    } catch (err) {
      if (err?.isCanceled || controller.signal.aborted) {
        setMessages((prev) => revertCanceledChatTurn(prev, optimisticUserId));
        return;
      }

      const errorMessage = formatChatErrorMessage(err);
      const errTime = new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      });
      setChatError(errorMessage);
      if (isDailyQuotaError(err)) {
        setLastFailedQuestion("");
        setLastFailedUserId("");
      } else {
        setLastFailedQuestion(trimmedQuestion);
        setLastFailedUserId(optimisticUserId);
      }
      setMessages((prev) =>
        applyFailedChatTurn(prev, optimisticUserId, errorMessage, errTime)
      );
    } finally {
      if (activeChatControllerRef.current === controller) {
        activeChatControllerRef.current = null;
      }
      submissionLockRef.current.release();
      setAsking(false);
    }
  };

  useEffect(() => {
    if (
      autoSubmittedRef.current ||
      loadingDocs ||
      loadingSessions ||
      !requestedQuestion.trim() ||
      indexedDocuments.length === 0
    ) {
      return;
    }
    if (selectedDocIds.length === 0 && !askAllMode) {
      return;
    }
    autoSubmittedRef.current = true;
    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete("q");
    setSearchParams(nextParams, { replace: true });
    // Start a fresh session when jumping from a suggested question
    setActiveSessionId("");
    setMessages([]);
    handleSendQuestion(requestedQuestion.trim());
  });

  const centerColClass = leftCollapsed
    ? layoutPreset === "reader"
      ? "lg:col-span-7 xl:col-span-6"
      : layoutPreset === "chat"
      ? "lg:col-span-4 xl:col-span-3"
      : "lg:col-span-6 xl:col-span-5"
    : layoutPreset === "reader"
    ? "lg:col-span-6 xl:col-span-5"
    : layoutPreset === "chat"
    ? "lg:col-span-4 xl:col-span-3"
    : "lg:col-span-5 xl:col-span-4";

  const chatColClass = leftCollapsed
    ? layoutPreset === "reader"
      ? "lg:col-span-5 xl:col-span-4"
      : layoutPreset === "chat"
      ? "lg:col-span-8 xl:col-span-6"
      : "lg:col-span-6 xl:col-span-4"
    : layoutPreset === "reader"
    ? "lg:col-span-4 xl:col-span-3"
    : layoutPreset === "chat"
    ? "lg:col-span-6 xl:col-span-5"
    : "lg:col-span-5 xl:col-span-4";

  return (
    <DashboardLayout fullBleed>
      {/* Top workspace toolbar */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setLeftCollapsed((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-surface-muted)]"
            aria-label={leftCollapsed ? "Show context panel" : "Hide context panel"}
          >
            {leftCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
            <span className="hidden sm:inline">
              {askAllMode
                ? `All PDFs (${indexedDocuments.length})`
                : `PDFs (${selectedDocIds.length})`}
            </span>
          </button>

          <div className="min-w-0">
            <h1 className="truncate text-base font-bold sm:text-lg">
              {activeSessionObj ? activeSessionObj.title : "Chat with DocuSense AI"}
            </h1>
            <p className="text-xs text-[var(--text-secondary)]">
              {askAllMode
                ? `Searching all ${indexedDocuments.length} indexed PDF(s)`
                : `${selectedDocIds.length} indexed document${
                    selectedDocIds.length === 1 ? "" : "s"
                  } selected`}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1 lg:flex">
            <Columns3
              className="mx-1.5 h-3.5 w-3.5 text-[var(--text-secondary)]"
              aria-hidden="true"
            />
            {LAYOUT_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                onClick={() => setLayoutPreset(preset.id)}
                className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-colors ${
                  layoutPreset === preset.id
                    ? "bg-[#164E3D] text-white"
                    : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                }`}
              >
                {preset.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={handleCreateNewChat}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New Chat
          </button>
        </div>
      </div>

      {(docsError || sessionsError) && (
        <div
          role="alert"
          className="mb-4 flex items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {docsError || sessionsError}
          </span>
          <button
            type="button"
            onClick={() => {
              fetchDocuments();
              fetchSessions();
            }}
            className="inline-flex items-center gap-1 font-semibold underline"
          >
            <RefreshCw className="h-3 w-3" />
            Retry
          </button>
        </div>
      )}

      {/* Multi-Panel Workspace */}
      <div className="grid gap-4 lg:h-[calc(100vh-11rem)] lg:grid-cols-12">
        {/* 1. Left Panel: Toggle between PDF Context & Saved Conversations */}
        {!leftCollapsed && (
          <section
            aria-label="Context and conversations panel"
            className="surface-card flex flex-col overflow-hidden rounded-2xl p-3 lg:col-span-2"
          >
            <div className="mb-3 grid grid-cols-2 gap-1 rounded-xl bg-[var(--bg-surface-muted)] p-1">
              <button
                type="button"
                onClick={() => setLeftSection("docs")}
                className={`inline-flex items-center justify-center gap-1 rounded-lg py-1.5 text-[11px] font-semibold transition-colors ${
                  leftSection === "docs"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <FileText className="h-3 w-3" aria-hidden="true" />
                PDFs
              </button>
              <button
                type="button"
                onClick={() => setLeftSection("chats")}
                className={`inline-flex items-center justify-center gap-1 rounded-lg py-1.5 text-[11px] font-semibold transition-colors ${
                  leftSection === "chats"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <History className="h-3 w-3" aria-hidden="true" />
                Chats ({sessions.length})
              </button>
            </div>

            {leftSection === "docs" ? (
              <>
                {indexedDocuments.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setAskAllMode((prev) => !prev)}
                    className={`mb-2.5 flex items-center justify-between rounded-xl border px-3 py-2 text-xs font-semibold transition-colors ${
                      askAllMode
                        ? "border-[#164E3D] bg-[#164E3D] text-white"
                        : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 text-[var(--text-primary)] hover:border-[#164E3D]/40"
                    }`}
                  >
                    <span className="inline-flex items-center gap-1.5">
                      <Globe className="h-3.5 w-3.5" aria-hidden="true" />
                      Search All
                    </span>
                    <span>{indexedDocuments.length}</span>
                  </button>
                )}

                <input
                  type="search"
                  value={docSearch}
                  onChange={(e) => setDocSearch(e.target.value)}
                  placeholder="Filter PDFs..."
                  aria-label="Filter documents in chat"
                  className="mb-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3 py-1.5 text-xs focus:border-[#164E3D] focus:outline-none"
                />

                <div className="flex-1 space-y-2 overflow-y-auto pr-0.5">
                  {loadingDocs ? (
                    <LoadingIndicator label="Loading PDFs..." variant="skeleton" />
                  ) : visibleDocs.length === 0 ? (
                    <div className="py-6 text-center text-xs text-[var(--text-secondary)]">
                      No uploaded PDFs found.
                    </div>
                  ) : (
                    visibleDocs.map((doc) => {
                      const isSelected = askAllMode
                        ? doc.isIndexed
                        : selectedDocIds.includes(doc.id);
                      const isViewing = activePdfId === doc.id;
                      return (
                        <div
                          key={doc.id}
                          className={`rounded-xl border p-2.5 transition-all ${
                            isViewing
                              ? "border-[#164E3D] bg-[var(--bg-sage)]/55"
                              : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 hover:border-[#164E3D]/35"
                          }`}
                        >
                          <div className="flex items-start gap-2">
                            <button
                              type="button"
                              disabled={!doc.isIndexed}
                              onClick={() => toggleSelectedDoc(doc)}
                              className="mt-0.5 text-[#164E3D] disabled:cursor-not-allowed disabled:opacity-40 dark:text-[#DCE9D9]"
                              aria-label={`Include ${doc.title} in chat search`}
                            >
                              {isSelected ? (
                                <CheckSquare className="h-4 w-4" />
                              ) : (
                                <Square className="h-4 w-4 opacity-55" />
                              )}
                            </button>

                            <button
                              type="button"
                              onClick={() => {
                                setActivePdfId(doc.id);
                                setCurrentPage(1);
                              }}
                              className="min-w-0 flex-1 text-left"
                            >
                              <p className="truncate text-xs font-semibold text-[var(--text-primary)]">
                                {doc.title}
                              </p>
                              <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                                {doc.pages}p ·{" "}
                                {doc.isIndexed
                                  ? `${doc.chunkCount} chunks`
                                  : doc.embeddingStatus}
                              </p>
                            </button>
                          </div>

                          {!doc.isIndexed && (
                            <button
                              type="button"
                              disabled={indexingDocId === doc.id}
                              onClick={() => handleIndexDocument(doc.id)}
                              className="mt-2 flex w-full items-center justify-center gap-1 rounded-lg bg-[#164E3D]/10 py-1 text-[11px] font-semibold text-[#164E3D] hover:bg-[#164E3D]/20 disabled:opacity-50 dark:text-[#DCE9D9]"
                            >
                              <Sparkles className="h-3 w-3" aria-hidden="true" />
                              {indexingDocId === doc.id ? "Indexing..." : "Index PDF"}
                            </button>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              </>
            ) : (
              <div className="flex-1 space-y-2 overflow-y-auto pr-0.5">
                {loadingSessions ? (
                  <LoadingIndicator label="Loading chats..." variant="skeleton" />
                ) : sessions.length === 0 ? (
                  <p className="py-6 text-center text-xs text-[var(--text-secondary)]">
                    No saved conversations yet. Click New Chat to start one.
                  </p>
                ) : (
                  sessions.map((session) => {
                    const isActive = session.id === activeSessionId;
                    const isRenaming = renamingId === session.id;
                    return (
                      <div
                        key={session.id}
                        className={`rounded-xl border p-2.5 transition-all ${
                          isActive
                            ? "border-[#164E3D] bg-[var(--bg-sage)]/55"
                            : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/40 hover:border-[#164E3D]/35"
                        }`}
                      >
                        {isRenaming ? (
                          <div className="flex items-center gap-1">
                            <input
                              type="text"
                              value={renameDraft}
                              onChange={(e) => setRenameDraft(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === "Enter") handleSaveRename(session.id);
                                if (e.key === "Escape") setRenamingId("");
                              }}
                              aria-label="Conversation title"
                              className="min-w-0 flex-1 rounded-lg border border-[#164E3D] bg-[var(--bg-surface)] px-2 py-1 text-xs focus:outline-none"
                              autoFocus
                            />
                            <button
                              type="button"
                              onClick={() => handleSaveRename(session.id)}
                              className="rounded p-1 text-[#164E3D] hover:bg-[var(--bg-surface)]"
                              aria-label="Save title"
                            >
                              <Check className="h-3.5 w-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setRenamingId("")}
                              className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface)]"
                              aria-label="Cancel rename"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ) : (
                          <div className="flex items-start justify-between gap-1.5">
                            <button
                              type="button"
                              onClick={() => loadSessionMessages(session.id)}
                              className="min-w-0 flex-1 text-left"
                            >
                              <p className="truncate text-xs font-semibold text-[var(--text-primary)]">
                                {session.title}
                              </p>
                              <p className="mt-0.5 text-[11px] text-[var(--text-secondary)]">
                                {session.message_count} messages
                              </p>
                            </button>

                            <div className="flex shrink-0 items-center gap-0.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setRenamingId(session.id);
                                  setRenameDraft(session.title);
                                }}
                                className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)]"
                                aria-label={`Rename ${session.title}`}
                              >
                                <Pencil className="h-3 w-3" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setSessionToDelete(session)}
                                className="rounded p-1 text-[var(--text-secondary)] hover:bg-red-500/10 hover:text-red-600"
                                aria-label={`Delete ${session.title}`}
                              >
                                <Trash2 className="h-3 w-3" />
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            )}
          </section>
        )}

        {/* 2. PDF Preview Panel */}
        <section
          aria-label="PDF preview panel"
          className={`min-h-[420px] lg:min-h-0 ${centerColClass}`}
        >
          <PDFViewer
            document={activePdf}
            currentPage={currentPage}
            onPageChange={setCurrentPage}
            highlightedSnippet={activeCitation?.snippet || ""}
          />
        </section>

        {/* 3. AI Conversation Panel */}
        <section
          aria-label="AI conversation panel"
          className={`surface-card flex min-h-[460px] flex-col overflow-hidden rounded-2xl lg:min-h-0 ${chatColClass}`}
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-2.5">
            <div className="flex items-center gap-2">
              <div className="flex items-center gap-1 rounded-xl bg-[var(--bg-surface-muted)] p-1 xl:hidden">
                <button
                  type="button"
                  onClick={() => setCompactTab("chat")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold ${
                    compactTab === "chat"
                      ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                      : "text-[var(--text-secondary)]"
                  }`}
                >
                  <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
                  Chat
                </button>
                <button
                  type="button"
                  onClick={() => setCompactTab("sources")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-semibold ${
                    compactTab === "sources"
                      ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                      : "text-[var(--text-secondary)]"
                  }`}
                >
                  <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                  Sources ({allCitations.length})
                </button>
              </div>

              <span className="hidden items-center gap-2 text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)] xl:inline-flex">
                <MessageSquareText className="h-4 w-4 text-[#164E3D] dark:text-[#DCE9D9]" />
                AI Conversation
              </span>
            </div>

            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              Saved securely
            </span>
          </div>

          {compactTab === "sources" ? (
            <div className="flex-1 space-y-3 overflow-y-auto p-4 xl:hidden">
              {allCitations.length === 0 ? (
                <EmptyState
                  icon={BookOpen}
                  title="No citations yet"
                  description="Ask a question about your indexed PDFs to inspect source excerpts and page links."
                />
              ) : (
                allCitations.map((citation) => (
                  <SourceCitation
                    key={citation.id}
                    citation={citation}
                    isActive={activeCitation?.id === citation.id}
                    onViewInPdf={handleCitationJump}
                  />
                ))
              )}
            </div>
          ) : (
            <>
              <div className="flex-1 space-y-4 overflow-y-auto bg-[var(--bg-canvas)]/45 p-4">
                {loadingDocs || loadingMessages ? (
                  <LoadingIndicator
                    label={
                      loadingMessages
                        ? "Loading conversation history..."
                        : "Loading indexed documents..."
                    }
                    variant="page"
                  />
                ) : indexedDocuments.length === 0 ? (
                  <EmptyState
                    icon={UploadCloud}
                    title="No indexed PDFs ready for chat"
                    description={
                      documents.length > 0
                        ? "Index one of your uploaded PDFs in the left panel to enable Gemini RAG Q&A."
                        : "Upload and index a PDF document first to ask grounded questions."
                    }
                    actionLabel="Go to Document Library"
                    onAction={() => navigate("/documents")}
                  />
                ) : messages.length === 0 ? (
                  <EmptyState
                    icon={MessageSquareText}
                    title="Ask a question about your PDFs"
                    description="Questions and grounded Gemini answers with page citations are saved automatically to your account."
                  />
                ) : (
                  messages.map((msg) => (
                    <ChatMessage
                      key={msg.id}
                      message={msg}
                      onSelectCitation={handleCitationJump}
                    />
                  ))
                )}

                {asking && (
                  <LoadingIndicator label="Retrieving passages & saving grounded answer..." />
                )}
                <div ref={messagesEndRef} />
              </div>

              {chatError && (
                <div
                  role="alert"
                  className="mx-3.5 mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
                >
                  <div className="flex items-center gap-2">
                    <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span>{chatError}</span>
                  </div>
                  {lastFailedQuestion && (
                    <button
                      type="button"
                      disabled={asking}
                      onClick={() =>
                        handleSendQuestion(lastFailedQuestion, {
                          replaceFailedUserId: lastFailedUserId,
                        })
                      }
                      className="inline-flex items-center gap-1 rounded-full border border-red-400/60 bg-white px-2.5 py-0.5 text-[11px] font-semibold text-red-700 transition-colors hover:bg-red-100 disabled:opacity-50 dark:bg-red-950/60 dark:text-red-200"
                    >
                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                      Retry
                    </button>
                  )}
                </div>
              )}

              <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
                <ChatInput
                  onSubmit={handleSendQuestion}
                  disabled={asking || indexedDocuments.length === 0}
                  suggestedQuestions={
                    indexedDocuments.length > 0
                      ? [
                          "What are the main topics covered?",
                          "Summarize the key findings.",
                          "What methodology or architecture is described?",
                        ]
                      : []
                  }
                />
              </div>
            </>
          )}
        </section>

        {/* 4. Dedicated Source Citation Panel (Desktop XL) */}
        <aside
          aria-label="Source citation panel"
          className="surface-card hidden flex-col overflow-hidden rounded-2xl xl:col-span-2 xl:flex"
        >
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-3">
            <div className="flex items-center gap-2">
              <BookOpen className="h-4 w-4 text-[#164E3D] dark:text-[#DCE9D9]" aria-hidden="true" />
              <h2 className="text-sm font-bold">Sources</h2>
            </div>
            <span className="rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
              {allCitations.length}
            </span>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
            {allCitations.length === 0 ? (
              <p className="py-8 text-center text-xs text-[var(--text-secondary)]">
                Cited passages and PDF page links will appear here when you ask a question.
              </p>
            ) : (
              allCitations.map((citation) => (
                <SourceCitation
                  key={citation.id}
                  citation={citation}
                  isActive={activeCitation?.id === citation.id}
                  onViewInPdf={handleCitationJump}
                />
              ))
            )}
          </div>
        </aside>
      </div>

      <ConfirmationModal
        open={Boolean(sessionToDelete)}
        destructive
        title="Delete Conversation"
        message={`Permanently delete "${sessionToDelete?.title}" and all saved messages?`}
        confirmLabel={deletingSession ? "Deleting..." : "Delete"}
        onConfirm={handleConfirmDeleteSession}
        onCancel={() => !deletingSession && setSessionToDelete(null)}
      />
    </DashboardLayout>
  );
}
