import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { MessageSquareText, Sparkles } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import LoadingIndicator from "../components/LoadingIndicator";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";
import { DEMO_DOCUMENTS } from "../data/demoData";

export default function PDFViewerPage() {
  const [searchParams] = useSearchParams();
  const initialId = searchParams.get("doc") || "";
  const initialPage = Math.max(1, Number(searchParams.get("page")) || 1);
  const [docs, setDocs] = useState(DEMO_DOCUMENTS);
  const [selectedId, setSelectedId] = useState(initialId || DEMO_DOCUMENTS[0].id);
  const [liveDocDetail, setLiveDocDetail] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [currentPage, setCurrentPage] = useState(initialPage);

  useEffect(() => {
    let active = true;
    documentsApi
      .list()
      .then(({ data }) => {
        if (!active) return;
        const items = (data.items || []).map((item) => mapApiDocumentToUi(item));
        if (items.length > 0) {
          setDocs(items);
          setSelectedId((prev) =>
            initialId && items.some((d) => d.id === initialId)
              ? initialId
              : prev && items.some((d) => d.id === prev)
              ? prev
              : items[0].id
          );
        }
      })
      .catch(() => {
        // Keep demo documents when backend is offline
      });
    return () => {
      active = false;
    };
  }, [initialId]);

  useEffect(() => {
    const isDemo = DEMO_DOCUMENTS.some((d) => d.id === selectedId);
    if (!selectedId || isDemo) {
      setLiveDocDetail(null);
      return;
    }

    let active = true;
    setLoadingDetail(true);
    documentsApi
      .get(selectedId)
      .then(({ data }) => {
        if (!active) return;
        setLiveDocDetail(mapApiDocumentToUi(data.document, data.pages));
      })
      .catch(() => {
        if (active) setLiveDocDetail(null);
      })
      .finally(() => {
        if (active) setLoadingDetail(false);
      });

    return () => {
      active = false;
    };
  }, [selectedId]);

  const selectedDoc = useMemo(() => {
    if (liveDocDetail && liveDocDetail.id === selectedId) {
      return liveDocDetail;
    }
    return docs.find((d) => d.id === selectedId) || docs[0];
  }, [docs, liveDocDetail, selectedId]);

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
            {docs.map((doc) => (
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
        {loadingDetail ? (
          <LoadingIndicator label="Loading extracted PDF pages..." variant="page" />
        ) : (
          <PDFViewer
            document={selectedDoc}
            currentPage={currentPage}
            onPageChange={setCurrentPage}
          />
        )}
      </div>
    </DashboardLayout>
  );
}
