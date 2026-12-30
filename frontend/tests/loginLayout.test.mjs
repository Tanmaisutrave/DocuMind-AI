import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  resolveLoginRedirectTarget,
  submitLoginFlow,
  validateLoginCredentials,
} from "../src/utils/loginFormState.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("21. Phase 1 & 2 LoginPage keeps 55/45 layout, renders hero highlights & illustration", () => {
  const loginSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/LoginPage.jsx"), "utf8");
  const illusSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "src/components/BotanicalIllustration.jsx"),
    "utf8"
  );

  // Preserved Phase 1 55/45 two-column grid + Navbar
  assert.match(loginSrc, /<Navbar\s*\/>/);
  assert.match(loginSrc, /lg:grid-cols-\[minmax\(0,1\.22fr\)_minmax\(0,1fr\)\]/);

  // Phase 2 hero copy & four feature highlights
  assert.match(loginSrc, /DocuSense AI/);
  assert.match(loginSrc, /Your Documents\. Understood by AI\./);
  assert.match(loginSrc, /Your Documents,/);
  assert.match(loginSrc, /More Intelligent\./);
  assert.match(
    loginSrc,
    /Turn static documents into searchable, conversational and actionable\s+knowledge with AI\./
  );

  for (const featureTitle of [
    "Intelligent Document Search",
    "AI-Powered Conversations",
    "Smart Summaries & Insights",
    "Contextual Answers with Citations",
  ]) {
    assert.match(loginSrc, new RegExp(featureTitle));
  }

  // Hero illustration mounted cleanly
  assert.match(loginSrc, /<LoginHeroIllustration\s*\/>/);
  assert.match(illusSrc, /export function LoginHeroIllustration/);
  assert.match(illusSrc, /overflow-hidden/);
  assert.match(illusSrc, /useReducedMotion/);

  // Phase 4 responsive, contrast, and accessibility checks
  assert.match(loginSrc, /md:grid-cols-\[minmax\(0,1\.08fr\)_minmax\(0,1fr\)\]/);
  assert.match(loginSrc, /order-2[\s\S]*md:order-1/);
  assert.match(loginSrc, /order-1[\s\S]*md:order-2/);
  assert.match(loginSrc, /min-h-\[44px\]/);
  assert.match(loginSrc, /min-h-\[46px\]/);
  assert.match(loginSrc, /useReducedMotion/);
  assert.match(loginSrc, /<footer\b/);
  assert.match(illusSrc, /role="img"/);
  assert.match(illusSrc, /hidden[\s\S]*lg:block/);
});

test("22. Phase 3 Auth Card renders required copy, password visibility toggle, and registration link", () => {
  const loginSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/LoginPage.jsx"), "utf8");

  // Card copy
  assert.match(loginSrc, /WELCOME BACK/);
  assert.match(loginSrc, /Sign in to DocuSense AI/);
  assert.match(loginSrc, /Continue exploring your knowledge with DocuSense AI\./);

  // Fields, icons, visibility toggle, loading state & registration navigation
  assert.match(loginSrc, /id="login-email"/);
  assert.match(loginSrc, /placeholder="you@domain\.com"/);
  assert.match(loginSrc, /id="login-password"/);
  assert.match(loginSrc, /type=\{showPassword \? "text" : "password"\}/);
  assert.match(loginSrc, /aria-label=\{showPassword \? "Hide password" : "Show password"\}/);
  assert.match(loginSrc, /aria-pressed=\{showPassword\}/);
  assert.match(loginSrc, /<EyeOff/);
  assert.match(loginSrc, /<Eye\b/);
  assert.match(loginSrc, /Signing In\.\.\./);
  assert.match(loginSrc, /aria-busy=\{submitting\}/);
  assert.match(loginSrc, /Sign In/);
  assert.match(loginSrc, /Don&apos;t have an account\?/);
  assert.match(loginSrc, /to="\/register"/);
  assert.match(loginSrc, /Create one/);

  // Only real functional buttons exist: visibility toggle (type="button") + submit (type="submit")
  const buttons = [...loginSrc.matchAll(/<button\b([^>]*)>/g)];
  assert.equal(buttons.length, 2);
  assert.match(buttons[0][1], /type="button"/);
  assert.match(buttons[1][1], /type="submit"/);
});

