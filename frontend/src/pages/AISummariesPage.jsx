import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  Check,
  Download,
  MessageSquareText,
  Sparkles,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import { PdfThumbnail } from "../components/DocumentCard";
import { DEMO_DOCUMENTS, DEMO_SUMMARIES } from "../data/demoData";

const SUMMARY_TABS = [
  { id: "summary", label: "Summary" },
  { id: "takeaways", label: "Key Takeaways" },
  { id: "topics", label: "Important Topics" },
  { id: "questions", label: "Suggested Questions" },
];

export default function AISummariesPage() {
  const [searchParams] = useSearchParams();
  const initialDocId = searchParams.get("doc") || DEMO_DOCUMENTS[0].id;
  const [selectedDocId, setSelectedDocId] = useState(initialDocId);
  const [activeTab, setActiveTab] = useState("summary");
  const [previewNote, setPreviewNote] = useState("");

  const activeDoc = useMemo(
    () => DEMO_DOCUMENTS.find((d) => d.id === selectedDocId) || DEMO_DOCUMENTS[0],
    [selectedDocId]
  );

  const summaryData = DEMO_SUMMARIES[activeDoc.id];

  const handleExport = (format = "md") => {
    if (!summaryData) return;
    const content = [
      `# ${activeDoc.title} — AI Summary`,
      "",
      "## Summary",
      summaryData.summary,
      "",
      "## Key Takeaways",
      ...summaryData.keyTakeaways.map((t) => `- ${t}`),
      "",
      "## Important Topics",
      summaryData.topics.join(", "),
      "",
      "## Suggested Questions",
      ...summaryData.suggestedQuestions.map((q) => `- ${q}`),
    ].join("\n");

    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${activeDoc.title.replace(/\.pdf$/i, "")}-summary.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <DashboardLayout>
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">Document Summary</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Document overview, AI summary, key takeaways, topics, and exportable notes.
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            setPreviewNote(
              "Demo UI Notice: Live Gemini summary generation activates once backend summary endpoints are connected."
            )
          }
          className="inline-flex items-center gap-2 self-start rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
        >
          <Sparkles className="h-4 w-4 text-[#C99B62]" aria-hidden="true" />
          Generate Summary
        </button>
      </div>

      {previewNote && (
        <div className="mt-4 rounded-xl border border-[#C99B62]/35 bg-[#C99B62]/10 px-4 py-2.5 text-xs text-[var(--text-primary)]">
          {previewNote}
        </div>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        {/* Document Overview Card */}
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
            onChange={(e) => setSelectedDocId(e.target.value)}
            className="mt-2 w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 text-sm font-semibold focus:border-[#164E3D] focus:outline-none"
          >
            {DEMO_DOCUMENTS.map((doc) => (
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
              {activeDoc.pages} pages · Uploaded {activeDoc.uploadedAt}
            </p>
            <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
              {activeDoc.description}
            </p>
          </div>

          <div className="mt-5 flex flex-col gap-2">
            <button
              type="button"
              disabled={!summaryData}
              onClick={() => handleExport("md")}
              className="flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:opacity-45"
            >
              <Download className="h-4 w-4" aria-hidden="true" />
              Export Summary (.md)
            </button>
            <Link
              to={`/chat?doc=${activeDoc.id}`}
              className="flex w-full items-center justify-center gap-2 rounded-full border border-[var(--border-subtle)] py-2.5 text-xs font-semibold text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-surface-muted)]"
            >
              <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
              Discuss in AI Workspace
            </Link>
          </div>
        </aside>

        {/* Summary, Takeaways, Topics, Suggested Questions */}
        <section className="surface-card rounded-2xl p-6 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-subtle)] pb-4">
            <div className="flex flex-wrap gap-2">
              {SUMMARY_TABS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`rounded-full px-4 py-1.5 text-xs font-semibold transition-colors ${
                    activeTab === tab.id
                      ? "bg-[#164E3D] text-white"
                      : "bg-[var(--bg-surface-muted)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <span className="rounded-full bg-[#C99B62]/15 px-2.5 py-0.5 text-[11px] font-semibold text-[#C99B62]">
              Sample Preview
            </span>
          </div>

          {!summaryData ? (
            <div className="mt-6">
              <EmptyState
                icon={Sparkles}
                title="No sample summary cached for this file"
                description="Choose Machine Learning Notes.pdf or Data Science Handbook.pdf to preview the full AI summary layout."
              />
            </div>
          ) : (
            <div className="mt-6 space-y-6">
              {activeTab === "summary" && (
                <div className="space-y-5">
                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                      AI Summary
                    </h3>
                    <p className="mt-2 text-sm leading-relaxed text-[var(--text-primary)]">
                      {summaryData.summary}
                    </p>
                  </div>

                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                      Key Takeaways
                    </h3>
                    <ul className="mt-2.5 space-y-2.5">
                      {summaryData.keyTakeaways.map((item) => (
                        <li key={item} className="flex items-start gap-2.5 text-sm">
                          <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                            <Check className="h-3.5 w-3.5" aria-hidden="true" />
                          </span>
                          <span>{item}</span>
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-[#C99B62]">
                      Important Topics
                    </h3>
                    <div className="mt-2.5 flex flex-wrap gap-2">
                      {summaryData.topics.map((topic) => (
                        <span
                          key={topic}
                          className="rounded-full bg-[var(--bg-sage)] px-3.5 py-1 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]"
                        >
                          {topic}
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {activeTab === "takeaways" && (
                <ul className="space-y-3">
                  {summaryData.keyTakeaways.map((item, idx) => (
                    <li
                      key={item}
                      className="flex items-start gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 p-3.5 text-sm"
                    >
                      <span className="font-bold text-[#C99B62]">0{idx + 1}</span>
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              )}

              {activeTab === "topics" && (
                <div className="flex flex-wrap gap-2.5">
                  {summaryData.topics.map((topic) => (
                    <span
                      key={topic}
                      className="rounded-full bg-[var(--bg-sage)] px-4 py-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]"
                    >
                      {topic}
                    </span>
                  ))}
                </div>
              )}

              {activeTab === "questions" && (
                <div className="space-y-2.5">
                  {summaryData.suggestedQuestions.map((q) => (
                    <Link
                      key={q}
                      to={`/chat?doc=${activeDoc.id}`}
                      className="flex items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3 text-sm font-medium transition-colors hover:border-[#164E3D]/40"
                    >
                      <span>{q}</span>
                      <ArrowRight className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]" />
                    </Link>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </DashboardLayout>
  );
}
