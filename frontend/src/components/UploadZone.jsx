import { useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  Loader2,
  X,
} from "lucide-react";
import { BotanicalLeaves } from "./BotanicalIllustration";
import { documentsApi } from "../api/endpoints";
import { formatFileSize, mapApiDocumentToUi } from "../utils/documentMapper";

const MAX_UPLOAD_MB = 25;
const MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024;

export default function UploadZone({
  onUploadSuccess,
  compact = false,
  title = "Upload Your PDF",
  subtitle = "Drag & drop PDFs here or browse to extract pages and save metadata.",
}) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [activeFilename, setActiveFilename] = useState("");
  const [statusPhase, setStatusPhase] = useState("");
  const [error, setError] = useState("");
  const [uploadedResults, setUploadedResults] = useState([]);

  const validateFileClientSide = (file) => {
    const hasPdfExtension = file.name.toLowerCase().endsWith(".pdf");
    const hasValidMime =
      !file.type ||
      file.type === "application/pdf" ||
      file.type === "application/x-pdf";

    if (!hasPdfExtension || !hasValidMime) {
      return `"${file.name}" is not a valid PDF file (.pdf required).`;
    }
    if (file.size === 0) {
      return `"${file.name}" is empty (0 bytes).`;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      return `"${file.name}" (${formatFileSize(file.size)}) exceeds the ${MAX_UPLOAD_MB} MB limit.`;
    }
    return null;
  };

  const handleIncomingFiles = async (fileList) => {
    setError("");
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;

    setUploading(true);

    for (const file of incoming) {
      const validationError = validateFileClientSide(file);
      if (validationError) {
        setError(validationError);
        continue;
      }

      setActiveFilename(file.name);
      setProgress(0);
      setStatusPhase("Uploading PDF...");

      try {
        const { data } = await documentsApi.upload(file, (progressEvent) => {
          if (progressEvent.total) {
            const pct = Math.round((progressEvent.loaded * 100) / progressEvent.total);
            setProgress(pct);
            if (pct >= 100) {
              setStatusPhase("Extracting text & page metadata with PyPDF...");
            }
          }
        });

        setProgress(100);
        const mappedDoc = mapApiDocumentToUi(data.document);
        setUploadedResults((prev) => [mappedDoc, ...prev]);
        onUploadSuccess?.(mappedDoc);
      } catch (err) {
        setError(
          err?.message ||
            `Failed to upload "${file.name}". Ensure the backend and database connection are available.`
        );
      }
    }

    setUploading(false);
    setActiveFilename("");
    setStatusPhase("");
    if (inputRef.current) {
      inputRef.current.value = "";
    }
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    if (!uploading) {
      handleIncomingFiles(event.dataTransfer.files);
    }
  };

  const dismissResult = (id) => {
    setUploadedResults((prev) => prev.filter((item) => item.id !== id));
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setIsDragging(true);
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={handleDrop}
      className={`sage-card relative overflow-hidden rounded-2xl transition-all ${
        isDragging ? "ring-2 ring-[#164E3D]" : "hover:border-[#164E3D]/35"
      } ${compact ? "p-5" : "p-6"}`}
    >
      <BotanicalLeaves className="pointer-events-none absolute -right-3 -bottom-3 h-28 w-36 text-[#164E3D] dark:text-[#DCE9D9]" />

      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        disabled={uploading}
        className="sr-only"
        onChange={(e) => handleIncomingFiles(e.target.files)}
        aria-label="Select PDF documents to upload"
      />

      <div className="relative z-10 flex flex-col justify-between gap-4">
        <div>
          <h3 className="text-xl font-bold text-[var(--text-primary)]">{title}</h3>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">{subtitle}</p>
          <p className="mt-1 text-[11px] font-medium text-[var(--text-secondary)]">
            PDF only · Max {MAX_UPLOAD_MB} MB per file
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4">
          <button
            type="button"
            disabled={uploading}
            onClick={() => inputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30] disabled:cursor-not-allowed disabled:opacity-60"
          >
            {uploading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Processing...
              </>
            ) : (
              <>
                Upload PDF
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </>
            )}
          </button>

          {!compact && (
            <div className="flex h-16 w-14 flex-col items-center justify-center rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] shadow-xs">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-[#164E3D] text-white">
                <FileUp className="h-4 w-4" aria-hidden="true" />
              </span>
              <span className="mt-1 text-[9px] font-bold tracking-wider text-[var(--text-secondary)] uppercase">
                PDF
              </span>
            </div>
          )}
        </div>

        {uploading && (
          <div
            role="status"
            aria-live="polite"
            className="space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3"
          >
            <div className="flex items-center justify-between text-xs font-semibold">
              <span className="truncate pr-2">{activeFilename}</span>
              <span className="tabular-nums text-[#164E3D] dark:text-[#DCE9D9]">
                {progress}%
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-surface-muted)]">
              <div
                className="h-full rounded-full bg-[#164E3D] transition-all duration-200"
                style={{ width: `${progress}%` }}
              />
            </div>
            <p className="text-[11px] text-[var(--text-secondary)]">{statusPhase}</p>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="flex w-full items-start gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2.5 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {uploadedResults.length > 0 && (
          <div className="w-full space-y-2 pt-1">
            {uploadedResults.map((doc) => (
              <div
                key={doc.id}
                className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]"
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <p className="truncate font-semibold text-[var(--text-primary)]">
                      {doc.title}
                    </p>
                    <p className="text-[11px] text-[var(--text-secondary)]">
                      {doc.size} · {doc.pages} pages · {doc.status} ·{" "}
                      {doc.isIndexed ? "Indexed for AI" : `Index: ${doc.embeddingStatus}`}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => dismissResult(doc.id)}
                  className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-muted)]"
                  aria-label={`Dismiss ${doc.title}`}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
