/**
 * Pure state-transition and submission-guard helpers for AI chat turns.
 * Kept framework-agnostic so both AIChatWorkspacePage and unit tests share identical logic.
 */

export function createSubmissionLock() {
  let active = false;
  return {
    tryAcquire() {
      if (active) return false;
      active = true;
      return true;
    },
    release() {
      active = false;
    },
    isLocked() {
      return active;
    },
  };
}

export function buildOptimisticUserMessage(questionText, timestamp, nowMs = Date.now()) {
  return {
    id: `pending-user-${nowMs}`,
    role: "user",
    timestamp,
    content: questionText,
  };
}

export function applySuccessfulChatTurn(
  messages,
  optimisticUserId,
  savedUserUi,
  savedAssistantUi
) {
  return [
    ...messages.filter((m) => m.id !== optimisticUserId),
    savedUserUi,
    savedAssistantUi,
  ];
}

export function applyFailedChatTurn(
  messages,
  optimisticUserId,
  errorMessage,
  timestamp,
  nowMs = Date.now()
) {
  // Preserve the user's submitted question visibly instead of discarding it on failure.
  const preserved = messages.map((m) =>
    m.id === optimisticUserId ? { ...m, isFailed: true } : m
  );
  return [
    ...preserved,
    {
      id: `err-${nowMs}`,
      role: "assistant",
      timestamp,
      content: errorMessage,
      isError: true,
      retryOfUserId: optimisticUserId,
    },
  ];
}

export function prepareMessagesForRetry(messages, failedUserId) {
  if (!failedUserId) {
    return messages;
  }
  return messages.filter(
    (m) => m.id !== failedUserId && m.retryOfUserId !== failedUserId
  );
}

export function revertCanceledChatTurn(messages, optimisticUserId) {
  return messages.filter((m) => m.id !== optimisticUserId);
}

function _formatResetDuration(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) {
    return "";
  }
  const rounded = Math.ceil(seconds);
  if (rounded < 60) {
    return `${rounded}s`;
  }
  const totalMinutes = Math.ceil(rounded / 60);
  if (totalMinutes < 60) {
    return `${totalMinutes}m`;
  }
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
}

export function isDailyQuotaError(err) {
  return Boolean(
    err &&
      (err.code === "chat_daily_quota_exceeded" ||
        err.code === "embedding_daily_quota_exceeded" ||
        err.details?.quota_scope === "RPD")
  );
}

export function formatDailyQuotaMessage(err) {
  const base =
    "Gemini's daily request quota has been reached. Please try again after the quota resets.";
  const details = err?.details;
  if (!details || typeof details !== "object") {
    return base;
  }

  const rawResetAt = details.reset_at;
  const parsedMs =
    typeof rawResetAt === "string" && rawResetAt.trim()
      ? Date.parse(rawResetAt)
      : Number.NaN;
  const hasValidResetAt = Number.isFinite(parsedMs);
  const waitLabel = _formatResetDuration(details.retry_after_seconds);

  if (hasValidResetAt) {
    const formattedUtc = new Date(parsedMs).toISOString().replace("T", " ").slice(0, 16) + " UTC";
    return waitLabel
      ? `${base} Estimated reset: ${formattedUtc} (in about ${waitLabel}).`
      : `${base} Estimated reset: ${formattedUtc}.`;
  }
  if (waitLabel) {
    return `${base} Retry window reported by provider: ~${waitLabel}.`;
  }
  return base;
}

export function formatChatErrorMessage(err) {
  if (!err) {
    return "Failed to generate an answer. Please try again.";
  }
  if (err.isTimeout || err.code === "request_timeout" || err.status === 504) {
    return (
      err.message ||
      "The AI request timed out while waiting for a response. Please try again."
    );
  }
  if (
    err.code === "chat_daily_quota_exceeded" ||
    err.code === "embedding_daily_quota_exceeded" ||
    err.details?.quota_scope === "RPD"
  ) {
    return formatDailyQuotaMessage(err);
  }
  if (err.code === "embedding_rate_limited" || err.code === "chat_rate_limited" || err.status === 429) {
    return (
      err.message ||
      "Gemini API rate limit reached. Wait a moment and retry your question."
    );
  }
  if (
    err.code === "chat_upstream_unavailable" ||
    err.code === "chat_upstream_bad_gateway" ||
    err.code === "chat_network_error" ||
    err.code === "chat_service_error"
  ) {
    return (
      err.message ||
      "Gemini AI providers are temporarily unavailable right now. Please retry in a moment."
    );
  }
  if (err.code === "embedding_auth_failed" || err.code === "chat_auth_failed") {
    return (
      err.message ||
      "Gemini API authentication failed. Verify GEMINI_API_KEY configuration."
    );
  }
  if (
    err.code === "embedding_model_mismatch" ||
    err.code === "embedding_dimension_mismatch" ||
    err.status === 409
  ) {
    return (
      err.message ||
      "Document vector index does not match the active embedding model. Re-index the document and retry."
    );
  }
  return (
    err.message ||
    "Failed to generate an answer. Verify your backend and Gemini API key."
  );
}
