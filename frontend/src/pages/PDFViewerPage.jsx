import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertCircle, BookOpen, MessageSquareText, Sparkles, UploadCloud } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import PDFViewer from "../components/PDFViewer";
import LoadingIndicator from "../components/LoadingIndicator";
import EmptyState from "../components/EmptyState";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";

export default function PDFViewerPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const initialId = searchParams.get("doc") || "";
  const initialPage = Math.max(1, Number(searchParams.get("page")) || 1);

  const [docs, setDocs] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [errorMsg, setErrorMsg] = useState("");
  const [selectedId, setSelectedId] = useState(initialId);
  const [liveDocDetail, setLiveDocDetail] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [currentPage, setCurrentPage] = useState(initialPage);

  useEffect(() => {
    let active = true;
    setLoadingList(true);
    setErrorMsg("");
    documentsApi
      .list({ limit: 100 })
      .then(({ data }) => {
        if (!active) return;
        const items = (data.items || []).map((item) => mapApiDocumentToUi(item));
        setDocs(items);
        if (items.length > 0) {
          setSelectedId((prev) =>
            initialId && items.some((d) => d.id === initialId)
              ? initialId
              : prev && items.some((d) => d.id === prev)
              ? prev
              : items[0].id
          );
        } else {
          setSelectedId("");
        }
      })
      .catch((err) => {
        if (active) {
          setErrorMsg(err?.message || "Unable to load your uploaded PDFs.");
        }
      })
      .finally(() => {
        if (active) setLoadingList(false);
      });
    return () => {
      active = false;
    };
  }, [initialId]);

  useEffect(() => {
    if (!selectedId) {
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
      .catch((err) => {
        if (active) {
          setLiveDocDetail(null);
          setErrorMsg(err?.message || "Failed to load extracted PDF pages.");
        }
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
    return docs.find((d) => d.id === selectedId) || null;
  }, [docs, liveDocDetail, selectedId]);

  return (
    <DashboardLayout fullBleed>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-editorial text-2xl sm:text-3xl">PDF Viewer</h1>
          {docs.length > 0 && (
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
          )}
        </div>

        {selectedDoc && (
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
        )}
      </div>

      {errorMsg && (
        <div
          role="alert"
          className="mb-4 flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-4 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{errorMsg}</span>
        </div>
      )}

      <div className="h-[calc(100vh-11.5rem)] min-h-[480px]">
        {loadingList || loadingDetail ? (
          <LoadingIndicator label="Loading extracted PDF pages..." variant="page" />
        ) : !selectedDoc ? (
          <EmptyState
            icon={docs.length === 0 ? UploadCloud : BookOpen}
            title="No PDF documents uploaded yet"
            description="Upload a PDF in My Documents to inspect extracted pages and jump to source citations."
            actionLabel="Go to My Documents"
            onAction={() => navigate("/documents")}
          />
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
