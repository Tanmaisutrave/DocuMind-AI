import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Check,
  Download,
  FileText,
  Sparkles,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import EmptyState from "../components/EmptyState";
import { DEMO_DOCUMENTS, DEMO_SUMMARIES } from "../data/demoData";

const SUMMARY_TABS = [
  { id: "summary", label: "Summary" },
  { id: "takeaways", label: "Key Takeaways" },
  { id: "topics", label: "Topics" },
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

  const handleDownload = () => {
    if (!summaryData) return;
    const text = [
      `DocuMind AI Summary — ${activeDoc.title}`,
      "",
      "SUMMARY:",
      summaryData.summary,
      "",
      "KEY TAKEAWAYS:",
      ...summaryData.keyTakeaways.map((t) => `- ${t}`),
      "",
      "TOPICS:",
      summaryData.topics.join(", "),
    ].join("\n");

    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${activeDoc.title.replace(/\.pdf$/i, "")}-summary.txt`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <DashboardLayout>
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">Document Summary</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Structured executive summaries, takeaways, and topics extracted from your PDFs.
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            setPreviewNote(
              "Preview mode: live Gemini summary regeneration connects when backend summary endpoints are active."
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
        {/* Document Sidebar Card */}
        <div className="surface-card rounded-2xl p-5 lg:col-span-4">
          <label
            htmlFor="summary-doc-select"
            className="text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]"
          >
            Selected Document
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

          <div className="mt-5 rounded-2xl bg-[var(--bg-sage)]/55 p-5 text-center">
            <div className="mx-auto mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#164E3D] text-white">
              <FileText className="h-7 w-7" aria-hidden="true" />
            </div>
            <h2 className="text-base font-bold">{activeDoc.title}</h2>
            <p className="mt-1 text-xs text-[var(--text-secondary)]">
              {activeDoc.pages} pages · {activeDoc.collectionName}
            </p>
          </div>

          <button
            type="button"
            disabled={!summaryData}
            onClick={handleDownload}
            className="mt-5 flex w-full items-center justify-center gap-2 rounded-full bg-[#164E3D] py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:opacity-45"
          >
            <Download className="h-4 w-4" aria-hidden="true" />
            Download Summary
          </button>
        </div>

        {/* Summary Content Card */}
        <div className="surface-card rounded-2xl p-6 lg:col-span-8">
          <div className="flex flex-wrap gap-2 border-b border-[var(--border-subtle)] pb-4">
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

          {!summaryData ? (
            <div className="mt-6">
              <EmptyState
                icon={Sparkles}
                title="No cached summary preview for this document"
                description="Select Machine Learning Notes.pdf or Data Science Handbook.pdf to inspect the sample summary layout."
              />
            </div>
          ) : (
            <div className="mt-6">
              {activeTab === "summary" && (
                <div className="space-y-4">
                  <p className="text-sm leading-relaxed text-[var(--text-primary)]">
                    {summaryData.summary}
                  </p>
                  <ul className="space-y-2.5 pt-2">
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
                    <div
                      key={q}
                      className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3 text-sm font-medium"
                    >
                      {q}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
