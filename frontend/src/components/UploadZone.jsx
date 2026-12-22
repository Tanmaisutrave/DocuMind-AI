import { useRef, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  X,
} from "lucide-react";
import { BotanicalLeaves } from "./BotanicalIllustration";

export default function UploadZone({
  onFilesSelected,
  compact = false,
  title = "Upload Your PDF",
  subtitle = "Start asking questions about your documents.",
}) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [error, setError] = useState("");

  const handleIncomingFiles = (fileList) => {
    setError("");
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;

    const validPdfs = incoming.filter(
      (file) =>
        file.type === "application/pdf" ||
        file.name.toLowerCase().endsWith(".pdf")
    );

    if (validPdfs.length !== incoming.length) {
      setError("Only PDF (.pdf) documents are supported.");
    }

    if (validPdfs.length > 0) {
      setSelectedFiles(validPdfs);
      onFilesSelected?.(validPdfs);
    }
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    handleIncomingFiles(event.dataTransfer.files);
  };

  const removeFile = (name) => {
    setSelectedFiles((prev) => prev.filter((item) => item.name !== name));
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
        isDragging
          ? "ring-2 ring-[#164E3D]"
          : "hover:border-[#164E3D]/35"
      } ${compact ? "p-5" : "p-6"}`}
    >
      <BotanicalLeaves className="pointer-events-none absolute -right-3 -bottom-3 h-28 w-36 text-[#164E3D] dark:text-[#DCE9D9]" />

      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        className="sr-only"
        onChange={(e) => handleIncomingFiles(e.target.files)}
        aria-label="Select PDF documents to upload"
      />

      <div className="relative z-10 flex flex-col justify-between gap-5">
        <div>
          <h3 className="text-xl font-bold text-[var(--text-primary)]">{title}</h3>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">{subtitle}</p>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4">
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30]"
          >
            Upload PDF
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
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

        {error && (
          <div
            role="alert"
            className="flex w-full items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
          >
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{error}</span>
          </div>
        )}

        {selectedFiles.length > 0 && (
          <div className="w-full space-y-2 pt-1">
            {selectedFiles.map((file) => (
              <div
                key={file.name}
                className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]"
                    aria-hidden="true"
                  />
                  <span className="truncate font-semibold text-[var(--text-primary)]">
                    {file.name}
                  </span>
                  <span className="shrink-0 text-[var(--text-secondary)]">
                    ({(file.size / (1024 * 1024)).toFixed(2)} MB)
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => removeFile(file.name)}
                  className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-muted)]"
                  aria-label={`Remove ${file.name}`}
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
            <p className="text-[11px] font-medium text-[var(--text-secondary)]">
              Preview staged locally — live backend PDF extraction &amp; FAISS indexing connect in the next phase.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
