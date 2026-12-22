import { useState } from "react";
import { FolderKanban, FolderPlus, Trash2 } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import DocumentCard from "../components/DocumentCard";
import EmptyState from "../components/EmptyState";
import ConfirmationModal from "../components/ConfirmationModal";
import { DEMO_COLLECTIONS, DEMO_DOCUMENTS } from "../data/demoData";

export default function CollectionsPage() {
  const [collections, setCollections] = useState(DEMO_COLLECTIONS);
  const [activeCollectionId, setActiveCollectionId] = useState(DEMO_COLLECTIONS[0].id);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [toDelete, setToDelete] = useState(null);

  const activeCollection = collections.find((c) => c.id === activeCollectionId);
  const docsInCollection = DEMO_DOCUMENTS.filter(
    (d) => d.collectionId === activeCollectionId
  );

  const handleCreateCollection = (event) => {
    event.preventDefault();
    if (!newName.trim()) return;
    const created = {
      id: `col-${Date.now()}`,
      name: newName.trim(),
      description: newDesc.trim() || "Custom document collection.",
      documentCount: 0,
      totalPages: 0,
      updatedAt: "Just now",
      accent: "#164E3D",
    };
    setCollections((prev) => [created, ...prev]);
    setActiveCollectionId(created.id);
    setNewName("");
    setNewDesc("");
    setShowCreate(false);
  };

  const handleDeleteCollection = () => {
    if (!toDelete) return;
    const remaining = collections.filter((c) => c.id !== toDelete.id);
    setCollections(remaining);
    if (activeCollectionId === toDelete.id && remaining[0]) {
      setActiveCollectionId(remaining[0].id);
    }
    setToDelete(null);
  };

  return (
    <DashboardLayout>
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="font-editorial text-3xl sm:text-4xl">Collections</h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Group related PDFs into focused workspaces for scoped semantic search.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowCreate((prev) => !prev)}
          className="inline-flex items-center gap-2 self-start rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#113D30]"
        >
          <FolderPlus className="h-4 w-4" aria-hidden="true" />
          New Collection
        </button>
      </div>

      {showCreate && (
        <form
          onSubmit={handleCreateCollection}
          className="surface-card mt-5 grid gap-3 rounded-2xl p-5 sm:grid-cols-12"
        >
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="Collection name (e.g., Legal Contracts)"
            aria-label="Collection name"
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-3.5 py-2 text-sm focus:border-[#164E3D] focus:outline-none sm:col-span-4"
          />
          <input
            type="text"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            placeholder="Short description..."
            aria-label="Collection description"
            className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-3.5 py-2 text-sm focus:border-[#164E3D] focus:outline-none sm:col-span-6"
          />
          <button
            type="submit"
            className="rounded-xl bg-[#164E3D] px-4 py-2 text-sm font-semibold text-white hover:bg-[#113D30] sm:col-span-2"
          >
            Create
          </button>
        </form>
      )}

      {/* Collection Cards */}
      <div className="mt-6 grid gap-4 md:grid-cols-3">
        {collections.map((col) => {
          const isSelected = col.id === activeCollectionId;
          return (
            <div
              key={col.id}
              className={`surface-card cursor-pointer rounded-2xl p-5 transition-all ${
                isSelected ? "ring-2 ring-[#164E3D]" : "hover:-translate-y-0.5"
              }`}
              onClick={() => setActiveCollectionId(col.id)}
            >
              <div className="flex items-start justify-between gap-2">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]">
                  <FolderKanban className="h-5 w-5" aria-hidden="true" />
                </span>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setToDelete(col);
                  }}
                  className="rounded-lg p-1.5 text-[var(--text-secondary)] hover:bg-red-500/10 hover:text-red-600"
                  aria-label={`Delete ${col.name}`}
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
              <h2 className="mt-3 text-base font-bold">{col.name}</h2>
              <p className="mt-1 line-clamp-2 text-xs text-[var(--text-secondary)]">
                {col.description}
              </p>
              <div className="mt-4 flex items-center justify-between text-xs font-semibold text-[var(--text-secondary)]">
                <span>{col.documentCount} documents</span>
                <span>{col.totalPages} pages</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Documents inside active collection */}
      <div className="mt-8">
        <h2 className="mb-4 text-lg font-bold">
          {activeCollection ? `Documents in ${activeCollection.name}` : "Collection Documents"}
        </h2>
        {docsInCollection.length > 0 ? (
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {docsInCollection.map((doc) => (
              <DocumentCard key={doc.id} document={doc} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={FolderKanban}
            title="No documents in this collection yet"
            description="Assign uploaded PDFs to this collection from your Document Library."
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(toDelete)}
        destructive
        title="Delete Collection"
        message={`Remove "${toDelete?.name}" from this preview? Documents themselves remain in your library.`}
        confirmLabel="Delete"
        onConfirm={handleDeleteCollection}
        onCancel={() => setToDelete(null)}
      />
    </DashboardLayout>
  );
}
