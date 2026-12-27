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
    },
  ];
}

export function revertCanceledChatTurn(messages, optimisticUserId) {
  return messages.filter((m) => m.id !== optimisticUserId);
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
  if (err.code === "embedding_rate_limited" || err.code === "chat_rate_limited" || err.status === 429) {
    return (
      err.message ||
      "Gemini API rate limit reached. Wait a moment and retry your question."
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
