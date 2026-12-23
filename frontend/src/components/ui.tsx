"use client";

import { useState } from "react";
import { statusLabel } from "@/lib/format";

const BUTTON = {
  primary: "bg-accent text-on-accent hover:brightness-110",
  good: "bg-good text-panel hover:brightness-110",
  plain: "border border-line bg-panel text-ink hover:border-muted",
  danger: "border border-line bg-panel text-bad hover:border-bad",
};

export function Button({
  tone = "plain",
  className = "",
  ...props
}: React.ComponentProps<"button"> & { tone?: keyof typeof BUTTON }) {
  return (
    <button
      type="button"
      {...props}
      className={`min-h-10 rounded-md px-4 text-sm font-semibold transition disabled:opacity-50 ${BUTTON[tone]} ${className}`}
    />
  );
}

const TONE: Record<string, string> = {
  in_review: "bg-wait-soft text-wait",
  needs_attention: "bg-bad-soft text-bad",
  failed: "bg-bad-soft text-bad",
  approved: "bg-good-soft text-good",
  published: "bg-good-soft text-good",
  completed: "bg-good-soft text-good",
  scheduled: "bg-accent-soft text-accent",
  publishing: "bg-accent-soft text-accent",
};

export function Status({ value }: { value: string }) {
  return (
    <span
      className={`inline-block rounded px-2 py-0.5 text-xs font-semibold whitespace-nowrap ${TONE[value] ?? "bg-sunken text-muted ring-1 ring-line ring-inset"}`}
    >
      {statusLabel(value)}
    </span>
  );
}

export function Panel({
  title,
  action,
  children,
  className = "",
}: {
  title?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-line bg-panel p-5 ${className}`}>
      {title && (
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 className="font-semibold">{title}</h2>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function PageTitle({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <h1 className="max-w-3xl text-2xl font-semibold tracking-tight">{title}</h1>
      {children}
    </header>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-muted">{children}</p>;
}

export function Notice({ tone, children }: { tone: "wait" | "bad" | "info"; children: React.ReactNode }) {
  const style = {
    wait: "bg-wait-soft text-wait",
    bad: "bg-bad-soft text-bad",
    info: "bg-accent-soft text-accent",
  }[tone];
  return (
    <div role={tone === "bad" ? "alert" : undefined} className={`rounded-md px-4 py-3 text-sm ${style}`}>
      {children}
    </div>
  );
}

export const INPUT =
  "w-full rounded-md border border-line bg-panel px-3 py-2 text-ink placeholder:text-muted disabled:bg-sunken disabled:text-muted";

export function Labeled({
  label,
  help,
  children,
}: {
  label: string;
  help?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-semibold">{label}</span>
      {children}
      {help && <span className="mt-1 block text-sm text-muted">{help}</span>}
    </label>
  );
}

/** Runs one action at a time and keeps the error where the person can see it. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong. Try again.");
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}
