import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Check,
  CheckSquare,
  GitCompareArrows,
  Scale,
  Sparkles,
  Square,
  UploadCloud,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import LoadingIndicator from "../components/LoadingIndicator";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";

const PRESET_PROMPTS = [
  "Compare the main findings, methodologies, and conclusions.",
  "Identify key similarities, differences, and any contradictions.",
];

export default function DocumentComparisonPage() {
  const navigate = useNavigate();
  const [documents, setDocuments] = useState([]);
  const [loadingDocs, setLoadingDocs] = useState(true);
  const [selectedIds, setSelectedIds] = useState([]);
  const [question, setQuestion] = useState(PRESET_PROMPTS[0]);
  const [comparing, setComparing] = useState(false);
  const [indexingId, setIndexingId] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [result, setResult] = useState(null);

  const fetchDocuments = useCallback(async () => {
    setLoadingDocs(true);
    setErrorMsg("");
    try {
      const { data } = await documentsApi.list({ limit: 100 });
      const mapped = (data.items || []).map((item) => mapApiDocumentToUi(item));
      setDocuments(mapped);

      const indexed = mapped.filter((d) => d.isIndexed);
      if (indexed.length >= 2) {
        setSelectedIds((prev) =>
          prev.length >= 2 ? prev : [indexed[0].id, indexed[1].id]
        );
      }
    } catch (err) {
      setErrorMsg(
        err?.message ||
          "Unable to load documents. Ensure the FastAPI backend and database connection are available."
      );
    } finally {
      setLoadingDocs(false);
    }
  }, []);

  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

  const indexedDocs = useMemo(
    () => documents.filter((d) => d.isIndexed),
    [documents]
  );

  const toggleDoc = (doc) => {
    if (!doc.isIndexed) return;
    setSelectedIds((prev) =>
      prev.includes(doc.id) ? prev.filter((id) => id !== doc.id) : [...prev, doc.id]
    );
  };

  const handleIndexDoc = async (docId) => {
    setIndexingId(docId);
    setErrorMsg("");
    try {
      await documentsApi.index(docId);
      await fetchDocuments();
    } catch (err) {
      setErrorMsg(err?.message || "Failed to index document.");
    } finally {
      setIndexingId("");
    }
  };

  const handleCompare = async (event) => {
    event?.preventDefault();
    if (selectedIds.length < 2) {
      setErrorMsg("Please select at least two indexed PDF documents to compare.");
      return;
    }
    if (!question.trim()) {
      setErrorMsg("Please enter a comparison question.");
      return;
    }

    setComparing(true);
    setErrorMsg("");
    try {
      const { data } = await documentsApi.compare({
        document_ids: selectedIds,
        comparison_question: question.trim(),
        top_k_per_doc: 4,
      });
      setResult(data);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to run multi-document comparison.");
    } finally {
      setComparing(false);
    }
  };

  return (
    <DashboardLayout>
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">
          Multi-Document Comparison
        </h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Compare two or more indexed PDFs across similarities, differences, contradictions, and cited evidence.
        </p>
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-2xl border border-red-300 bg-red-50 px-4 py-3 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{errorMsg}</span>
        </div>
      )}

      {loadingDocs ? (
        <div className="mt-8">
          <LoadingIndicator label="Loading document library..." variant="page" />
        </div>
      ) : documents.length < 2 ? (
        <div className="mt-8">
          <EmptyState
            icon={UploadCloud}
            title="At least two PDFs are required"
            description="Upload and index two or more PDF documents in My Documents to compare them side by side."
            actionLabel="Go to My Documents"
            onAction={() => navigate("/documents")}
          />
        </div>
      ) : (
        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          {/* Document Selector & Question Form */}
          <aside className="surface-card space-y-5 rounded-2xl p-5 lg:col-span-4">
            <div>
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                  Select Documents (min 2)
                </h2>
                <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                  {selectedIds.length} selected
                </span>
              </div>

              <div className="mt-3 max-h-72 space-y-2 overflow-y-auto pr-1">
                {documents.map((doc) => {
                  const checked = selectedIds.includes(doc.id);
                  return (
                    <div
                      key={doc.id}
                      className={`rounded-xl border p-3 transition-all ${
                        checked
                          ? "border-[#164E3D] bg-[var(--bg-sage)]/55"
                          : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50"
                      }`}
                    >
                      <div className="flex items-start gap-2.5">
                        <button
                          type="button"
                          disabled={!doc.isIndexed}
                          onClick={() => toggleDoc(doc)}
                          className="mt-0.5 text-[#164E3D] disabled:cursor-not-allowed disabled:opacity-40 dark:text-[#DCE9D9]"
                          aria-label={`Select ${doc.title} for comparison`}
                        >
                          {checked ? (
                            <CheckSquare className="h-4 w-4" />
                          ) : (
                            <Square className="h-4 w-4 opacity-55" />
                          )}
                        </button>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-xs font-bold">{doc.title}</p>
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            {doc.pages} pages ·{" "}
                            {doc.isIndexed
                              ? `${doc.chunkCount} chunks indexed`
                              : doc.embeddingStatus}
                          </p>
                        </div>
                      </div>

                      {!doc.isIndexed && (
                        <button
                          type="button"
                          disabled={indexingId === doc.id}
                          onClick={() => handleIndexDoc(doc.id)}
                          className="mt-2 flex w-full items-center justify-center gap-1 rounded-lg bg-[#164E3D]/10 py-1 text-[11px] font-semibold text-[#164E3D] hover:bg-[#164E3D]/20 dark:text-[#DCE9D9]"
                        >
                          <Sparkles className="h-3 w-3" />
                          {indexingId === doc.id ? "Indexing..." : "Index Document"}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>

            <form onSubmit={handleCompare} className="space-y-3 border-t border-[var(--border-subtle)] pt-4">
              <label
                htmlFor="compare-question"
                className="block text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"
              >
                Comparison Focus
              </label>
              <textarea
                id="compare-question"
                rows={3}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="What would you like to compare across these PDFs?"
                className="w-full resize-none rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 p-3 text-xs leading-relaxed focus:border-[#164E3D] focus:outline-none"
              />

              <div className="flex flex-wrap gap-1.5">
                {PRESET_PROMPTS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setQuestion(preset)}
                    className="rounded-full border border-[var(--border-subtle)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  >
                    {preset.slice(0, 34)}...
                  </button>
                ))}
              </div>

              <button
                type="submit"
                disabled={comparing || selectedIds.length < 2 || indexedDocs.length < 2}
                className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <GitCompareArrows className="h-4 w-4" aria-hidden="true" />
                {comparing ? "Comparing Documents..." : "Compare Documents"}
              </button>
            </form>
          </aside>

          {/* Comparison Output */}
          <section className="surface-card rounded-2xl p-6 lg:col-span-8">
            {comparing ? (
              <LoadingIndicator label="Retrieving FAISS passages & synthesizing comparison..." variant="page" />
            ) : !result ? (
              <EmptyState
                icon={Scale}
                title="Ready to compare documents"
                description="Select at least two indexed PDFs and submit a comparison question to inspect similarities, differences, and page-cited evidence."
              />
            ) : (
              <div className="space-y-6">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] pb-4">
                  <div>
                    <h2 className="text-lg font-bold">Comparative Analysis</h2>
                    <p className="text-xs text-[var(--text-secondary)]">
                      {result.compared_documents.map((d) => d.original_filename).join(" vs. ")}
                    </p>
                  </div>
                  <span className="rounded-full bg-[var(--bg-sage)] px-3 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                    {result.model}
                  </span>
                </div>

                {result.insufficient_context && (
                  <div className="rounded-xl border border-[#C99B62]/40 bg-[#C99B62]/10 px-4 py-3 text-xs">
                    <strong>Insufficient Context:</strong> {result.overview}
                  </div>
                )}

                {!result.insufficient_context && (
                  <>
                    <div>
                      <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                        Overview
                      </h3>
                      <p className="mt-1.5 text-sm leading-relaxed">{result.overview}</p>
                    </div>

                    {result.main_topics?.length > 0 && (
                      <div>
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Shared &amp; Contrasting Topics
                        </h3>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {result.main_topics.map((t) => (
                            <span
                              key={t}
                              className="rounded-full bg-[var(--bg-sage)] px-3 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]"
                            >
                              {t}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Similarities & Differences */}
                    <div className="grid gap-4 md:grid-cols-2">
                      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-4">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#164E3D] dark:text-[#DCE9D9]">
                          Similarities
                        </h3>
                        <div className="mt-3 space-y-3">
                          {result.similarities.length === 0 ? (
                            <p className="text-xs text-[var(--text-secondary)]">
                              No direct similarities noted for this query.
                            </p>
                          ) : (
                            result.similarities.map((sim, idx) => (
                              <div key={idx} className="space-y-1.5 text-xs">
                                <p className="font-semibold text-[var(--text-primary)]">
                                  {sim.point}
                                </p>
                                {sim.citations?.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {sim.citations.map((cit) => (
                                      <Link
                                        key={cit.chunk_id}
                                        to={`/viewer?doc=${cit.document_id}&page=${cit.page_number}`}
                                        className="rounded-full bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] ring-1 ring-[#164E3D]/20 hover:bg-[var(--bg-sage)] dark:text-[#DCE9D9]"
                                      >
                                        {cit.original_filename} · p.{cit.page_number}
                                      </Link>
                                    ))}
                                  </div>
                                )}
                              </div>
                            ))
                          )}
                        </div>
                      </div>

                      <div className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-4">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Differences
                        </h3>
                        <div className="mt-3 space-y-3">
                          {result.differences.length === 0 ? (
                            <p className="text-xs text-[var(--text-secondary)]">
                              No key differences identified for this query.
                            </p>
                          ) : (
                            result.differences.map((diff, idx) => (
                              <div key={idx} className="space-y-1 text-xs">
                                <p className="font-semibold text-[var(--text-primary)]">
                                  {diff.point}
                                </p>
                                <p className="text-[var(--text-secondary)]">{diff.details}</p>
                                {diff.citations?.length > 0 && (
                                  <div className="flex flex-wrap gap-1 pt-0.5">
                                    {diff.citations.map((cit) => (
                                      <Link
                                        key={cit.chunk_id}
                                        to={`/viewer?doc=${cit.document_id}&page=${cit.page_number}`}
                                        className="rounded-full bg-[var(--bg-surface)] px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] ring-1 ring-[#164E3D]/20 hover:bg-[var(--bg-sage)] dark:text-[#DCE9D9]"
                                      >
                                        {cit.original_filename} · p.{cit.page_number}
                                      </Link>
                                    ))}
                                  </div>
                                )}
                              </div>
                            ))
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Contradictions */}
                    {result.contradictions?.length > 0 && (
                      <div className="rounded-2xl border border-amber-300 bg-amber-50/70 p-4 dark:border-amber-900/50 dark:bg-amber-950/25">
                        <h3 className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-amber-800 dark:text-amber-300">
                          <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                          Supported Contradictions
                        </h3>
                        <div className="mt-2.5 space-y-2.5 text-xs">
                          {result.contradictions.map((c, idx) => (
                            <div key={idx} className="space-y-1">
                              <p>{c.description}</p>
                              <div className="flex flex-wrap gap-1">
                                {c.citations.map((cit) => (
                                  <Link
                                    key={cit.chunk_id}
                                    to={`/viewer?doc=${cit.document_id}&page=${cit.page_number}`}
                                    className="rounded-full bg-white px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:bg-[#15241D] dark:text-[#DCE9D9]"
                                  >
                                    {cit.original_filename} · p.{cit.page_number}
                                  </Link>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Important Findings per Document */}
                    {result.important_findings?.length > 0 && (
                      <div>
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Document-Specific Findings
                        </h3>
                        <div className="mt-2.5 space-y-2.5">
                          {result.important_findings.map((finding, idx) => (
                            <div
                              key={idx}
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-3.5 text-xs"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-bold text-[var(--text-primary)]">
                                  {finding.title}
                                </span>
                                <span className="rounded-full bg-[var(--bg-sage)] px-2.5 py-0.5 text-[11px] font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                                  {finding.original_filename}
                                </span>
                              </div>
                              <p className="mt-1 text-[var(--text-secondary)]">
                                {finding.description}
                              </p>
                              {finding.page_numbers?.length > 0 && (
                                <div className="mt-2 flex flex-wrap gap-1">
                                  {finding.page_numbers.map((pg) => (
                                    <Link
                                      key={pg}
                                      to={`/viewer?doc=${finding.document_id}&page=${pg}`}
                                      className="rounded-full border border-[#164E3D]/25 px-2 py-0.5 text-[11px] font-semibold text-[#164E3D] hover:bg-[var(--bg-sage)] dark:text-[#DCE9D9]"
                                    >
                                      Open Page {pg}
                                    </Link>
                                  ))}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {/* Conclusions */}
                    {result.conclusions?.length > 0 && (
                      <div>
                        <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                          Conclusions
                        </h3>
                        <ul className="mt-2 space-y-1.5 text-xs">
                          {result.conclusions.map((c) => (
                            <li key={c} className="flex items-start gap-2">
                              <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]" />
                              <span>{c}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* All Source Citations */}
                    {result.citations?.length > 0 && (
                      <div className="border-t border-[var(--border-subtle)] pt-4">
                        <h3 className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
                          Supporting Excerpts ({result.citations.length})
                        </h3>
                        <div className="grid gap-3 sm:grid-cols-2">
                          {result.citations.map((cit) => (
                            <div
                              key={cit.chunk_id}
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3 text-xs"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="truncate font-bold">
                                  {cit.original_filename} · Page {cit.page_number}
                                </span>
                                <Link
                                  to={`/viewer?doc=${cit.document_id}&page=${cit.page_number}`}
                                  className="inline-flex shrink-0 items-center gap-1 rounded-full bg-[#164E3D] px-2.5 py-0.5 text-[11px] font-semibold text-white hover:bg-[#113D30]"
                                >
                                  <BookOpen className="h-3 w-3" />
                                  View
                                  <ArrowRight className="h-3 w-3" />
                                </Link>
                              </div>
                              <p className="mt-2 line-clamp-3 text-[var(--text-secondary)]">
                                &ldquo;{cit.relevant_excerpt}&rdquo;
                              </p>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      )}
    </DashboardLayout>
  );
}
