import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  Monitor,
  Moon,
  RefreshCw,
  SlidersHorizontal,
  Sun,
  User,
} from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import { useTheme } from "../context/ThemeContext";
import { healthApi } from "../api/endpoints";
import { DEMO_USER } from "../data/demoData";

const APPEARANCE_OPTIONS = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const [displayName, setDisplayName] = useState(DEMO_USER.name);
  const [workspaceName, setWorkspaceName] = useState(DEMO_USER.workspace);
  const [autoJumpCitations, setAutoJumpCitations] = useState(true);
  const [defaultZoom, setDefaultZoom] = useState("100");
  const [savedNotice, setSavedNotice] = useState(false);

  // Live backend health / Gemini integration status check
  const [backendStatus, setBackendStatus] = useState({
    loading: true,
    reachable: false,
    geminiConfigured: false,
    chatModel: "—",
    embeddingModel: "—",
    databaseStatus: "—",
  });

  const checkBackendHealth = async () => {
    setBackendStatus((prev) => ({ ...prev, loading: true }));
    try {
      const { data } = await healthApi.check(false);
      setBackendStatus({
        loading: false,
        reachable: true,
        geminiConfigured: Boolean(data?.gemini?.configured),
        chatModel: data?.gemini?.chat_model || "—",
        embeddingModel: data?.gemini?.embedding_model || "—",
        databaseStatus: data?.database_status || "unknown",
      });
    } catch {
      setBackendStatus({
        loading: false,
        reachable: false,
        geminiConfigured: false,
        chatModel: "Backend offline",
        embeddingModel: "Backend offline",
        databaseStatus: "unreachable",
      });
    }
  };

  useEffect(() => {
    checkBackendHealth();
  }, []);

  const handleSave = (event) => {
    event.preventDefault();
    setSavedNotice(true);
    setTimeout(() => setSavedNotice(false), 3000);
  };

  return (
    <DashboardLayout>
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">Settings</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Manage profile preferences, theme settings, workspace behavior, and live Gemini status.
        </p>
      </div>

      <form onSubmit={handleSave} className="mt-6 grid gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          {/* Profile Preferences */}
          <section className="surface-card rounded-2xl p-6">
            <div className="flex items-center gap-2">
              <User className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
              <h2 className="text-base font-bold">Profile Preferences</h2>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="settings-display-name"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Display Name
                </label>
                <input
                  id="settings-display-name"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="settings-workspace"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Workspace Title
                </label>
                <input
                  id="settings-workspace"
                  type="text"
                  value={workspaceName}
                  onChange={(e) => setWorkspaceName(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>
            </div>
          </section>

          {/* Theme Settings */}
          <section className="surface-card rounded-2xl p-6">
            <h2 className="text-base font-bold">Theme Settings</h2>
            <p className="mt-1 text-xs text-[var(--text-secondary)]">
              Applies immediately across the botanical ivory and forest-slate palettes.
            </p>

            <div className="mt-4 grid grid-cols-3 gap-3">
              {APPEARANCE_OPTIONS.map(({ id, label, icon: Icon }) => {
                const active = theme === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setTheme(id)}
                    className={`flex items-center justify-center gap-2 rounded-xl border py-3 text-sm font-semibold transition-all ${
                      active
                        ? "border-[#164E3D] bg-[#164E3D] text-white shadow-xs"
                        : "border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 text-[var(--text-primary)] hover:border-[#164E3D]/40"
                    }`}
                  >
                    <Icon className="h-4 w-4" aria-hidden="true" />
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Application Preferences */}
          <section className="surface-card rounded-2xl p-6">
            <div className="flex items-center gap-2">
              <SlidersHorizontal className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
              <h2 className="text-base font-bold">Application Preferences</h2>
            </div>

            <div className="mt-4 space-y-4">
              <div className="flex items-center justify-between gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/50 px-4 py-3">
                <div>
                  <p className="text-sm font-semibold">Auto-jump PDF on Citation Click</p>
                  <p className="text-xs text-[var(--text-secondary)]">
                    Automatically scroll the PDF viewer to the cited page when clicking source badges.
                  </p>
                </div>
                <input
                  type="checkbox"
                  checked={autoJumpCitations}
                  onChange={(e) => setAutoJumpCitations(e.target.checked)}
                  aria-label="Auto-jump PDF on citation click"
                  className="h-4 w-4 accent-[#164E3D]"
                />
              </div>

              <div>
                <label
                  htmlFor="settings-default-zoom"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Default PDF Viewer Zoom
                </label>
                <select
                  id="settings-default-zoom"
                  value={defaultZoom}
                  onChange={(e) => setDefaultZoom(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
                >
                  <option value="85">85% (Fit Compact)</option>
                  <option value="100">100% (Standard)</option>
                  <option value="115">115% (Comfortable Reading)</option>
                </select>
              </div>
            </div>
          </section>

          <div className="flex items-center gap-3">
            <button
              type="submit"
              className="rounded-full bg-[#164E3D] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
            >
              Save Changes
            </button>

            {savedNotice && (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                UI preferences saved locally.
              </span>
            )}
          </div>
        </div>

        {/* Live Gemini Integration Status (Real API /health check) */}
        <div className="lg:col-span-5">
          <section className="surface-card rounded-2xl p-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Cpu className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
                <h2 className="text-base font-bold">Gemini Integration Status</h2>
              </div>
              <button
                type="button"
                onClick={checkBackendHealth}
                className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-subtle)] px-2.5 py-1 text-xs font-semibold hover:bg-[var(--bg-surface-muted)]"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${backendStatus.loading ? "animate-spin" : ""}`}
                  aria-hidden="true"
                />
                Refresh
              </button>
            </div>

            <p className="mt-1.5 text-xs text-[var(--text-secondary)]">
              Live status fetched from backend <code className="font-semibold">/api/v1/health</code>. API keys remain server-side only.
            </p>

            <div className="mt-5 space-y-3 text-xs">
              <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3">
                <span className="font-semibold">FastAPI Backend</span>
                <span
                  className={`rounded-full px-2.5 py-0.5 font-semibold ${
                    backendStatus.reachable
                      ? "bg-[var(--bg-sage)] text-[#164E3D] dark:text-[#DCE9D9]"
                      : "bg-amber-500/15 text-amber-700 dark:text-amber-300"
                  }`}
                >
                  {backendStatus.loading
                    ? "Checking..."
                    : backendStatus.reachable
                    ? "Connected"
                    : "Not Running"}
                </span>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3">
                <span className="font-semibold">Gemini API Key</span>
                <span className="font-semibold text-[var(--text-primary)]">
                  {backendStatus.reachable
                    ? backendStatus.geminiConfigured
                      ? "Configured"
                      : "Not Configured"
                    : "Unavailable"}
                </span>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3">
                <span className="font-semibold">Chat Model</span>
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {backendStatus.chatModel}
                </span>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3">
                <span className="font-semibold">Embedding Model</span>
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {backendStatus.embeddingModel}
                </span>
              </div>

              <div className="flex items-center justify-between rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-4 py-3">
                <span className="font-semibold">Database Status</span>
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  {backendStatus.databaseStatus}
                </span>
              </div>
            </div>
          </section>
        </div>
      </form>
    </DashboardLayout>
  );
}
