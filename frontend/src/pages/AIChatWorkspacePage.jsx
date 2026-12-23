import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  BookOpen,
  CheckSquare,
  Columns3,
  FileText,
  Globe,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
  UploadCloud,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import ChatMessage from "../components/ChatMessage";
import ChatInput from "../components/ChatInput";
import SourceCitation from "../components/SourceCitation";
import LoadingIndicator from "../components/LoadingIndicator";
import EmptyState from "../components/EmptyState";
import { chatApi, documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";

const LAYOUT_PRESETS = [
  { id: "balanced", label: "Balanced" },
  { id: "reader", label: "Focus PDF" },
  { id: "chat", label: "Focus Chat" },
];

export default function AIChatWorkspacePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const requestedDocId = searchParams.get("doc") || "";
  const requestedQuestion = searchParams.get("q") || "";
  const autoSubmittedRef = useRef(false);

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

  const [messages, setMessages] = useState([]);
  const [asking, setAsking] = useState(false);
  const [chatError, setChatError] = useState("");

  const [leftCollapsed, setLeftCollapsed] = useState(false);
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
        // Viewer retains basic metadata if page detail request fails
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
      setDocsError(
        err?.message ||
          "Unable to load documents. Ensure the FastAPI backend and MySQL database are running."
      );
    } finally {
      setLoadingDocs(false);
    }
  }, [requestedDocId]);

  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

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

  const handleCitationJump = (citation) => {
    if (citation.documentId) {
      setActivePdfId(citation.documentId);
      loadDocumentPages(citation.documentId);
    }
    setCurrentPage(citation.page);
    setActiveCitation(citation);
  };

  const handleSendQuestion = async (questionText) => {
    if (asking) return;
    if (indexedDocuments.length === 0) {
      setChatError("Upload and index at least one PDF document before asking questions.");
      return;
    }
    if (!askAllMode && selectedDocIds.length === 0) {
      setChatError("Select at least one indexed PDF or enable Search All PDFs.");
      return;
    }

    setChatError("");
    const nowLabel = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });

    const userMsg = {
      id: `user-${Date.now()}`,
      role: "user",
      timestamp: nowLabel,
      content: questionText,
    };

    setMessages((prev) => [...prev, userMsg]);
    setAsking(true);

    try {
      const response = askAllMode
        ? await chatApi.askAll({ question: questionText, top_k: 5 })
        : await chatApi.ask({
            question: questionText,
            document_ids: selectedDocIds,
            top_k: 5,
          });

      const data = response.data;
      const msgId = `assistant-${Date.now()}`;
      const mappedCitations = (data.citations || []).map((cit, idx) => ({
        id: `${msgId}-cit-${cit.chunk_id}-${idx}`,
        documentId: cit.document_id,
        documentTitle: cit.original_filename,
        page: cit.page_number,
        chunkId: cit.chunk_id,
        snippet: cit.relevant_excerpt,
      }));

      const assistantMsg = {
        id: msgId,
        role: "assistant",
        timestamp: new Date().toLocaleTimeString([], {
          hour: "2-digit",
          minute: "2-digit",
        }),
        content: data.answer,
        citations: mappedCitations,
        model: data.model,
        insufficientContext: Boolean(data.insufficient_context),
      };

      setMessages((prev) => [...prev, assistantMsg]);

      if (mappedCitations.length > 0) {
        handleCitationJump(mappedCitations[0]);
      }
    } catch (err) {
      const errorMessage =
        err?.message ||
        "Failed to generate an answer. Verify the backend and Gemini API key.";
      setChatError(errorMessage);
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          timestamp: new Date().toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          }),
          content: errorMessage,
          isError: true,
        },
      ]);
    } finally {
      setAsking(false);
    }
  };

  useEffect(() => {
    if (
      autoSubmittedRef.current ||
      loadingDocs ||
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
            aria-label={leftCollapsed ? "Show document panel" : "Hide document panel"}
          >
            {leftCollapsed ? (
              <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
            ) : (
              <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
            )}
            <span className="hidden sm:inline">
              Documents ({askAllMode ? indexedDocuments.length : selectedDocIds.length})
            </span>
          </button>

          <div>
            <h1 className="text-base font-bold sm:text-lg">Chat with DocuMind AI</h1>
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
            onClick={() => {
              setMessages([]);
              setActiveCitation(null);
              setChatError("");
            }}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New Chat
          </button>
        </div>
      </div>

      {docsError && (
        <div
          role="alert"
          className="mb-4 flex items-center justify-between gap-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {docsError}
          </span>
          <button
            type="button"
            onClick={fetchDocuments}
            className="inline-flex items-center gap-1 font-semibold underline"
          >
            <RefreshCw className="h-3 w-3" />
            Retry
          </button>
        </div>
      )}

      {/* Multi-Panel Workspace: Document Selection | PDF Preview | AI Chat | Sources */}
      <div className="grid gap-4 lg:h-[calc(100vh-11rem)] lg:grid-cols-12">
        {/* 1. Document Selection Panel */}
        {!leftCollapsed && (
          <section
            aria-label="Document selection panel"
            className="surface-card flex flex-col overflow-hidden rounded-2xl p-3.5 lg:col-span-2"
          >
            <div className="mb-2.5 flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                PDF Context
              </h2>
              <button
                type="button"
                onClick={fetchDocuments}
                className="rounded-lg p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-muted)]"
                aria-label="Refresh document list"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${loadingDocs ? "animate-spin" : ""}`} />
              </button>
            </div>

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
                  Search All Indexed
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
                            {doc.pages} pages ·{" "}
                            {doc.isIndexed ? `${doc.chunkCount} chunks` : doc.embeddingStatus}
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
                          {indexingDocId === doc.id ? "Indexing..." : "Index for AI Chat"}
                        </button>
                      )}
                    </div>
                  );
                })
              )}
            </div>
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
              Grounded RAG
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
                {loadingDocs ? (
                  <LoadingIndicator label="Loading indexed documents..." variant="page" />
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
                    description="DocuMind AI retrieves relevant passages via FAISS and answers strictly from your selected documents with page citations."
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
                  <LoadingIndicator label="Retrieving passages & generating grounded answer..." />
                )}
                <div ref={messagesEndRef} />
              </div>

              {chatError && (
                <div
                  role="alert"
                  className="mx-3.5 mb-2 flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
                >
                  <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{chatError}</span>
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
    </DashboardLayout>
  );
}
