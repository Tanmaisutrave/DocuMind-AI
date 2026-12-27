import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  Calendar,
  Check,
  Download,
  HelpCircle,
  Lightbulb,
  MessageSquareText,
  RefreshCw,
  Sparkles,
  Tag,
  UploadCloud,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import LoadingIndicator from "../components/LoadingIndicator";
import { PdfThumbnail } from "../components/DocumentCard";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";
import { isDailyQuotaError } from "../utils/chatSubmitState";
import {
  createSummaryRequestTracker,
  formatSummaryErrorMessage,
  mergeSummaryResult,
} from "../utils/summaryState";

const SUMMARY_TYPES = [
  { id: "brief", label: "Brief (100–150 words)" },
  { id: "detailed", label: "Detailed (400–600 words)" },
  { id: "executive", label: "Executive Report" },
];

const WORKSPACE_TABS = [
  { id: "summary", label: "AI Summary", icon: Sparkles },
  { id: "insights", label: "Insights & Topics", icon: Lightbulb },
  { id: "questions", label: "Suggested Questions", icon: HelpCircle },
];

export default function AISummariesPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const requestedDocId = searchParams.get("doc") || "";

  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [selectedDocId, setSelectedDocId] = useState("");
  const [activeTab, setActiveTab] = useState("summary");

  // Per-document + per-summary-type state
  const [summaryType, setSummaryType] = useState("brief");
  const [summariesByKey, setSummariesByKey] = useState({});
  const [insightsByDoc, setInsightsByDoc] = useState({});
  const [questionsByDoc, setQuestionsByDoc] = useState({});

  const [loadingAction, setLoadingAction] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [lastFailedRetry, setLastFailedRetry] = useState(null);
  const summaryTrackerRef = useRef(null);
  if (summaryTrackerRef.current === null) {
    summaryTrackerRef.current = createSummaryRequestTracker();
  }

  const fetchDocuments = useCallback(async () => {
    setLoadingDocs(true);
    setErrorMsg("");
    try {
      const { data } = await documentsApi.list({ limit: 100 });
      const mapped = (data.items || []).map((item) => mapApiDocumentToUi(item));
      setDocuments(mapped);

      if (mapped.length > 0) {
        const preferred =
          mapped.find((d) => d.id === requestedDocId) || mapped[0];
        setSelectedDocId((prev) =>
          prev && mapped.some((d) => d.id === prev) ? prev : preferred.id
        );
      } else {
        setSelectedDocId("");
      }
    } catch (err) {
      setErrorMsg(
        err?.message ||
          "Unable to load documents. Ensure the FastAPI backend and database connection are available."
      );
    } finally {
      setLoadingDocs(false);
    }
  }, [requestedDocId]);

  useEffect(() => {
    fetchDocuments();
    return () => {
      summaryTrackerRef.current?.cancelActive();
    };
  }, [fetchDocuments]);

  const activeDoc = useMemo(
    () => documents.find((d) => d.id === selectedDocId) || null,
    [documents, selectedDocId]
  );

  const summaryKey = activeDoc ? `${activeDoc.id}:${summaryType}` : "";
  const activeSummary = summaryKey ? summariesByKey[summaryKey] : null;
  const activeInsights = activeDoc ? insightsByDoc[activeDoc.id] : null;
  const activeQuestions = activeDoc ? questionsByDoc[activeDoc.id] : null;

  const handleGenerateSummary = async (regenerate = false) => {
    if (!activeDoc || loadingAction) return;
    const targetDocId = activeDoc.id;
    const targetType = summaryType;
    const targetKey = `${targetDocId}:${targetType}`;
    const started = summaryTrackerRef.current.begin(targetKey);
    if (!started.started) return;

    setLoadingAction(true);
    setErrorMsg("");
    setLastFailedRetry(null);
    try {
      const { data } = await documentsApi.summarize(
        targetDocId,
        {
          summary_type: targetType,
          regenerate,
        },
        { signal: started.signal }
      );
      if (!summaryTrackerRef.current.isCurrent(started.epoch, targetKey)) {
        return;
      }
      setSummariesByKey((prev) =>
        mergeSummaryResult(prev, targetDocId, targetType, data)
      );
    } catch (err) {
      if (err?.isCanceled || !summaryTrackerRef.current.isCurrent(started.epoch, targetKey)) {
        return;
      }
      setErrorMsg(formatSummaryErrorMessage(err));
      setLastFailedRetry(isDailyQuotaError(err) ? null : { kind: "summary", regenerate });
    } finally {
      if (summaryTrackerRef.current.finish(started.epoch)) {
        setLoadingAction(false);
      }
    }
  };

  const handleExtractInsights = async (regenerate = false) => {
    if (!activeDoc || loadingAction) return;
    setLoadingAction(true);
    setErrorMsg("");
    try {
      const { data } = await documentsApi.insights(activeDoc.id, { regenerate });
      setInsightsByDoc((prev) => ({
        ...prev,
        [activeDoc.id]: data,
      }));
    } catch (err) {
      setErrorMsg(err?.message || "Failed to extract document insights.");
    } finally {
      setLoadingAction(false);
    }
  };

  const handleGenerateQuestions = async (regenerate = false) => {
    if (!activeDoc || loadingAction) return;
    setLoadingAction(true);
    setErrorMsg("");
    try {
      const { data } = await documentsApi.suggestedQuestions(activeDoc.id, {
        regenerate,
      });
      setQuestionsByDoc((prev) => ({
        ...prev,
        [activeDoc.id]: data,
      }));
    } catch (err) {
      setErrorMsg(err?.message || "Failed to generate suggested questions.");
    } finally {
      setLoadingAction(false);
    }
  };

  const groupedQuestions = useMemo(() => {
    const items = activeQuestions?.questions || [];
    const groups = {};
    items.forEach((item) => {
      const cat = item.category || "General Understanding";
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(item);
    });
    return groups;
  }, [activeQuestions]);

  const handleExportMarkdown = () => {
    if (!activeDoc || (!activeSummary && !activeInsights && !activeQuestions)) return;

    const lines = [`# ${activeDoc.title} — AI Document Intelligence`, ""];

    if (activeSummary) {
      lines.push(
        `## ${activeSummary.summary_type.toUpperCase()} Summary`,
        "",
        activeSummary.summary,
        ""
      );
      if (activeSummary.limitations_note) {
        lines.push(`> Note: ${activeSummary.limitations_note}`, "");
      }
    }

    if (activeInsights) {
      lines.push("## Main Topics", activeInsights.main_topics.join(", ") || "—", "");
      lines.push("## Keywords", activeInsights.keywords.join(", ") || "—", "");
      if (activeInsights.findings?.length) {
        lines.push("## Key Findings");
        activeInsights.findings.forEach((f) => {
          const pages = f.page_numbers?.length
            ? ` (Pages: ${f.page_numbers.join(", ")})`
            : "";
          lines.push(`- **${f.title}** [${f.category}]${pages}: ${f.description}`);
        });
        lines.push("");
      }
      if (activeInsights.conclusions?.length) {
        lines.push("## Conclusions");
        activeInsights.conclusions.forEach((c) => lines.push(`- ${c}`));
        lines.push("");
      }
    }

    if (activeQuestions?.questions?.length) {
      lines.push("## Suggested Questions");
      activeQuestions.questions.forEach((q) =>
        lines.push(`- [${q.category}] ${q.question}`)
      );
    }

    const blob = new Blob([lines.join("\n")], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${activeDoc.title.replace(/\.pdf$/i, "")}-intelligence.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const handleAskSuggestedQuestion = (questionText) => {
    if (!activeDoc) return;
    navigate(
      `/chat?doc=${encodeURIComponent(activeDoc.id)}&q=${encodeURIComponent(
        questionText
      )}`
    );
  };

  return (
    <DashboardLayout>
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">
            AI Summaries &amp; Insights
          </h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Generate brief, detailed, or executive summaries, structured findings, and suggested questions.
          </p>
        </div>

        <button
          type="button"
          onClick={fetchDocuments}
          className="inline-flex items-center gap-1.5 self-start rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loadingDocs ? "animate-spin" : ""}`} />
          Refresh Library
        </button>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-red-300 bg-red-50 px-4 py-3 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{errorMsg}</span>
          </div>
          {lastFailedRetry?.kind === "summary" && activeDoc && (
            <button
              type="button"
              disabled={loadingAction}
              onClick={() => handleGenerateSummary(Boolean(lastFailedRetry.regenerate))}
              className="inline-flex items-center gap-1.5 rounded-full border border-red-400/60 bg-white px-3 py-1 text-xs font-semibold text-red-700 transition-colors hover:bg-red-100 disabled:opacity-50 dark:bg-red-950/60 dark:text-red-200"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              Retry Summary
            </button>
          )}
        </div>
      )}

      {loadingDocs ? (
        <div className="mt-8">
          <LoadingIndicator label="Loading uploaded documents..." variant="page" />
        </div>
      ) : !activeDoc ? (
        <div className="mt-8">
          <EmptyState
            icon={UploadCloud}
            title="No PDF documents uploaded yet"
            description="Upload a PDF document in My Documents to generate summaries, extract insights, and build suggested questions."
            actionLabel="Go to My Documents"
            onAction={() => navigate("/documents")}
          />
        </div>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          {/* Left Column: Document Overview & Controls */}
          <aside className="surface-card rounded-2xl p-5 lg:col-span-4">
            <label
              htmlFor="summary-doc-select"
              className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"
            >
              Document Overview
            </label>
            <select
              id="summary-doc-select"
              value={selectedDocId}
              onChange={(e) => {
                summaryTrackerRef.current?.cancelActive();
                setLoadingAction(false);
                setLastFailedRetry(null);
                setSelectedDocId(e.target.value);
                setErrorMsg("");
              }}
              className="mt-2 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 text-sm font-semibold focus:border-[#164E3D] focus:outline-none"
            >
              {documents.map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.title}
                </option>
              ))}
            </select>

            <div className="mt-4">
              <PdfThumbnail document={activeDoc} />
            </div>

            <div className="mt-4 space-y-1.5">
              <h2 className="text-base font-bold">{activeDoc.title}</h2>
              <p className="text-xs text-[var(--text-secondary)]">
                {activeDoc.pages} pages · {activeDoc.size} · {activeDoc.status}
              </p>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                {activeDoc.description}
              </p>
            </div>

            <div className="mt-5 flex flex-col gap-2">
              <button
                type="button"
                disabled={!activeSummary && !activeInsights && !activeQuestions}
                onClick={handleExportMarkdown}
                className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Download className="h-4 w-4" aria-hidden="true" />
                Export Markdown (.md)
              </button>
              <Link
                to={`/viewer?doc=${activeDoc.id}`}
                className="flex w-full items-center justify-center gap-2 rounded-full border border-[var(--border-subtle)] py-2.5 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
              >
                <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
                Inspect in PDF Viewer
              </Link>
              <Link
                to={`/chat?doc=${activeDoc.id}`}
                className="flex w-full items-center justify-center gap-2 rounded-full border border-[var(--border-subtle)] py-2.5 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
              >
                <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
                Open in AI Chat
              </Link>
            </div>
          </aside>

          {/* Right Column: Tabbed Intelligence Workspace */}
          <section className="surface-card rounded-2xl p-6 lg:col-span-8">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
              <div className="flex flex-wrap gap-2">
                {WORKSPACE_TABS.map(({ id, label, icon: Icon }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setActiveTab(id)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold transition-colors ${
                      activeTab === id
                        ? "bg-[#164E3D] text-white"
                        : "bg-[var(--bg-surface-muted)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    {label}
                  </button>
                ))}
              </div>
            </div>

            {/* TAB 1: AI SUMMARY */}
            {activeTab === "summary" && (
              <div className="mt-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap gap-2" role="group" aria-label="Summary type">
                    {SUMMARY_TYPES.map((type) => (
                      <button
                        key={type.id}
                        type="button"
                        disabled={loadingAction}
                        onClick={() => {
                          setSummaryType(type.id);
                          setLastFailedRetry(null);
                        }}
                        className={`rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-60 ${
                          summaryType === type.id
                            ? "border-[#164E3D] bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]"
                            : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                        }`}
                      >
                        {type.label}
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={loadingAction}
                      onClick={() => handleGenerateSummary(false)}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#113D30] disabled:opacity-50"
                    >
                      <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                      {activeSummary ? "Load Summary" : "Generate Summary"}
                    </button>
                    {activeSummary && (
                      <button
                        type="button"
                        disabled={loadingAction}
                        onClick={() => handleGenerateSummary(true)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] px-3.5 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)] disabled:opacity-50"
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        Regenerate
                      </button>
                    )}
                  </div>
                </div>

                {loadingAction ? (
                  <LoadingIndicator label="Generating grounded Gemini summary..." variant="page" />
                ) : !activeSummary ? (
                  <EmptyState
                    icon={Sparkles}
                    title={`No ${summaryType} summary generated yet`}
                    description="Click Generate Summary to synthesize this PDF using Gemini without fabricating content."
                    actionLabel="Generate Summary"
                    onAction={() => handleGenerateSummary(false)}
                  />
                ) : (
                  <div className="space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-secondary)]">
                      <span>
                        Model: <strong className="text-[var(--text-primary)]">{activeSummary.model}</strong>
                      </span>
                      <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                        {activeSummary.cached ? "Cached in DB" : "Freshly Generated"}
                      </span>
                    </div>

                    {activeSummary.limitations_note && (
                      <div className="rounded-xl border border-[#C99B62]/40 bg-[#C99B62]/10 px-4 py-2.5 text-xs text-[var(--text-primary)]">
                        <strong>Extraction Limitation:</strong> {activeSummary.limitations_note}
                      </div>
                    )}

                    <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-5">
                      <p className="whitespace-pre-line text-sm leading-relaxed text-[var(--text-primary)]">
                        {activeSummary.summary}
                      </p>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* TAB 2: INSIGHTS & TOPICS */}
            {activeTab === "insights" && (
              <div className="mt-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-xs text-[var(--text-secondary)]">
                    Structured topics, keywords, findings with verified source pages, entities, and conclusions.
                  </p>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={loadingAction}
                      onClick={() => handleExtractInsights(false)}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#113D30] disabled:opacity-50"
                    >
                      <Lightbulb className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                      {activeInsights ? "Refresh View" : "Extract Insights"}
                    </button>
                    {activeInsights && (
                      <button
                        type="button"
                        disabled={loadingAction}
                        onClick={() => handleExtractInsights(true)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] px-3.5 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)] disabled:opacity-50"
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        Regenerate
                      </button>
                    )}
                  </div>
                </div>

                {loadingAction ? (
                  <LoadingIndicator label="Extracting structured insights & page provenance..." variant="page" />
                ) : !activeInsights ? (
                  <EmptyState
                    icon={Lightbulb}
                    title="No insights extracted yet"
                    description="Extract main topics, keywords, verified findings, entities, and conclusions from this PDF."
                    actionLabel="Extract Insights"
                    onAction={() => handleExtractInsights(false)}
                  />
                ) : (
                  <div className="space-y-6">
                    {activeInsights.limitations_note && (
                      <div className="rounded-xl border border-[#C99B62]/40 bg-[#C99B62]/10 px-4 py-2.5 text-xs">
                        <strong>Extraction Limitation:</strong> {activeInsights.limitations_note}
                      </div>
                    )}

                    {/* Main Topics & Keywords */}
                    <div className="grid gap-4 sm:grid-cols-2">
                      <div>
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Main Topics
                        </h3>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {activeInsights.main_topics.map((topic) => (
                            <span
                              key={topic}
                              className="rounded-full bg-[var(--bg-sage)] px-3 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]"
                            >
                              {topic}
                            </span>
                          ))}
                        </div>
                      </div>

                      <div>
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Important Keywords
                        </h3>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {activeInsights.keywords.map((kw) => (
                            <span
                              key={kw}
                              className="inline-flex items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/70 px-2.5 py-0.5 text-xs font-medium"
                            >
                              <Tag className="h-3 w-3 text-[#C99B62]" aria-hidden="true" />
                              {kw}
                            </span>
                          ))}
                        </div>
                      </div>
                    </div>

                    {/* Key Findings with Verified Source Pages */}
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                        Key Findings
                      </h3>
                      <div className="mt-2.5 space-y-3">
                        {activeInsights.findings.map((finding) => (
                          <div
                            key={finding.title}
                            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-4"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <h4 className="text-sm font-bold">{finding.title}</h4>
                              <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                                {finding.category}
                              </span>
                            </div>
                            <p className="mt-1.5 text-xs leading-relaxed text-[var(--text-secondary)]">
                              {finding.description}
                            </p>
                            {finding.page_numbers?.length > 0 && (
                              <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                                <span className="text-[11px] font-semibold text-[var(--text-secondary)]">
                                  Sources:
                                </span>
                                {finding.page_numbers.map((pg) => (
                                  <Link
                                    key={pg}
                                    to={`/viewer?doc=${activeDoc.id}&page=${pg}`}
                                    className="rounded-full border border-[#164E3D]/25 bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] hover:bg-[var(--bg-sage)] dark:text-[#DCE9D9]"
                                  >
                                    Page {pg}
                                  </Link>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Conclusions & Dates/Numbers */}
                    <div className="grid gap-4 sm:grid-cols-2">
                      {activeInsights.conclusions?.length > 0 && (
                        <div>
                          <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                            Conclusions
                          </h3>
                          <ul className="mt-2 space-y-2">
                            {activeInsights.conclusions.map((c) => (
                              <li key={c} className="flex items-start gap-2 text-xs">
                                <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]" />
                                <span>{c}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {activeInsights.dates_and_numbers?.length > 0 && (
                        <div>
                          <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                            Dates &amp; Numerical Findings
                          </h3>
                          <ul className="mt-2 space-y-1.5">
                            {activeInsights.dates_and_numbers.map((item) => (
                              <li key={item} className="flex items-start gap-2 text-xs">
                                <Calendar className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#C99B62]" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* TAB 3: SUGGESTED QUESTIONS */}
            {activeTab === "questions" && (
              <div className="mt-5 space-y-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-xs text-[var(--text-secondary)]">
                    Click any suggested question to open AI Chat and ask it directly against this PDF.
                  </p>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={loadingAction}
                      onClick={() => handleGenerateQuestions(false)}
                      className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#113D30] disabled:opacity-50"
                    >
                      <HelpCircle className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
                      {activeQuestions ? "Load Questions" : "Generate Questions"}
                    </button>
                    {activeQuestions && (
                      <button
                        type="button"
                        disabled={loadingAction}
                        onClick={() => handleGenerateQuestions(true)}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] px-3.5 py-2 text-xs font-semibold hover:bg-[var(--bg-surface-muted)] disabled:opacity-50"
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        Regenerate
                      </button>
                    )}
                  </div>
                </div>

                {loadingAction ? (
                  <LoadingIndicator label="Generating document-specific questions..." variant="page" />
                ) : !activeQuestions ? (
                  <EmptyState
                    icon={HelpCircle}
                    title="No suggested questions generated yet"
                    description="Generate 5–10 categorized questions grounded in this document."
                    actionLabel="Generate Questions"
                    onAction={() => handleGenerateQuestions(false)}
                  />
                ) : (
                  <div className="space-y-5">
                    {Object.entries(groupedQuestions).map(([category, items]) => (
                      <div key={category}>
                        <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          {category}
                        </h3>
                        <div className="space-y-2">
                          {items.map((item) => (
                            <button
                              key={item.id}
                              type="button"
                              onClick={() => handleAskSuggestedQuestion(item.question)}
                              className="flex w-full items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3 text-left text-sm font-medium transition-all hover:border-[#164E3D]/45 hover:bg-[var(--bg-sage)]/40"
                            >
                              <span>{item.question}</span>
                              <ArrowRight
                                className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]"
                                aria-hidden="true"
                              />
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </DashboardLayout>
  );
}
