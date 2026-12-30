import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("21. Phase 1 LoginPage uses two-column 55/45 layout, required branding, and preserves auth form", () => {
  const src = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/LoginPage.jsx"), "utf8");

  // 55/45 responsive two-column grid + preserved Navbar
  assert.match(src, /<Navbar\s*\/>/);
  assert.match(src, /lg:grid-cols-\[minmax\(0,1\.22fr\)_minmax\(0,1fr\)\]/);

  // Required branding & copy
  assert.match(src, /DocuSense AI/);
  assert.match(src, /Your Documents\. Understood by AI\./);
  assert.match(src, /Your Documents,/);
  assert.match(src, /More Intelligent\./);
  assert.match(
    src,
    /Discover a smarter way to interact with your documents\. Search,\s+understand, summarize and explore your knowledge with the power of AI\./
  );

  // Preserved auth behavior and controls
  assert.match(src, /login\(\{ email: email\.trim\(\), password \}\)/);
  assert.match(src, /id="login-email"/);
  assert.match(src, /id="login-password"/);
  assert.match(src, /to="\/register"/);

  // No fake/non-functional buttons: only the submit button should exist inside LoginPage
  const buttons = [...src.matchAll(/<button\b([^>]*)>/g)];
  assert.equal(buttons.length, 1);
  assert.match(buttons[0][1], /type="submit"/);
});