test("23. Phase 3 login validation & flow handle empty input, invalid email, loading, errors, and redirects", async () => {
  // 1) Empty form submission
  const emptyCheck = validateLoginCredentials({ email: "", password: "" });
  assert.equal(emptyCheck.valid, false);
  assert.equal(emptyCheck.errorField, "both");
  assert.equal(emptyCheck.errorMessage, "Please enter both your email address and password.");

  let loginCalls = 0;
  const submittingHistory = [];
  let lastError = "";
  let lastErrorField = null;
  let clearedExpired = 0;
  let navigatedTo = null;

  const resEmpty = await submitLoginFlow({
    email: "   ",
    password: "",
    loginFn: async () => {
      loginCalls += 1;
    },
    clearSessionExpiredFn: () => {
      clearedExpired += 1;
    },
    setSubmittingFn: (val) => submittingHistory.push(val),
    setErrorFn: (msg) => {
      lastError = msg;
    },
    setErrorFieldFn: (field) => {
      lastErrorField = field;
    },
    navigateFn: (to, opts) => {
      navigatedTo = { to, opts };
    },
  });
  assert.equal(resEmpty.ok, false);
  assert.equal(loginCalls, 0);
  assert.equal(clearedExpired, 1);
  assert.equal(lastErrorField, "both");
  assert.equal(lastError, "Please enter both your email address and password.");
  assert.deepEqual(submittingHistory, []);

  // 2) Invalid email
  const resInvalidEmail = await submitLoginFlow({
    email: "not-an-email",
    password: "Password123!",
    loginFn: async () => {
      loginCalls += 1;
    },
    setSubmittingFn: (val) => submittingHistory.push(val),
    setErrorFn: (msg) => {
      lastError = msg;
    },
    setErrorFieldFn: (field) => {
      lastErrorField = field;
    },
    navigateFn: () => {},
  });
  assert.equal(resInvalidEmail.ok, false);
  assert.equal(loginCalls, 0);
  assert.equal(lastErrorField, "email");
  assert.equal(lastError, "Please enter a valid email address.");

  // 3) Authentication error surfaces cleanly and resets loading state
  submittingHistory.length = 0;
  const resAuthFail = await submitLoginFlow({
    email: "user@docusense.ai",
    password: "WrongPassword!",
    loginFn: async () => {
      loginCalls += 1;
      throw new Error("Invalid email address or password.");
    },
    setSubmittingFn: (val) => submittingHistory.push(val),
    setErrorFn: (msg) => {
      lastError = msg;
    },
    setErrorFieldFn: (field) => {
      lastErrorField = field;
    },
    navigateFn: () => {},
  });
  assert.equal(resAuthFail.ok, false);
  assert.equal(resAuthFail.reason, "auth_error");
  assert.equal(loginCalls, 1);
  assert.deepEqual(submittingHistory, [true, false]);
  assert.equal(lastError, "Invalid email address or password.");

  // 4) Valid login + redirect preservation
  submittingHistory.length = 0;
  const resSuccess = await submitLoginFlow({
    email: "  user@docusense.ai  ",
    password: "StrongPassword123!",
    locationState: { from: { pathname: "/chat", search: "?doc=123" } },
    loginFn: async (creds) => {
      assert.equal(creds.email, "user@docusense.ai");
      assert.equal(creds.password, "StrongPassword123!");
    },
    setSubmittingFn: (val) => submittingHistory.push(val),
    setErrorFn: (msg) => {
      lastError = msg;
    },
    setErrorFieldFn: (field) => {
      lastErrorField = field;
    },
    navigateFn: (to, opts) => {
      navigatedTo = { to, opts };
    },
  });
  assert.equal(resSuccess.ok, true);
  assert.deepEqual(submittingHistory, [true, false]);
  assert.equal(lastError, "");
  assert.deepEqual(navigatedTo, { to: "/chat?doc=123", opts: { replace: true } });
  assert.equal(resolveLoginRedirectTarget(null), "/dashboard");
});
