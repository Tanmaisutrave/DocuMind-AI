import { useEffect, useState } from "react";
import {
  AlertCircle,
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
import { useAuth } from "../context/AuthContext";
import { healthApi } from "../api/endpoints";

const APPEARANCE_OPTIONS = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

const PREFS_STORAGE_KEY = "documind_ui_prefs";

function loadUiPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_STORAGE_KEY);
    if (!raw) return { autoJumpCitations: true, defaultZoom: "100" };
    const parsed = JSON.parse(raw);
    return {
      autoJumpCitations: parsed.autoJumpCitations !== false,
      defaultZoom: ["85", "100", "115"].includes(String(parsed.defaultZoom))
        ? String(parsed.defaultZoom)
        : "100",
    };
  } catch {
    return { autoJumpCitations: true, defaultZoom: "100" };
  }
}

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const { user, updateProfile } = useAuth();

  const initialPrefs = loadUiPrefs();
  const [displayName, setDisplayName] = useState(user?.full_name || "");
  const [autoJumpCitations, setAutoJumpCitations] = useState(
    initialPrefs.autoJumpCitations
  );
  const [defaultZoom, setDefaultZoom] = useState(initialPrefs.defaultZoom);
  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  const [backendStatus, setBackendStatus] = useState({
    loading: true,
    reachable: false,
    geminiConfigured: false,
    chatModel: "—",
    embeddingModel: "—",
    databaseStatus: "—",
  });

  useEffect(() => {
    if (user?.full_name) {
      setDisplayName(user.full_name);
    }
  }, [user]);

  const checkBackendHealth = async () => {
    setBackendStatus((prev) => ({ ...prev, loading: true }));
    try {
      const { data } = await healthApi.check(true);
      setBackendStatus({
        loading: false,
        reachable: true,
        geminiConfigured: Boolean(data?.gemini?.configured),
        chatModel: data?.gemini?.chat_model || "—",
        embeddingModel: data?.gemini?.embedding_model || "—",
        databaseStatus:
          data?.mongodb?.connection_status || data?.database_status || "unknown",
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

  const handleSave = async (event) => {
    event.preventDefault();
    setErrorMsg("");
    setSavedNotice(false);
    setSaving(true);

    try {
      const trimmedName = displayName.trim();
      if (trimmedName.length >= 2 && trimmedName !== user?.full_name) {
        await updateProfile({ fullName: trimmedName });
      }
      localStorage.setItem(
        PREFS_STORAGE_KEY,
        JSON.stringify({ autoJumpCitations, defaultZoom })
      );
      setSavedNotice(true);
      setTimeout(() => setSavedNotice(false), 3000);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to save profile preferences.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <DashboardLayout>
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">Settings</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Manage profile preferences, theme settings, workspace behavior, and live system status.
        </p>
      </div>

      <form onSubmit={handleSave} className="mt-6 grid gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          {/* Profile Preferences */}
          <section className="surface-card rounded-2xl p-6">
            <div className="flex items-center gap-2">
              <User className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
              <h2 className="text-base font-bold">Account Preferences</h2>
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
                  htmlFor="settings-email"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Account Email
                </label>
                <input
                  id="settings-email"
                  type="email"
                  readOnly
                  value={user?.email || ""}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-muted)] px-3.5 py-2 text-sm text-[var(--text-secondary)]"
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

          {errorMsg && (
            <div
              role="alert"
              className="flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/35 dark:text-red-300"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={saving}
              className="rounded-full bg-[#164E3D] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:opacity-55"
            >
              {saving ? "Saving..." : "Save Changes"}
            </button>

            {savedNotice && (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Settings saved.
              </span>
            )}
          </div>
        </div>

        {/* Live Gemini & MongoDB Atlas Integration Status */}
        <div className="lg:col-span-5">
          <section className="surface-card rounded-2xl p-6">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Cpu className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
                <h2 className="text-base font-bold">System &amp; Gemini Status</h2>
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
              Live probe from backend <code className="font-semibold">/api/v1/health?probe_db=true</code>. API keys remain server-side only.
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
                <span className="font-semibold">MongoDB Atlas</span>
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
