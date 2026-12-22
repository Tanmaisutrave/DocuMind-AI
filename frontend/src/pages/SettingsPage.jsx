import { useState } from "react";
import { CheckCircle2, Cpu, Monitor, Moon, Sun } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import { useTheme } from "../context/ThemeContext";

const APPEARANCE_OPTIONS = [
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
  { id: "system", label: "System", icon: Monitor },
];

export default function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const [chatModel, setChatModel] = useState("gemini-3.6-flash");
  const [embeddingModel, setEmbeddingModel] = useState("gemini-embedding-001");
  const [savedNotice, setSavedNotice] = useState(false);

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
          Customize your DocuMind AI appearance and workspace preferences.
        </p>
      </div>

      <form onSubmit={handleSave} className="mt-6 max-w-2xl space-y-6">
        {/* Appearance */}
        <section className="surface-card rounded-2xl p-6">
          <h2 className="text-base font-bold">Appearance</h2>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Switch between warm ivory light mode and forest-slate dark mode.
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

        {/* AI & Vector Preferences */}
        <section className="surface-card rounded-2xl p-6">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-[#C99B62]" aria-hidden="true" />
            <h2 className="text-base font-bold">AI &amp; Vector Preferences</h2>
          </div>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">
            Server-side API keys stay strictly on the backend. These options preview model selection preferences.
          </p>

          <div className="mt-4 space-y-4">
            <div>
              <label
                htmlFor="settings-chat-model"
                className="mb-1.5 block text-xs font-semibold"
              >
                Preferred Gemini Chat Model
              </label>
              <select
                id="settings-chat-model"
                value={chatModel}
                onChange={(e) => setChatModel(e.target.value)}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
              >
                <option value="gemini-3.6-flash">Gemini 3.6 Flash (Recommended)</option>
                <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash-Lite (Fastest)</option>
              </select>
            </div>

            <div>
              <label
                htmlFor="settings-embedding-model"
                className="mb-1.5 block text-xs font-semibold"
              >
                Embedding Model
              </label>
              <select
                id="settings-embedding-model"
                value={embeddingModel}
                onChange={(e) => setEmbeddingModel(e.target.value)}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/60 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
              >
                <option value="gemini-embedding-001">gemini-embedding-001 (Text RAG)</option>
                <option value="gemini-embedding-2">gemini-embedding-2 (Multimodal)</option>
              </select>
            </div>

            <div>
              <label className="mb-1.5 block text-xs font-semibold">
                Vector Database
              </label>
              <input
                type="text"
                readOnly
                value="FAISS (Local CPU Index)"
                aria-label="Vector Database"
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-muted)] px-3.5 py-2.5 text-sm text-[var(--text-secondary)]"
              />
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
              Preferences updated locally.
            </span>
          )}
        </div>
      </form>
    </DashboardLayout>
  );
}
