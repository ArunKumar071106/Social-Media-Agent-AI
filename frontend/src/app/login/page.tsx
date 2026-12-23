"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Button, INPUT, Labeled, Notice, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import type { Config } from "@/lib/types";

const ERRORS: Record<string, string> = {
  google: "Google sign-in did not finish. Try again.",
  unverified: "Your Google email address is not verified, so we cannot sign you in with it.",
};

function Login() {
  const reason = useSearchParams().get("error");
  const { data: config } = useApi<Config>("/config");
  const [email, setEmail] = useState("");
  const { busy, error, run } = useAction();
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-5 p-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Social Media Manager</h1>
        <p className="mt-1 text-muted">The agents prepare your posts. Nothing goes out until you approve it.</p>
      </div>
      {(error || reason) && <Notice tone="bad">{error || ERRORS[reason!] || ERRORS.google}</Notice>}
      {config?.google_login && (
        <a
          href="/api/auth/google/login"
          className="flex min-h-11 items-center justify-center rounded-md bg-accent font-semibold text-on-accent"
        >
          Continue with Google
        </a>
      )}
      {config?.dev_login && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api("POST", "/auth/dev-login", { email });
              // A full page load, so nothing from a previous account stays in memory.
              // eslint-disable-next-line @next/next/no-location-assign-relative-destination
              window.location.href = "/";
            });
          }}
        >
          <Labeled label="Email" help="Development sign-in, no password. It is switched off in production.">
            <input className={INPUT} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Labeled>
          <Button tone={config.google_login ? "plain" : "primary"} type="submit" disabled={busy} className="w-full">
            Sign in
          </Button>
        </form>
      )}
      {config && !config.google_login && !config.dev_login && (
        <Notice tone="bad">Sign-in is not set up. Add the Google client ID and secret to the server.</Notice>
      )}
    </main>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Login />
    </Suspense>
  );
}
