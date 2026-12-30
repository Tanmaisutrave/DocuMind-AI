import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Mail, ShieldCheck, UserCircle } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import { useAuth } from "../context/AuthContext";

export default function ProfilePage() {
  const { user, updateProfile } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (user?.full_name) {
      setFullName(user.full_name);
    }
  }, [user]);

  const initials = (user?.full_name || "U")
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() || "")
    .join("");

  const joinedLabel = user?.created_at
    ? new Date(user.created_at).toLocaleDateString(undefined, {
        month: "long",
        year: "numeric",
      })
    : "Active account";

  const handleSubmit = async (event) => {
    event.preventDefault();
    setError("");
    setSaved(false);
    if (fullName.trim().length < 2) {
      setError("Full name must be at least 2 characters.");
      return;
    }

    setSaving(true);
    try {
      await updateProfile({ fullName: fullName.trim() });
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (err) {
      setError(err?.message || "Failed to update profile.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <DashboardLayout>
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">User Profile</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Manage your authenticated DocuSense AI account and security details.
        </p>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        {/* Profile Summary Card */}
        <section className="surface-card rounded-2xl p-6 lg:col-span-4">
          <div className="flex flex-col items-center text-center">
            <div className="flex h-20 w-20 items-center justify-center rounded-full bg-[#164E3D] text-2xl font-bold text-white shadow-sm">
              {initials || "U"}
            </div>
            <h2 className="mt-4 text-lg font-bold">{user?.full_name}</h2>
            <p className="text-xs font-medium text-[#C99B62]">
              {user?.is_active ? "Active Workspace Account" : "Inactive Account"}
            </p>

            <div className="mt-5 w-full space-y-2.5 border-t border-[var(--border-subtle)] pt-4 text-left text-xs text-[var(--text-secondary)]">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="truncate">{user?.email}</span>
              </div>
              <div className="flex items-center gap-2">
                <UserCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Joined {joinedLabel}</span>
              </div>
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]" aria-hidden="true" />
                <span>Per-user FAISS &amp; database isolation active</span>
              </div>
            </div>
          </div>
        </section>

        {/* Editable Details */}
        <form
          onSubmit={handleSubmit}
          className="surface-card rounded-2xl p-6 lg:col-span-8"
        >
          <h2 className="text-base font-bold">Profile Information</h2>
          <div className="mt-4 space-y-4">
            <div>
              <label
                htmlFor="profile-name"
                className="mb-1.5 block text-xs font-semibold"
              >
                Full Name
              </label>
              <input
                id="profile-name"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="profile-email"
                className="mb-1.5 block text-xs font-semibold"
              >
                Email Address
              </label>
              <input
                id="profile-email"
                type="email"
                readOnly
                value={user?.email || ""}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-muted)] px-3.5 py-2.5 text-sm text-[var(--text-secondary)]"
              />
            </div>

            <div>
              <label
                htmlFor="profile-id"
                className="mb-1.5 block text-xs font-semibold"
              >
                Authenticated User ID
              </label>
              <input
                id="profile-id"
                type="text"
                readOnly
                value={user?.id || ""}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-muted)] px-3.5 py-2.5 font-mono text-xs text-[var(--text-secondary)]"
              />
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="mt-4 flex items-center gap-2 rounded-xl border border-red-300 bg-red-50 px-3 py-2 text-xs font-medium text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300"
            >
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="mt-6 flex items-center gap-3">
            <button
              type="submit"
              disabled={saving}
              className="rounded-full bg-[#164E3D] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30] disabled:opacity-55"
            >
              {saving ? "Saving..." : "Update Profile"}
            </button>

            {saved && (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Profile updated.
              </span>
            )}
          </div>
        </form>
      </div>
    </DashboardLayout>
  );
}
