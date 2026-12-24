import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FolderKanban, FolderPlus, Plus, Trash2, UploadCloud } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import DocumentCard from "../components/DocumentCard";
import EmptyState from "../components/EmptyState";
import LoadingIndicator from "../components/LoadingIndicator";
import ConfirmationModal from "../components/ConfirmationModal";
import { documentsApi } from "../api/endpoints";
import { mapApiDocumentToUi } from "../utils/documentMapper";
import { useAuth } from "../context/AuthContext";

function loadUserCollections(userId) {
  try {
    const raw = localStorage.getItem(`documind_collections_${userId || "user"}`);
    if (!raw) {
      return [
        {
          id: "all-docs",
          name: "All My PDFs",
          description: "All uploaded documents belonging to your authenticated account.",
          docIds: [],
          builtIn: true,
        },
      ];
    }
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) && parsed.length > 0 ? parsed : [];
  } catch {
    return [
      {
        id: "all-docs",
        name: "All My PDFs",
        description: "All uploaded documents belonging to your authenticated account.",
        docIds: [],
        builtIn: true,
      },
    ];
  }
}

export default function CollectionsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [collections, setCollections] = useState(() => loadUserCollections(user?.id));
  const [activeCollectionId, setActiveCollectionId] = useState("all-docs");
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [toDelete, setToDelete] = useState(null);

  const persistCollections = useCallback(
    (next) => {
      setCollections(next);
      localStorage.setItem(
        `documind_collections_${user?.id || "user"}`,
        JSON.stringify(next)
      );
    },
    [user?.id]
  );

  useEffect(() => {
    let active = true;
    setLoading(true);
    documentsApi
      .list({ limit: 100 })
      .then(({ data }) => {
        if (!active) return;
        setDocs((data.items || []).map((item) => mapApiDocumentToUi(item)));
      })
      .catch(() => {
        if (active) setDocs([]);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const activeCollection =
    collections.find((c) => c.id === activeCollectionId) || collections[0];

  const docsInCollection = useMemo(() => {
    if (!activeCollection || activeCollection.builtIn) return docs;
    return docs.filter((d) => activeCollection.docIds.includes(d.id));
  }, [activeCollection, docs]);

  const handleCreateCollection = (event) => {
    event.preventDefault();
    if (!newName.trim()) return;
    const created = {
      id: `col-${Date.now()}`,
      name: newName.trim(),
      description: newDesc.trim() || "Custom document group.",
      docIds: [],
      builtIn: false,
    };
    const next = [...collections, created];
    persistCollections(next);
    setActiveCollectionId(created.id);
    setNewName("");
    setNewDesc("");
    setShowCreate(false);
  };

  const handleToggleDocInCollection = (docId) => {
    if (!activeCollection || activeCollection.builtIn) return;
    const next = collections.map((c) => {
      if (c.id !== activeCollection.id) return c;
      const exists = c.docIds.includes(docId);
      return {
        ...c,
        docIds: exists ? c.docIds.filter((id) => id !== docId) : [...c.docIds, docId],
      };
    });
    persistCollections(next);
  };

  const handleDeleteCollection = () => {
    if (!toDelete || toDelete.builtIn) return;
    const remaining = collections.filter((c) => c.id !== toDelete.id);
    persistCollections(remaining);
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
            Organize your uploaded PDFs into browser-saved workspace folders.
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
            placeholder="Collection name (e.g., Research Papers)"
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
          const count = col.builtIn
            ? docs.length
            : docs.filter((d) => col.docIds.includes(d.id)).length;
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
                {!col.builtIn && (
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
                )}
              </div>
              <h2 className="mt-3 text-base font-bold">{col.name}</h2>
              <p className="mt-1 line-clamp-2 text-xs text-[var(--text-secondary)]">
                {col.description}
              </p>
              <p className="mt-4 text-xs font-semibold text-[var(--text-secondary)]">
                {count} document{count === 1 ? "" : "s"}
              </p>
            </div>
          );
        })}
      </div>

      {/* Assign PDFs to custom collection */}
      {activeCollection && !activeCollection.builtIn && docs.length > 0 && (
        <div className="surface-card mt-6 rounded-2xl p-4">
          <p className="mb-2.5 text-xs font-bold uppercase tracking-wider text-[var(--text-secondary)]">
            Toggle PDFs in &ldquo;{activeCollection.name}&rdquo;
          </p>
          <div className="flex flex-wrap gap-2">
            {docs.map((doc) => {
              const assigned = activeCollection.docIds.includes(doc.id);
              return (
                <button
                  key={doc.id}
                  type="button"
                  onClick={() => handleToggleDocInCollection(doc.id)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition-colors ${
                    assigned
                      ? "border-[#164E3D] bg-[#164E3D] text-white"
                      : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 text-[var(--text-primary)]"
                  }`}
                >
                  <Plus className={`h-3 w-3 ${assigned ? "rotate-45" : ""}`} />
                  {doc.title}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Documents inside active collection */}
      <div className="mt-8">
        <h2 className="mb-4 text-lg font-bold">
          {activeCollection ? `Documents in ${activeCollection.name}` : "Collection Documents"}
        </h2>
        {loading ? (
          <LoadingIndicator label="Loading your PDFs..." />
        ) : docsInCollection.length > 0 ? (
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {docsInCollection.map((doc) => (
              <DocumentCard key={doc.id} document={doc} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={UploadCloud}
            title={
              docs.length === 0
                ? "No PDF documents uploaded yet"
                : "No documents assigned to this collection"
            }
            description={
              docs.length === 0
                ? "Upload PDFs in My Documents first to organize them here."
                : "Use the toggles above to assign your uploaded PDFs to this folder."
            }
            actionLabel={docs.length === 0 ? "Go to My Documents" : undefined}
            onAction={() => navigate("/documents")}
          />
        )}
      </div>

      <ConfirmationModal
        open={Boolean(toDelete)}
        destructive
        title="Delete Collection"
        message={`Remove folder "${toDelete?.name}"? Your uploaded PDFs themselves remain in My Documents.`}
        confirmLabel="Delete"
        onConfirm={handleDeleteCollection}
        onCancel={() => setToDelete(null)}
      />
    </DashboardLayout>
  );
}
