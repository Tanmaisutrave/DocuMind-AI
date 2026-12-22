import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Filter, Plus, UploadCloud } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import DocumentCard from "../components/DocumentCard";
import UploadZone from "../components/UploadZone";
import EmptyState from "../components/EmptyState";
import ConfirmationModal from "../components/ConfirmationModal";
import { DEMO_COLLECTIONS, DEMO_DOCUMENTS } from "../data/demoData";

export default function DocumentLibraryPage() {
  const [searchParams] = useSearchParams();
  const [documents, setDocuments] = useState(DEMO_DOCUMENTS);
  const [searchQuery, setSearchQuery] = useState(searchParams.get("q") || "");
  const [selectedCollection, setSelectedCollection] = useState("all");
  const [showUpload, setShowUpload] = useState(false);
  const [docToDelete, setDocToDelete] = useState(null);

  const filteredDocuments = useMemo(() => {
    return documents.filter((doc) => {
      const matchesCollection =
        selectedCollection === "all" || doc.collectionId === selectedCollection;
      const matchesQuery =
        doc.title.toLowerCase().includes(searchQuery.toLowerCase()) ||
        doc.description.toLowerCase().includes(searchQuery.toLowerCase());
      return matchesCollection && matchesQuery;
    });
  }, [documents, searchQuery, selectedCollection]);

  const handleConfirmDelete = () => {
    if (!docToDelete) return;
    setDocuments((prev) => prev.filter((item) => item.id !== docToDelete.id));
    setDocToDelete(null);
  };

  return (
    <DashboardLayout
      searchQuery={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Search PDF library..."
    >
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">My Documents</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Manage, filter, and explore your uploaded PDF knowledge base.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowUpload((prev) => !prev)}
          className="inline-flex items-center gap-2 self-start rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30]"
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          {showUpload ? "Hide Upload" : "Upload PDF"}
        </button>
      </div>

      {showUpload && (
        <div className="mt-5">
          <UploadZone compact />
        </div>
      )}

      {/* Collection Filters */}
      <div className="mt-6 flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-secondary)]">
          <Filter className="h-3.5 w-3.5" aria-hidden="true" />
          Collection:
        </span>

        <button
          type="button"
          onClick={() => setSelectedCollection("all")}
          className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition-colors ${
            selectedCollection === "all"
              ? "bg-[#164E3D] text-white"
              : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          }`}
        >
          All Documents ({documents.length})
        </button>

        {DEMO_COLLECTIONS.map((col) => (
          <button
            key={col.id}
            type="button"
            onClick={() => setSelectedCollection(col.id)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              selectedCollection === col.id
                ? "bg-[#164E3D] text-white"
                : "border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            {col.name}
          </button>
        ))}
      </div>

      {/* Document Grid */}
      <div className="mt-6">
        {filteredDocuments.length > 0 ? (
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {filteredDocuments.map((doc) => (
              <DocumentCard
                key={doc.id}
                document={doc}
                onDelete={(target) => setDocToDelete(target)}
              />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={UploadCloud}
            title="No matching documents found"
            description="Try clearing your search filter or upload a new PDF document."
            actionLabel="Reset Filters"
            onAction={() => {
              setSearchQuery("");
              setSelectedCollection("all");
            }}
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(docToDelete)}
        destructive
        title="Delete Document"
        message={`Remove "${docToDelete?.title}" from this preview list? In production this also cleans up FAISS vectors and stored PDF files.`}
        confirmLabel="Delete"
        onConfirm={handleConfirmDelete}
        onCancel={() => setDocToDelete(null)}
      />
    </DashboardLayout>
  );
}
