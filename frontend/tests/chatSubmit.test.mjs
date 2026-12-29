import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  applyFailedChatTurn,
  applySuccessfulChatTurn,
  buildOptimisticUserMessage,
  createSubmissionLock,
  formatChatErrorMessage,
  isDailyQuotaError,
  prepareMessagesForRetry,
  revertCanceledChatTurn,
} from "../src/utils/chatSubmitState.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("13. Frontend chat error handling preserves user message and never shows fake success", () => {
  const optimistic = buildOptimisticUserMessage("What is the revenue growth?", "10:00 AM", 101);
  const initialMessages = [optimistic];

  const timeoutMsg = formatChatErrorMessage({
    isTimeout: true,
    code: "request_timeout",
    status: 504,
    message: "The request timed out while waiting for a response. Please try again.",
  });
  assert.match(timeoutMsg, /timed out/i);

  const afterFailure = applyFailedChatTurn(initialMessages, optimistic.id, timeoutMsg, "10:01 AM", 202);
  assert.equal(afterFailure.length, 2);
  // User question is NOT discarded silently
  assert.equal(afterFailure[0].role, "user");
  assert.equal(afterFailure[0].content, "What is the revenue growth?");
  assert.equal(afterFailure[0].isFailed, true);
  // Assistant bubble is marked as error, not a successful AI answer
  assert.equal(afterFailure[1].role, "assistant");
  assert.equal(afterFailure[1].isError, true);
  assert.equal(afterFailure[1].content, timeoutMsg);

  // Verify specific status formatting
  assert.match(
    formatChatErrorMessage({ code: "embedding_rate_limited", status: 429 }),
    /rate limit/i
  );
  assert.match(
    formatChatErrorMessage({ code: "embedding_model_mismatch", status: 409 }),
    /does not match|mismatch/i
  );
  assert.match(
    formatChatErrorMessage({
      code: "chat_upstream_unavailable",
      status: 503,
      message: "Gemini AI is temporarily unavailable due to high upstream demand.",
    }),
    /temporarily unavailable/i
  );
  assert.match(
    formatChatErrorMessage({ code: "chat_upstream_bad_gateway", status: 502 }),
    /unavailable|demand|gateway/i
  );
  assert.equal(
    formatChatErrorMessage({
      code: "chat_timeout",
      status: 504,
      message: "The Gemini AI request timed out while waiting for a response. Please try again.",
    }),
    "The Gemini AI request timed out while waiting for a response. Please try again."
  );

  // Daily quota (RPD) displays clear message + optional accurate reset time without inventing one
  const rpdWithReset = formatChatErrorMessage({
    code: "chat_daily_quota_exceeded",
    status: 429,
    details: {
      quota_scope: "RPD",
      retry_after_seconds: 60482,
      reset_at: "2026-12-28T08:00:00+00:00",
    },
  });
  assert.match(
    rpdWithReset,
    /^Gemini's daily request quota has been reached\. Please try again after the quota resets\./
  );
  assert.match(rpdWithReset, /2026-12-28 08:00 UTC/);
  assert.match(rpdWithReset, /16h 49m|16h 48m/);

  const rpdNoTimestamp = formatChatErrorMessage({
    code: "chat_daily_quota_exceeded",
    status: 429,
    details: { quota_scope: "RPD", retry_after_seconds: null, reset_at: null },
  });
  assert.equal(
    rpdNoTimestamp,
    "Gemini's daily request quota has been reached. Please try again after the quota resets."
  );

  assert.equal(isDailyQuotaError({ code: "chat_daily_quota_exceeded" }), true);
  assert.equal(isDailyQuotaError({ code: "chat_rate_limited" }), false);
});

