import { formatDailyQuotaMessage } from "./chatSubmitState.js";

/**
 * Pure request-tracking and error-formatting helpers for AI Document Summaries.
 * Shared between AISummariesPage.jsx and offline unit tests.
 */

export function createSummaryRequestTracker() {
  let epoch = 0;
  let inFlight = false;
  let activeKey = "";
  let activeController = null;

  return {
    begin(targetKey, createController = () => new AbortController()) {
      if (inFlight) {
        return { started: false, epoch, signal: null };
      }
      epoch += 1;
      inFlight = true;
      activeKey = targetKey;
      activeController = createController();
      return {
        started: true,
        epoch,
        targetKey,
        signal: activeController?.signal,
      };
    },
    isCurrent(reqEpoch, targetKey) {
      return reqEpoch === epoch && targetKey === activeKey;
    },
    isInFlight() {
      return inFlight;
    },
    cancelActive() {
      epoch += 1;
      inFlight = false;
      activeKey = "";
      if (activeController && typeof activeController.abort === "function") {
        activeController.abort();
      }
      activeController = null;
    },
    finish(reqEpoch) {
      if (reqEpoch === epoch) {
        inFlight = false;
        activeKey = "";
        activeController = null;
        return true;
      }
      return false;
    },
  };
}

export function mergeSummaryResult(summariesByKey, docId, summaryType, summaryData) {
  if (!docId || !summaryType || !summaryData) {
    return summariesByKey;
  }
  return {
    ...summariesByKey,
    [`${docId}:${summaryType}`]: summaryData,
  };
}

export function formatSummaryErrorMessage(err) {
  if (!err) {
    return "Failed to generate document summary. Please retry.";
  }
  if (
    err.isTimeout ||
    err.code === "request_timeout" ||
    err.code === "summary_timeout" ||
    err.code === "chat_timeout" ||
    err.status === 504
  ) {
    return (
      err.message ||
      "Document summary generation timed out before completion. Please retry or try a Brief summary."
    );
  }
  if (
    err.code === "chat_daily_quota_exceeded" ||
    err.code === "embedding_daily_quota_exceeded" ||
    err.details?.quota_scope === "RPD"
  ) {
    return formatDailyQuotaMessage(err);
  }
  if (err.code === "chat_rate_limited" || err.status === 429) {
    return (
      err.message ||
      "Gemini API rate limit exceeded. Wait a moment and retry summary generation."
    );
  }
  if (
    err.code === "chat_upstream_unavailable" ||
    err.code === "chat_upstream_bad_gateway" ||
    err.code === "chat_network_error"
  ) {
    return (
      err.message ||
      "Gemini AI is temporarily unavailable due to high upstream demand. Please retry shortly."
    );
  }
  if (
    err.code === "invalid_ai_response" ||
    err.code === "empty_ai_response" ||
    err.status === 502
  ) {
    return (
      err.message ||
      "Gemini returned an incomplete or invalid summary response. Please retry."
    );
  }
  if (err.code === "chat_auth_failed" || err.code === "database_unavailable") {
    return err.message;
  }
  return (
    err.message ||
    "Failed to generate document summary. Verify backend connectivity and try again."
  );
}
