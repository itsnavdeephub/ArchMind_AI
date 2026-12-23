"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useStudio } from "../../components/StudioProvider";
import { StudioShell } from "../../components/StudioShell";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export default function LoginPage() {
  const router = useRouter();
  const { refreshSavedProjects } = useStudio();
  const [mode, setMode] = useState<"signup" | "login">("signup");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const endpoint = mode === "signup" ? "/api/auth/signup" : "/api/auth/login";
      const body =
        mode === "signup"
          ? { email, display_name: displayName || email.split("@")[0], password }
          : { email, password };
      const res = await fetch(`${API_BASE}${endpoint}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? `Request failed (${res.status})`);
      await refreshSavedProjects();
      router.push("/projects");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <StudioShell activeTab="account" stageMode="padded">
      <div style={{ maxWidth: 460, margin: "28px auto 0", width: "100%" }}>
        <span className="eyebrow">Account</span>
        <h1 className="serif-heading" style={{ marginTop: 4 }}>
          {mode === "signup" ? "Create account" : "Welcome back"}
        </h1>
        <p className="stage-lead" style={{ marginBottom: 22 }}>
          Save projects, track versions, manage privacy, and download architect review PDFs.
        </p>

        <section className="panel">
          <div className="panel-header">
            <div className="float-pills" style={{ boxShadow: "none" }}>
              <button
                type="button"
                className={mode === "signup" ? "active" : ""}
                onClick={() => setMode("signup")}
              >
                Sign up
              </button>
              <button
                type="button"
                className={mode === "login" ? "active" : ""}
                onClick={() => setMode("login")}
              >
                Log in
              </button>
            </div>
            <Link href="/" className="btn btn-sm btn-ghost">
              ← Brief
            </Link>
          </div>

          <form onSubmit={submit} style={{ padding: 20, display: "flex", flexDirection: "column", gap: 13 }}>
            {error && <div className="error-banner" role="alert">{error}</div>}
            <label className="field-label">
              Email
              <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
            </label>
            {mode === "signup" && (
              <label className="field-label">
                Name
                <input type="text" required value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Your name" />
              </label>
            )}
            <label className="field-label">
              Password {mode === "signup" && "(min 8 characters)"}
              <input type="password" required minLength={mode === "signup" ? 8 : 1} value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Please wait…" : mode === "signup" ? "Create account & go to Projects" : "Log in"}
            </button>
            <span className="helper">
              Sessions use HttpOnly cookies with salted scrypt password hashing. Location sharing defaults to blurred (~1 km).
            </span>
          </form>
        </section>
      </div>
    </StudioShell>
  );
}
