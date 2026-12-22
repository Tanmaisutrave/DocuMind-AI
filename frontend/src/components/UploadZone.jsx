import { useRef, useState } from "react";
import { AlertCircle, CheckCircle2, FileUp, UploadCloud, X } from "lucide-react";

export default function UploadZone({
  onFilesSelected,
  compact = false,
  title = "Upload Your PDF",
  subtitle = "Drag & drop a PDF file here, or browse from your device.",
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
      if (onFilesSelected) {
        onFilesSelected(validPdfs);
      }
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
      className={`rounded-2xl border-2 border-dashed transition-all ${
        isDragging
          ? "border-[#164E3D] bg-[var(--bg-sage)]/70"
          : "border-[#164E3D]/25 bg-[var(--bg-sage)]/45 hover:border-[#164E3D]/50"
      } ${compact ? "p-5" : "p-7"}`}
    >
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        className="sr-only"
        onChange={(e) => handleIncomingFiles(e.target.files)}
        aria-label="Select PDF documents to upload"
      />

      <div className="flex flex-col items-start gap-4">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#164E3D] text-white shadow-sm">
          <UploadCloud className="h-6 w-6" aria-hidden="true" />
        </div>

        <div>
          <h3 className="text-lg font-bold text-[var(--text-primary)]">{title}</h3>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">{subtitle}</p>
        </div>

        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          className="inline-flex items-center gap-2 rounded-full bg-[#164E3D] px-5 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-[#113D30]"
        >
          <FileUp className="h-4 w-4" aria-hidden="true" />
          Upload PDF
        </button>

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
            <p className="text-[11px] text-[var(--text-secondary)]">
              UI preview staged locally. Server-side PDF extraction & FAISS indexing connect in the next phase.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
