import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  createSummaryRequestTracker,
  formatSummaryErrorMessage,
  mergeSummaryResult,
} from "../src/utils/summaryState.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("17. Summary tracker prevents duplicate submissions and verifies loading cleanup & timeout config", () => {
  const tracker = createSummaryRequestTracker();
  assert.equal(tracker.isInFlight(), false);

  const first = tracker.begin("doc-1:detailed");
  assert.equal(first.started, true);
  assert.equal(tracker.isInFlight(), true);

  // Duplicate click while first request is active must be rejected
  const duplicate = tracker.begin("doc-1:detailed");
  assert.equal(duplicate.started, false);
  assert.equal(tracker.isInFlight(), true);

  // Finishing with matching epoch clears loading state cleanly
  assert.equal(tracker.finish(first.epoch), true);
  assert.equal(tracker.isInFlight(), false);

  const endpointsSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/api/endpoints.js"), "utf8");
  const pageSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/AISummariesPage.jsx"), "utf8");
  assert.match(endpointsSrc, /SUMMARY_REQUEST_TIMEOUT_MS\s*=\s*165000/);
  assert.match(pageSrc, /Retry Summary/);
});

test("18. Frontend summary error formatting preserves prior summary and handles 502/503/504/429", () => {
  const priorState = mergeSummaryResult({}, "doc-1", "detailed", {
    summary: "Existing valid cached summary.",
    cached: true,
    model: "gemini-3.8-flash",
  });
  // Simulated regeneration failure does not clear or overwrite prior summary
  const afterFailure = mergeSummaryResult(priorState, "doc-1", "detailed", null);
  assert.equal(afterFailure["doc-1:detailed"].summary, "Existing valid cached summary.");

  assert.match(
    formatSummaryErrorMessage({ status: 504, code: "summary_timeout" }),
    /timed out/i
  );
  assert.match(
    formatSummaryErrorMessage({ status: 429, code: "chat_rate_limited" }),
    /rate limit/i
  );
  assert.match(
    formatSummaryErrorMessage({ status: 502, code: "invalid_ai_response" }),
    /invalid|incomplete/i
  );
  assert.match(
    formatSummaryErrorMessage({ status: 503, code: "chat_upstream_unavailable" }),
    /temporarily unavailable/i
  );
  assert.match(
    formatSummaryErrorMessage({ status: 502, code: "chat_upstream_bad_gateway" }),
    /temporarily unavailable/i
  );
  assert.match(
    formatSummaryErrorMessage({
      status: 429,
      code: "chat_daily_quota_exceeded",
      details: { quota_scope: "RPD", retry_after_seconds: null, reset_at: null },
    }),
    /^Gemini's daily request quota has been reached\. Please try again after the quota resets\.$/
  );
  assert.equal(
    formatSummaryErrorMessage({
      status: 503,
      code: "database_unavailable",
      message: "Database service is temporarily unavailable.",
    }),
    "Database service is temporarily unavailable."
  );
});

test("19. Switching documents aborts in-flight summary and prevents stale response or error pollution", () => {
  const tracker = createSummaryRequestTracker();

  const docAReq = tracker.begin("doc-A:detailed");
  assert.equal(docAReq.started, true);
  assert.equal(docAReq.signal.aborted, false);
  assert.equal(tracker.isCurrent(docAReq.epoch, "doc-A:detailed"), true);

  // User switches to Document B while Document A request is still running
  tracker.cancelActive();
  assert.equal(docAReq.signal.aborted, true);
  assert.equal(tracker.isInFlight(), false);
  assert.equal(tracker.isCurrent(docAReq.epoch, "doc-A:detailed"), false);

  // User starts generating summary for Document B
  const docBReq = tracker.begin("doc-B:detailed");
  assert.equal(docBReq.started, true);

  // Late completion / finally of stale Document A request must NOT overwrite Doc B or clear Doc B loading state
  assert.equal(tracker.isCurrent(docAReq.epoch, "doc-A:detailed"), false);
  assert.equal(tracker.finish(docAReq.epoch), false);
  assert.equal(tracker.isInFlight(), true);

  assert.equal(tracker.isCurrent(docBReq.epoch, "doc-B:detailed"), true);
  assert.equal(tracker.finish(docBReq.epoch), true);
  assert.equal(tracker.isInFlight(), false);
});
