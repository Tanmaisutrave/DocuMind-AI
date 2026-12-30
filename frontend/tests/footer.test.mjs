import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_ROOT = path.resolve(__dirname, "..");

test("20. Landing page Footer defines valid routes, sections, CTA copy, and no placeholder links", () => {
  const footerSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/components/Footer.jsx"), "utf8");
  const landingSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/pages/LandingPage.jsx"), "utf8");
  const appSrc = fs.readFileSync(path.join(FRONTEND_ROOT, "src/App.jsx"), "utf8");

  // LandingPage uses Footer component
  assert.match(landingSrc, /import Footer from "\.\.\/components\/Footer"/);
  assert.match(landingSrc, /<Footer\s*\/>/);

  // Required brand & CTA copy
  assert.match(footerSrc, /DocuSense AI/);
  assert.match(footerSrc, /Your Documents\. Understood by AI\./);
  assert.match(footerSrc, /Make every document easier to understand\./);
  assert.match(
    footerSrc,
    /Upload your PDFs, uncover important insights, and explore your documents[\s\S]*with AI-powered intelligence\./
  );
  assert.match(footerSrc, /Explore Workspace/);
  assert.match(footerSrc, /new Date\(\)\.getFullYear\(\)/);

  // Required four column titles
  for (const title of ["Product", "Explore", "Resources", "Account"]) {
    assert.match(footerSrc, new RegExp(`title:\\s*"${title}"`));
  }

  // Responsive 1 -> 2 -> 4 grid classes
  assert.match(footerSrc, /grid-cols-1[\s\S]*sm:grid-cols-2[\s\S]*lg:grid-cols-4/);

  // Extract all footer link targets (to: "...")
  const targets = [...footerSrc.matchAll(/to:\s*"([^"]+)"/g)].map((m) => m[1]);
  assert.ok(targets.length >= 14);

  // Collect valid App routes and LandingPage section IDs
  const appRoutes = new Set([...appSrc.matchAll(/path="([^"]+)"/g)].map((m) => m[1]));
  const landingIds = new Set([...landingSrc.matchAll(/id="([^"]+)"/g)].map((m) => `#${m[1]}`));

  for (const target of targets) {
    if (target.startsWith("#")) {
      assert.ok(landingIds.has(target), `Anchor target ${target} must exist on LandingPage`);
    } else {
      assert.ok(appRoutes.has(target), `Route ${target} must exist in App.jsx`);
    }
  }

  // Ensure nonexistent/placeholder targets are absent
  for (const forbidden of ["/privacy", "/terms", "/docs", "/documentation", 'href="#"', 'to="#"']) {
    assert.equal(footerSrc.includes(forbidden), false, `Forbidden placeholder link found: ${forbidden}`);
  }
});
