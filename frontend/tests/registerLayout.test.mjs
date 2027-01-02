import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  evaluatePasswordStrength,
  submitRegisterFlow,
  validateRegistrationFields,
} from "../src/utils/registerFormState.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("24. Part 1 & 2 RegisterPage keeps split-screen layout, botanical branding, and enhanced form controls", () => {
  const regSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/RegisterPage.jsx"), "utf8");
  const illusSrc = fs.readFileSync(
    path.join(FRONTEND_ROOT, "src/components/BotanicalIllustration.jsx"),
    "utf8"
  );

  // Split-screen responsive grid + Navbar + footer
  assert.match(regSrc, /<Navbar\s*\/>/);
  assert.match(regSrc, /<BrandLogo\s*\/>/);
  assert.match(regSrc, /md:grid-cols-\[minmax\(0,1\.08fr\)_minmax\(0,1fr\)\]/);
  assert.match(regSrc, /lg:grid-cols-\[minmax\(0,1\.22fr\)_minmax\(0,1fr\)\]/);
  assert.match(regSrc, /order-2[\s\S]*md:order-1/);
  assert.match(regSrc, /order-1[\s\S]*md:order-2/);
  assert.match(regSrc, /<footer\b/);

  // Required left & right copy
  assert.match(regSrc, /Your Documents\./);
  assert.match(regSrc, /Understood by AI\./);
  assert.match(regSrc, /Create your account/);
  assert.match(regSrc, /Start exploring your documents with the power of AI\./);

  // RegisterHeroIllustration defined once & mounted cleanly
  const exportMatches = [...illusSrc.matchAll(/export function RegisterHeroIllustration/g)];
  assert.equal(exportMatches.length, 1);
  assert.match(regSrc, /<RegisterHeroIllustration\s*\/>/);

  // Part 2 fields, password toggles, strength meter, match status, terms modal, CTA
  assert.match(regSrc, /id="reg-name"/);
  assert.match(regSrc, /id="reg-email"/);
  assert.match(regSrc, /id="reg-password"/);
  assert.match(regSrc, /id="reg-confirm"/);
  assert.match(regSrc, /id="reg-terms"/);
  assert.match(regSrc, /aria-label=\{showPassword \? "Hide password" : "Show password"\}/);
  assert.match(
    regSrc,
    /aria-label=\{\s*showConfirmPassword\s*\?\s*"Hide confirm password"\s*:\s*"Show confirm password"/
  );
  assert.match(regSrc, /id="reg-password-strength"/);
  assert.match(regSrc, /id="reg-confirm-status"/);
  assert.match(regSrc, /Terms of Service/);
  assert.match(regSrc, /Privacy Policy/);
  assert.match(regSrc, /role="dialog"/);
  assert.match(regSrc, /Already have an account\?/);
  assert.match(regSrc, /to="\/login"/);
  assert.match(regSrc, /bg-\[#164E3D\]/);
  assert.match(regSrc, /Creating Account\.\.\./);
});

test("25. Part 2 password strength evaluator scores weak, fair, good, and strong passwords accurately", () => {
  assert.deepEqual(evaluatePasswordStrength(""), {
    score: 0,
    label: "Empty",
    checks: { minLength: false, hasLowerAndUpper: false, hasNumber: false, hasSymbol: false },
  });

  const short = evaluatePasswordStrength("Ab1!");
  assert.equal(short.score, 1);
  assert.equal(short.label, "Weak");
  assert.equal(short.checks.minLength, false);

  const fair = evaluatePasswordStrength("abcdefgh");
  assert.equal(fair.score, 2);
  assert.equal(fair.label, "Fair");
  assert.equal(fair.checks.minLength, true);

  const good = evaluatePasswordStrength("Abcdefg1");
  assert.equal(good.score, 3);
  assert.equal(good.label, "Good");

  const strong = evaluatePasswordStrength("Botanical#2027");
  assert.equal(strong.score, 4);
  assert.equal(strong.label, "Strong");
});

test("26. Part 2 registration validation & submit flow test all input interactions without breaking auth", async () => {
  // Empty form
  const empty = validateRegistrationFields({});
  assert.equal(empty.valid, false);
  assert.equal(empty.errorField, "all");

  // Short name
  const shortName = validateRegistrationFields({
    fullName: "A",
    email: "a@docusense.ai",
    password: "Password1!",
    confirmPassword: "Password1!",
    acceptedTerms: true,
  });
  assert.equal(shortName.valid, false);
  assert.equal(shortName.errorField, "fullName");

  // Invalid email
  const badEmail = validateRegistrationFields({
    fullName: "Alex Morgan",
    email: "invalid-email",
    password: "Password1!",
    confirmPassword: "Password1!",
    acceptedTerms: true,
  });
  assert.equal(badEmail.valid, false);
  assert.equal(badEmail.errorField, "email");

  // Short password
  const shortPass = validateRegistrationFields({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "short",
    confirmPassword: "short",
    acceptedTerms: true,
  });
  assert.equal(shortPass.valid, false);
  assert.equal(shortPass.errorField, "password");

  // Password confirmation mismatch
  const mismatch = validateRegistrationFields({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
    confirmPassword: "Password999!",
    acceptedTerms: true,
  });
  assert.equal(mismatch.valid, false);
  assert.equal(mismatch.errorField, "confirmPassword");
  assert.equal(mismatch.errorMessage, "Passwords do not match.");

  // Unchecked Terms of Service / Privacy Policy
  const noTerms = validateRegistrationFields({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: false,
  });
  assert.equal(noTerms.valid, false);
  assert.equal(noTerms.errorField, "terms");

  // API error preserves loading reset
  const loadingStates = [];
  let capturedError = "";
  const apiFail = await submitRegisterFlow({
    fullName: "  Alex   Morgan ",
    email: "  ALEX@DocuSense.ai ",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: true,
    registerFn: async () => {
      throw new Error("Email already registered.");
    },
    setSubmittingFn: (v) => loadingStates.push(v),
    setErrorFn: (msg) => {
      capturedError = msg;
    },
    navigateFn: () => {},
  });
  assert.equal(apiFail.ok, false);
  assert.equal(apiFail.reason, "api_error");
  assert.deepEqual(loadingStates, [true, false]);
  assert.equal(capturedError, "Email already registered.");

  // Successful registration normalizes fields and preserves AuthContext redirect contract
  loadingStates.length = 0;
  let registeredPayload = null;
  let navigated = null;
  const success = await submitRegisterFlow({
    fullName: "  Alex   Morgan ",
    email: "  ALEX@DocuSense.ai ",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: true,
    registerFn: async (payload) => {
      registeredPayload = payload;
    },
    setSubmittingFn: (v) => loadingStates.push(v),
    setErrorFn: (msg) => {
      capturedError = msg;
    },
    navigateFn: (to, opts) => {
      navigated = { to, opts };
    },
  });
  assert.equal(success.ok, true);
  assert.deepEqual(registeredPayload, {
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
  });
  assert.deepEqual(navigated, {
    to: "/login",
    opts: { replace: true, state: { registered: true, email: "alex@docusense.ai" } },
  });
  assert.deepEqual(loadingStates, [true, false]);
});

test("27. Part 3 registration prevents duplicate submissions, preserves redirects, and keeps theme/auth contracts", async () => {
  // Concurrent duplicate submission prevention via inFlightRef
  const inFlightRef = { current: false };
  let apiCalls = 0;
  let releaseApi;
  const pendingPromise = new Promise((resolve) => {
    releaseApi = resolve;
  });

  const loadingStates = [];
  let navigated = null;
  let capturedError = "";

  const firstAttempt = submitRegisterFlow({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: true,
    locationState: { from: { pathname: "/chat", search: "?tab=docs" } },
    inFlightRef,
    registerFn: async () => {
      apiCalls += 1;
      await pendingPromise;
    },
    setSubmittingFn: (v) => loadingStates.push(v),
    setErrorFn: (msg) => {
      capturedError = msg;
    },
    navigateFn: (to, opts) => {
      navigated = { to, opts };
    },
  });

  // Second rapid submit while first is in flight must be ignored
  const duplicateAttempt = await submitRegisterFlow({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: true,
    inFlightRef,
    registerFn: async () => {
      apiCalls += 1;
    },
    setSubmittingFn: (v) => loadingStates.push(v),
    setErrorFn: () => {},
    navigateFn: () => {},
  });

  assert.equal(duplicateAttempt.ok, false);
  assert.equal(duplicateAttempt.reason, "in_flight");
  assert.equal(apiCalls, 1);

  releaseApi();
  const finished = await firstAttempt;
  assert.equal(finished.ok, true);
  assert.equal(inFlightRef.current, false);
  assert.deepEqual(loadingStates, [true, false]);
  assert.deepEqual(navigated, {
    to: "/login",
    opts: {
      replace: true,
      state: {
        registered: true,
        email: "alex@docusense.ai",
        from: { pathname: "/chat", search: "?tab=docs" },
      },
    },
  });

  // Server validation detail extraction
  const detailErr = await submitRegisterFlow({
    fullName: "Alex Morgan",
    email: "alex@docusense.ai",
    password: "Password123!",
    confirmPassword: "Password123!",
    acceptedTerms: true,
    inFlightRef,
    registerFn: async () => {
      throw {
        message: "Request validation failed.",
        raw: { response: { data: { error: { details: [{ msg: "Email domain rejected." }] } } } },
      };
    },
    setSubmittingFn: () => {},
    setErrorFn: (msg) => {
      capturedError = msg;
    },
    navigateFn: () => {},
  });
  assert.equal(detailErr.ok, false);
  assert.equal(capturedError, "Email domain rejected.");

  // AuthContext / Axios cookie & CSRF / Theme integration checks
  const regSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/RegisterPage.jsx"), "utf8");
  const authCtxSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/context/AuthContext.jsx"), "utf8");
  const clientSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/api/client.js"), "utf8");

  assert.match(regSrc, /submitInFlightRef = useRef\(false\)/);
  assert.match(regSrc, /state=\{location\.state\?\.from \? \{ from: location\.state\.from \} : undefined\}/);
  assert.match(regSrc, /bg-\[var\(--bg-canvas\)\]/);
  assert.match(regSrc, /bg-\[var\(--bg-surface\)\]/);
  assert.match(regSrc, /dark:checked:bg-\[#2B8A6D\]/);
  assert.match(authCtxSrc, /full_name: fullName/);
  assert.match(clientSrc, /withCredentials:\s*true/);
  assert.match(clientSrc, /X-CSRF-Token/);

  // Part 4 polish: consistent typography, border radiuses, hover lift, reduced motion, and modal transition
  assert.match(regSrc, /font-editorial/);
  assert.match(regSrc, /rounded-\[1\.75rem\]/);
  assert.match(regSrc, /hover:shadow-md/);
  assert.match(regSrc, /useReducedMotion/);
});
