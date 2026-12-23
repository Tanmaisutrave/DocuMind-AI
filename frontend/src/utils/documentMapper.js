/** Utilities for formatting backend document records for UI display. */

export function formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatUploadDate(isoString) {
  if (!isoString) return "Just now";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "Just now";
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function mapApiDocumentToUi(doc, pages = null) {
  const statusLabel =
    doc.processing_status === "processed"
      ? "Processed"
      : doc.processing_status === "failed"
      ? "Failed"
      : "Processing";

  return {
    id: doc.id,
    title: doc.original_filename,
    pages: doc.page_count ?? 0,
    size: formatFileSize(doc.file_size),
    fileSizeBytes: doc.file_size,
    uploadedAt: formatUploadDate(doc.created_at),
    collectionId: "uploaded",
    collectionName: "Uploaded PDFs",
    status: statusLabel,
    rawStatus: doc.processing_status,
    embeddingStatus: doc.embedding_status ?? "pending",
    embeddingModel: doc.embedding_model ?? null,
    chunkCount: doc.chunk_count ?? 0,
    isIndexed:
      doc.embedding_status === "indexed" && (doc.chunk_count ?? 0) > 0,
    extractedCharCount: doc.extracted_char_count ?? 0,
    description: doc.pdf_title
      ? `${doc.pdf_title}${doc.pdf_author ? ` — ${doc.pdf_author}` : ""}`
      : `${doc.page_count} pages extracted (${(doc.extracted_char_count ?? 0).toLocaleString()} characters).`,
    samplePages: Array.isArray(pages)
      ? pages.map((p) => ({
          page: p.page_number,
          heading: `Page ${p.page_number}`,
          body: p.content || "(No text extracted on this page.)",
        }))
      : [],
    isLive: true,
  };
}