test("14. Loading state, abort revert, and successful turn replacement work cleanly", () => {
  const optimistic = buildOptimisticUserMessage("Explain vector search.", "10:05 AM", 303);
  const aborted = revertCanceledChatTurn([optimistic], optimistic.id);
  assert.deepEqual(aborted, []);

  const savedUser = { id: "msg-1", role: "user", content: "Explain vector search.", timestamp: "10:05 AM" };
  const savedAssistant = { id: "msg-2", role: "assistant", content: "FAISS searches vectors.", timestamp: "10:05 AM", citations: [] };
  const succeeded = applySuccessfulChatTurn([optimistic], optimistic.id, savedUser, savedAssistant);
  assert.equal(succeeded.length, 2);
  assert.equal(succeeded[0].id, "msg-1");
  assert.equal(succeeded[1].id, "msg-2");

  // Manual retry replaces prior failed user turn + error bubble without duplicating user question
  const failedRetryTurn = buildOptimisticUserMessage("Retry question?", "10:06 AM", 404);
  const withFailure = applyFailedChatTurn(
    [savedUser, savedAssistant, failedRetryTurn],
    failedRetryTurn.id,
    "The Gemini AI request timed out while waiting for a response. Please try again.",
    "10:07 AM",
    505
  );
  assert.equal(withFailure.length, 4);
  const retryOptimistic = buildOptimisticUserMessage("Retry question?", "10:08 AM", 606);
  const retriedMessages = [...prepareMessagesForRetry(withFailure, failedRetryTurn.id), retryOptimistic];
  assert.equal(retriedMessages.length, 3);
  assert.equal(retriedMessages.filter((m) => m.content === "Retry question?").length, 1);
});

test("15. Duplicate submission prevention blocks concurrent double-submit before releasing", () => {
  const lock = createSubmissionLock();
  assert.equal(lock.isLocked(), false);
  assert.equal(lock.tryAcquire(), true);
  assert.equal(lock.isLocked(), true);
  // Second submit in same render tick must be rejected
  assert.equal(lock.tryAcquire(), false);
  lock.release();
  assert.equal(lock.isLocked(), false);
  assert.equal(lock.tryAcquire(), true);
});

test("Coordinated timeout configuration and cancellation handling exist in API client & endpoints", () => {
  const clientSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/api/client.js"), "utf8");
  const endpointsSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/api/endpoints.js"), "utf8");
  const workspaceSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "src/pages/AIChatWorkspacePage.jsx"),
    "utf8"
  );

  assert.match(clientSrc, /timeout:\s*45000/);
  assert.match(clientSrc, /request_canceled/);
  assert.match(clientSrc, /request_timeout/);
  assert.match(endpointsSrc, /CHAT_REQUEST_TIMEOUT_MS\s*=\s*85000/);
  assert.match(workspaceSrc, /submissionLockRef/);
  assert.match(workspaceSrc, /lastFailedQuestion/);
  assert.match(workspaceSrc, /finally\s*\{[\s\S]*submissionLockRef\.current\.release\(\)[\s\S]*setAsking\(false\)/);
});

test("16. Failover success displays normal answer and multi-provider failure avoids timeout mislabeling", () => {
  // Primary failed -> backend transparent failover succeeded: single clean user+assistant pair
  const optimistic = buildOptimisticUserMessage("What is the cash runway?", "11:00 AM", 701);
  const savedUser = { id: "u-1", role: "user", content: "What is the cash runway?", timestamp: "11:00 AM" };
  const savedAssistant = {
    id: "a-1",
    role: "assistant",
    content: "Cash runway is 18 months.",
    model: "gemini-3.5-flash-lite",
    timestamp: "11:00 AM",
    citations: [],
  };
  const turned = applySuccessfulChatTurn([optimistic], optimistic.id, savedUser, savedAssistant);
  assert.equal(turned.length, 2);
  assert.equal(turned.some((m) => m.isError || m.isFailed), false);
  assert.equal(turned[1].model, "gemini-3.5-flash-lite");

  // Both models unavailable -> shows temporary unavailability message, NOT a timeout
  const bothUnavailableMsg = formatChatErrorMessage({
    code: "chat_upstream_unavailable",
    status: 503,
    message: "Gemini AI providers are temporarily unavailable due to high upstream demand. Please retry in a moment.",
  });
  assert.match(bothUnavailableMsg, /temporarily unavailable/i);
  assert.doesNotMatch(bothUnavailableMsg, /timed out/i);

  const serviceErrMsg = formatChatErrorMessage({
    code: "chat_service_error",
    status: 503,
  });
  assert.match(serviceErrMsg, /temporarily unavailable/i);
  assert.doesNotMatch(serviceErrMsg, /verify your backend and gemini api key/i);
});
