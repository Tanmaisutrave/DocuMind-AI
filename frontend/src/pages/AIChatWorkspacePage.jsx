import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  CheckSquare,
  Columns3,
  FileText,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Square,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import ChatMessage from "../components/ChatMessage";
import ChatInput from "../components/ChatInput";
import SourceCitation from "../components/SourceCitation";
import { DEMO_CHAT_MESSAGES, DEMO_DOCUMENTS } from "../data/demoData";

const LAYOUT_PRESETS = [
  { id: "balanced", label: "Balanced" },
  { id: "reader", label: "Focus PDF" },
  { id: "chat", label: "Focus Chat" },
];

export default function AIChatWorkspacePage() {
  const [searchParams] = useSearchParams();
  const initialDocId = searchParams.get("doc") || DEMO_DOCUMENTS[0].id;

  const [selectedDocIds, setSelectedDocIds] = useState([initialDocId]);
  const [activePdfId, setActivePdfId] = useState(initialDocId);
  const [currentPage, setCurrentPage] = useState(1);
  const [activeCitation, setActiveCitation] = useState(null);
  const [messages, setMessages] = useState(DEMO_CHAT_MESSAGES);
  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [layoutPreset, setLayoutPreset] = useState("balanced");
  const [rightTab, setRightTab] = useState("chat"); // mobile/compact tab or combined on desktop
  const [docSearch, setDocSearch] = useState("");

  const activePdf = useMemo(
    () => DEMO_DOCUMENTS.find((d) => d.id === activePdfId) || DEMO_DOCUMENTS[0],
    [activePdfId]
  );

  const visibleDocs = useMemo(
    () =>
      DEMO_DOCUMENTS.filter((d) =>
        d.title.toLowerCase().includes(docSearch.toLowerCase())
      ),
    [docSearch]
  );

  const allCitations = useMemo(() => {
    const items = [];
    messages.forEach((m) => {
      if (Array.isArray(m.citations)) items.push(...m.citations);
    });
    return items;
  }, [messages]);

  const toggleSelectedDoc = (docId) => {
    setSelectedDocIds((prev) => {
      if (prev.includes(docId)) {
        return prev.length > 1 ? prev.filter((id) => id !== docId) : prev;
      }
      return [...prev, docId];
    });
    setActivePdfId(docId);
    setCurrentPage(1);
  };

  const handleCitationJump = (citation) => {
    if (citation.documentId) {
      setActivePdfId(citation.documentId);
    }
    setCurrentPage(citation.page);
    setActiveCitation(citation);
  };

  const handleSendQuestion = (questionText) => {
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

    const noticeMsg = {
      id: `notice-${Date.now() + 1}`,
      role: "assistant",
      timestamp: nowLabel,
      content:
        "Preview Notice: Live Gemini RAG retrieval and FAISS vector search are not connected yet. Once wired in the RAG integration phase, this panel will stream grounded answers with clickable page citations.",
    };

    setMessages((prev) => [...prev, userMsg, noticeMsg]);
  };

  const centerSpan =
    layoutPreset === "reader"
      ? "lg:col-span-6"
      : layoutPreset === "chat"
      ? "lg:col-span-3"
      : "lg:col-span-5";

  const rightSpan =
    layoutPreset === "reader"
      ? "lg:col-span-4"
      : layoutPreset === "chat"
      ? "lg:col-span-7"
      : "lg:col-span-5";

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
            <span className="hidden sm:inline">Documents ({selectedDocIds.length})</span>
          </button>

          <div>
            <h1 className="text-base font-bold sm:text-lg">Chat with DocuMind AI</h1>
            <p className="text-xs text-[var(--text-secondary)]">
              Multi-PDF context · {selectedDocIds.length} document
              {selectedDocIds.length > 1 ? "s" : ""} selected
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1 lg:flex">
            <Columns3 className="mx-1.5 h-3.5 w-3.5 text-[var(--text-secondary)]" aria-hidden="true" />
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
            onClick={() => setMessages(DEMO_CHAT_MESSAGES)}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#113D30]"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New Chat
          </button>
        </div>
      </div>

      {/* Three-Panel Workspace */}
      <div className="grid gap-4 lg:h-[calc(100vh-11rem)] lg:grid-cols-12">
        {/* LEFT PANEL: Document Selection */}
        {!leftCollapsed && (
          <section
            aria-label="Document selection panel"
            className="surface-card flex flex-col overflow-hidden rounded-2xl p-3.5 lg:col-span-2"
          >
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                PDF Context
              </h2>
              <span className="rounded-full bg-[var(--bg-sage)] px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                {selectedDocIds.length} active
              </span>
            </div>

            <input
              type="search"
              value={docSearch}
              onChange={(e) => setDocSearch(e.target.value)}
              placeholder="Filter PDFs..."
              aria-label="Filter documents in chat"
              className="mb-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3 py-1.5 text-xs focus:border-[#164E3D] focus:outline-none"
            />

            <div className="flex-1 space-y-2 overflow-y-auto pr-0.5">
              {visibleDocs.map((doc) => {
                const isSelected = selectedDocIds.includes(doc.id);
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
                        onClick={() => toggleSelectedDoc(doc.id)}
                        className="mt-0.5 text-[#164E3D] dark:text-[#DCE9D9]"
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
                          {doc.pages} pages
                        </p>
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* CENTER PANEL: PDF Viewer */}
        <section
          aria-label="PDF viewer panel"
          className={`min-h-[420px] lg:min-h-0 ${
            leftCollapsed ? "lg:col-span-6" : centerSpan
          }`}
        >
          <PDFViewer
            document={activePdf}
            currentPage={currentPage}
            onPageChange={setCurrentPage}
            highlightedSnippet={activeCitation?.snippet || ""}
          />
        </section>

        {/* RIGHT PANEL: AI Conversation + Sources */}
        <section
          aria-label="AI conversation and sources panel"
          className={`surface-card flex min-h-[480px] flex-col overflow-hidden rounded-2xl lg:min-h-0 ${
            leftCollapsed ? "lg:col-span-6" : rightSpan
          }`}
        >
          {/* Toggle between Chat & Sources */}
          <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-4 py-2.5">
            <div className="flex items-center gap-1 rounded-xl bg-[var(--bg-surface-muted)] p-1">
              <button
                type="button"
                onClick={() => setRightTab("chat")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-semibold transition-colors ${
                  rightTab === "chat"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
                Conversation
              </button>
              <button
                type="button"
                onClick={() => setRightTab("sources")}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-semibold transition-colors ${
                  rightTab === "sources"
                    ? "bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-2xs"
                    : "text-[var(--text-secondary)]"
                }`}
              >
                <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                Sources ({allCitations.length})
              </button>
            </div>

            <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
              <span className="h-2 w-2 rounded-full bg-[#C99B62]" />
              UI Preview
            </span>
          </div>

          {rightTab === "chat" ? (
            <>
              <div className="flex-1 space-y-4 overflow-y-auto bg-[var(--bg-canvas)]/45 p-4">
                {messages.map((msg) => (
                  <ChatMessage
                    key={msg.id}
                    message={msg}
                    onSelectCitation={handleCitationJump}
                  />
                ))}
              </div>

              <div className="border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5">
                <ChatInput
                  onSubmit={handleSendQuestion}
                  suggestedQuestions={[
                    "Summarize this paper",
                    "What is the methodology?",
                    "Key conclusions?",
                  ]}
                />
              </div>
            </>
          ) : (
            <div className="flex-1 space-y-3 overflow-y-auto p-4">
              {allCitations.map((citation) => (
                <SourceCitation
                  key={citation.id}
                  citation={citation}
                  isActive={activeCitation?.id === citation.id}
                  onViewInPdf={handleCitationJump}
                />
              ))}
            </div>
          )}
        </section>
      </div>
    </DashboardLayout>
  );
}
