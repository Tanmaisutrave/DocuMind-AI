import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("24. Part 1 RegisterPage uses split-screen layout, botanical branding/illustration, and preserves auth logic", () => {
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
  assert.match(illusSrc, /Personal Research Workspace/);

  // Preserved auth registration behavior & fields
  assert.match(regSrc, /register\(\{/);
  assert.match(regSrc, /id="reg-name"/);
  assert.match(regSrc, /id="reg-email"/);
  assert.match(regSrc, /id="reg-password"/);
  assert.match(regSrc, /id="reg-confirm"/);
  assert.match(regSrc, /to="\/login"/);
  assert.match(regSrc, /navigate\("\/login"/);
});
