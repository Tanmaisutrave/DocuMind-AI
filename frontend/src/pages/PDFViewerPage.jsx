import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { MessageSquareText, Sparkles } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import { DEMO_DOCUMENTS } from "../data/demoData";

export default function PDFViewerPage() {
  const [searchParams] = useSearchParams();
  const initialId = searchParams.get("doc") || DEMO_DOCUMENTS[0].id;
  const [selectedId, setSelectedId] = useState(initialId);
  const [currentPage, setCurrentPage] = useState(1);

  const selectedDoc = useMemo(
    () => DEMO_DOCUMENTS.find((d) => d.id === selectedId) || DEMO_DOCUMENTS[0],
    [selectedId]
  );

  return (
    <DashboardLayout fullBleed>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-editorial text-2xl sm:text-3xl">PDF Viewer</h1>
          <select
            aria-label="Select PDF document"
            value={selectedId}
            onChange={(e) => {
              setSelectedId(e.target.value);
              setCurrentPage(1);
            }}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-semibold text-[var(--text-primary)] focus:border-[#164E3D] focus:outline-none"
          >
            {DEMO_DOCUMENTS.map((doc) => (
              <option key={doc.id} value={doc.id}>
                {doc.title} ({doc.pages} pages)
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-2">
          <Link
            to={`/summaries?doc=${selectedDoc.id}`}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-surface-muted)]"
          >
            <Sparkles className="h-3.5 w-3.5 text-[#C99B62]" aria-hidden="true" />
            Summary
          </Link>
          <Link
            to={`/chat?doc=${selectedDoc.id}`}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#164E3D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#113D30]"
          >
            <MessageSquareText className="h-3.5 w-3.5" aria-hidden="true" />
            Ask AI
          </Link>
        </div>
      </div>

      <div className="h-[calc(100vh-11.5rem)] min-h-[480px]">
        <PDFViewer
          document={selectedDoc}
          currentPage={currentPage}
          onPageChange={setCurrentPage}
        />
      </div>
    </DashboardLayout>
  );
}
