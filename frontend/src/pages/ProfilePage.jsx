import { useState } from "react";
import { CheckCircle2, Mail, ShieldCheck, UserCircle } from "lucide-react";
import DashboardLayout from "../components/DashboardLayout";
import { DEMO_USER } from "../data/demoData";

export default function ProfilePage() {
  const [name, setName] = useState(DEMO_USER.name);
  const [role, setRole] = useState(DEMO_USER.role);
  const [workspace, setWorkspace] = useState(DEMO_USER.workspace);
  const [saved, setSaved] = useState(false);

  const handleSubmit = (event) => {
    event.preventDefault();
    setSaved(true);
    setTimeout(() => setSaved(false), 3000);
  };

  return (
    <DashboardLayout>
      <div>
        <h1 className="font-editorial text-3xl sm:text-4xl">User Profile</h1>
        <p className="mt-1 text-sm text-[var(--text-secondary)]">
          Manage your identity, workspace details, and account security status.
        </p>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-12">
        {/* Profile Summary Card */}
        <section className="surface-card rounded-2xl p-6 lg:col-span-4">
          <div className="flex flex-col items-center text-center">
            <div className="flex h-20 w-20 items-center justify-center rounded-full bg-[#164E3D] text-2xl font-bold text-white shadow-sm">
              {DEMO_USER.initials}
            </div>
            <h2 className="mt-4 text-lg font-bold">{name}</h2>
            <p className="text-xs font-medium text-[#C99B62]">{role}</p>

            <div className="mt-5 w-full space-y-2.5 border-t border-[var(--border-subtle)] pt-4 text-left text-xs text-[var(--text-secondary)]">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="truncate">{DEMO_USER.email}</span>
              </div>
              <div className="flex items-center gap-2">
                <UserCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>Member since {DEMO_USER.joinedDate}</span>
              </div>
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 shrink-0 text-[#164E3D] dark:text-[#DCE9D9]" aria-hidden="true" />
                <span>Per-user document isolation enabled</span>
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
                value={name}
                onChange={(e) => setName(e.target.value)}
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
                value={DEMO_USER.email}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-muted)] px-3.5 py-2.5 text-sm text-[var(--text-secondary)]"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label
                  htmlFor="profile-role"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Role
                </label>
                <input
                  id="profile-role"
                  type="text"
                  value={role}
                  onChange={(e) => setRole(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="profile-workspace"
                  className="mb-1.5 block text-xs font-semibold"
                >
                  Workspace Name
                </label>
                <input
                  id="profile-workspace"
                  type="text"
                  value={workspace}
                  onChange={(e) => setWorkspace(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)]/55 px-3.5 py-2.5 text-sm focus:border-[#164E3D] focus:outline-none"
                />
              </div>
            </div>
          </div>

          <div className="mt-6 flex items-center gap-3">
            <button
              type="submit"
              className="rounded-full bg-[#164E3D] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#113D30]"
            >
              Update Profile
            </button>

            {saved && (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#164E3D] dark:text-[#DCE9D9]">
                <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                Profile preview updated.
              </span>
            )}
          </div>
        </form>
      </div>
    </DashboardLayout>
  );
}
