import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  Filter,
  LayoutGrid,
  List,
  Plus,
  RefreshCw,
  UploadCloud,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import DocumentCard from "../components/DocumentCard";
import UploadZone from "../components/UploadZone";
import EmptyState from "../components/EmptyState";
import LoadingIndicator from "../components/LoadingIndicator";
import ConfirmationModal from "../components/ConfirmationModal";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";

export default function DocumentLibraryPage() {
  const [searchParams] = useSearchParams();
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [apiError, setApiError] = useState("");
  const [searchQuery, setSearchQuery] = useState(searchParams.get("q") || "");
  const [statusFilter, setStatusFilter] = useState("all");
  const [sortBy, setSortBy] = useState("recent");
  const [viewMode, setViewMode] = useState("grid");
  const [showUpload, setShowUpload] = useState(true);
  const [docToDelete, setDocToDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const fetchDocuments = useCallback(async () => {
    setLoading(true);
    setApiError("");
    try {
      const { data } = await documentsApi.list();
      const mapped = (data.items || []).map((item) => mapApiDocumentToUi(item));
      setDocuments(mapped);
    } catch (err) {
      setApiError(
        err?.message ||
          "Unable to load documents. Verify the FastAPI server and database connection are available."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDocuments();
  }, [fetchDocuments]);

  const filteredDocuments = useMemo(() => {
    const filtered = documents.filter((doc) => {
      const matchesStatus =
        statusFilter === "all" || doc.rawStatus === statusFilter;
      const matchesQuery =
        doc.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
        doc.description.toLowerCase().includes(searchQuery.toLowerCase());
      return matchesStatus && matchesQuery;
    });

    if (sortBy === "pages") {
      return [...filtered].sort((a, b) => b.pages - a.pages);
    }
    if (sortBy === "title") {
      return [...filtered].sort((a, b) => a.title.localeCompare(b.title));
    }
    return filtered;
  }, [documents, searchQuery, statusFilter, sortBy]);

  const handleUploadSuccess = (createdDoc) => {
    setDocuments((prev) => [createdDoc, ...prev]);
    setApiError("");
  };

  const handleConfirmDelete = async () => {
    if (!docToDelete) return;
    setDeleting(true);
    try {
      await documentsApi.remove(docToDelete.id);
      setDocuments((prev) => prev.filter((item) => item.id !== docToDelete.id));
      setDocToDelete(null);
    } catch (err) {
      setApiError(err?.message || "Failed to delete document.");
      setDocToDelete(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search uploaded PDFs..."
    >
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">My Documents</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Upload PDF documents, extract page text with PyPDF, and manage your library.
          </p>
        </div>

        <div className="flex items-center gap-2.5 self-start">
          <button
            type="button"
            onClick={fetchDocuments}
            className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4 py-2.5 text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-surface-muted)]"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => setShowUpload((prev) => !prev)}
            className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30]"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            {showUpload ? "Hide Upload" : "Upload PDF"}
          </button>
        </div>
      </div>

      {showUpload && (
        <div className="mt-5">
          <UploadZone compact onUploadSuccess={handleUploadSuccess} />
        </div>
      )}

      {apiError && (
        <div
          role="alert"
          className="mt-5 flex items-start gap-2.5 rounded-2xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{apiError}</span>
        </div>
      )}

      {/* Filter, Sort & Grid/List View Controls */}
      <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-secondary)]">
            <Filter className="h-3.5 w-3.5" aria-hidden="true" />
            Status:
          </span>

          {[
            { id: "all", label: `All (${documents.length})` },
            { id: "processed", label: "Processed" },
            { id: "failed", label: "Failed" },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setStatusFilter(item.id)}
              className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                statusFilter === item.id
                  ? "bg-[#164E3D] text-white"
                  : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2.5">
          <select
            aria-label="Sort documents"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-semibold text-[var(--text-primary)] focus:border-[#164E3D] focus:outline-none"
          >
            <option value="recent">Sort: Recent</option>
            <option value="pages">Sort: Most Pages</option>
            <option value="title">Sort: Title (A–Z)</option>
          </select>

          <div
            className="flex items-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5"
            role="group"
            aria-label="Document view mode"
          >
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              className={`rounded-lg p-1.5 transition-colors ${
                viewMode === "grid"
                  ? "bg-[#164E3D] text-white"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
              aria-label="Grid view"
              aria-pressed={viewMode === "grid"}
            >
              <LayoutGrid className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("list")}
              className={`rounded-lg p-1.5 transition-colors ${
                viewMode === "list"
                  ? "bg-[#164E3D] text-white"
                  : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              }`}
              aria-label="List view"
              aria-pressed={viewMode === "list"}
            >
              <List className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </div>

      {/* Document Grid / List */}
      <div className="mt-6">
        {loading ? (
          <LoadingIndicator label="Loading documents from database..." variant="page" />
        ) : filteredDocuments.length > 0 ? (
          viewMode === "grid" ? (
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
              {filteredDocuments.map((doc) => (
                <DocumentCard
                  key={doc.id}
                  document={doc}
                  variant="grid"
                  onDelete={(target) => setDocToDelete(target)}
                />
              ))}
            </div>
          ) : (
            <div className="space-y-3">
              {filteredDocuments.map((doc) => (
                <DocumentCard
                  key={doc.id}
                  document={doc}
                  variant="list"
                  onDelete={(target) => setDocToDelete(target)}
                />
              ))}
            </div>
          )
        ) : (
          <EmptyState
            icon={UploadCloud}
            title={
              searchQuery || statusFilter !== "all"
                ? "No matching documents found"
                : "No PDFs uploaded yet"
            }
            description={
              searchQuery || statusFilter !== "all"
                ? "Try clearing your search or status filter."
                : "Drop a PDF into the upload card above to extract pages and store it in your library."
            }
            actionLabel={
              searchQuery || statusFilter !== "all" ? "Reset Filters" : undefined
            }
            onAction={() => {
              setSearchQuery("");
              setStatusFilter("all");
            }}
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(docToDelete)}
        destructive
        title="Delete Document"
        message={`Permanently delete "${docToDelete?.title}" from the database and remove its stored PDF file?`}
        confirmLabel={deleting ? "Deleting..." : "Delete"}
        onConfirm={handleConfirmDelete}
        onCancel={() => !deleting && setDocToDelete(null)}
      />
    </DashboardLayout>
  );
}
