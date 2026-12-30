import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("21. Phase 1 & 2 LoginPage keeps 55/45 layout, renders hero highlights & illustration, and preserves auth", () => {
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

  // Hero illustration mounted with overflow clipping and Framer Motion animations
  assert.match(loginSrc, /<LoginHeroIllustration\s*\/>/);
  assert.match(illusSrc, /export function LoginHeroIllustration/);
  assert.match(illusSrc, /overflow-hidden/);
  assert.match(illusSrc, /useReducedMotion/);
  assert.match(illusSrc, /Smart Summary/);
  assert.match(illusSrc, /Key Insight Ready/);
  assert.match(illusSrc, /AI Indexing/);

  // Preserved auth behavior and controls
  assert.match(loginSrc, /login\(\{ email: email\.trim\(\), password \}\)/);
  assert.match(loginSrc, /id="login-email"/);
  assert.match(loginSrc, /id="login-password"/);
  assert.match(loginSrc, /to="\/register"/);

  // No fake/non-functional buttons
  const buttons = [...loginSrc.matchAll(/<button\b([^>]*)>/g)];
  assert.equal(buttons.length, 1);
  assert.match(buttons[0][1], /type="submit"/);
});
