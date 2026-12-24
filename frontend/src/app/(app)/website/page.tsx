"use client";

import { useState } from "react";
import { Button, Empty, INPUT, Labeled, Notice, PageTitle, Panel, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import type { Brand, WebsiteAudit, WebsiteCheck } from "@/lib/types";

const SKILLS = [
  ["seo", "Search engines"],
  ["aeo", "Direct answers"],
  ["geo", "AI assistants"],
] as const;

const lost = (c: WebsiteCheck) => c.points * (1 - c.passed / c.of);

function ToFix({ check }: { check: WebsiteCheck }) {
  return (
    <li className="py-3">
      <p className="flex justify-between gap-4">
        <span className="font-semibold">{check.label}</span>
        <span className="text-sm whitespace-nowrap text-muted">{check.of > 1 && `${check.passed} of ${check.of}`}</span>
      </p>
      <p className="text-sm">{check.fix}</p>
      {(check.of > 1 || check.missed[0].startsWith("http")) && (
        <details className="mt-1 text-sm text-muted">
          <summary className="cursor-pointer">Show what is missing ({check.missed.length})</summary>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {check.missed.map((m) => (
              <li key={m} className="wrap-anywhere">
                {m}
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}

function Results({ audit, before, timezone }: { audit: WebsiteAudit; before: Saved["before"]; timezone: string }) {
  return (
    <>
      <Panel>
        <p className="wrap-anywhere">
          <strong>{audit.url}</strong>
        </p>
        <p className="text-sm text-muted">
          {audit.pages.length} {audit.pages.length === 1 ? "page" : "pages"} checked on{" "}
          {dateTime(audit.created_at, timezone)}.
          {audit.skipped > 0 && ` ${audit.skipped} left out because robots.txt asks for it.`}
        </p>
        <details className="mt-2 text-sm">
          <summary className="cursor-pointer text-muted">Show the pages</summary>
          <ul className="mt-2 space-y-1">
            {audit.pages.map((p) => (
              <li key={p.url} className="wrap-anywhere">
                {p.title || "No title"} <span className="text-muted">{p.url}</span>
              </li>
            ))}
          </ul>
        </details>
      </Panel>
      {SKILLS.map(([key, about]) => {
        const checks = audit.checks.filter((c) => c.skill === key);
        const missing = checks.filter((c) => c.missed.length).sort((a, b) => lost(b) - lost(a));
        const passed = checks.filter((c) => !c.missed.length);
        return (
          <Panel key={key}>
            <h2 className="flex flex-wrap items-baseline gap-x-3">
              <span className="font-semibold">{audit.scores[key].label}</span>
              <span className="text-3xl font-semibold tracking-tight">{audit.scores[key].score}</span>
              <span className="text-sm text-muted">
                {about}
                {before && `. Audit before this one: ${before.scores[key]}`}
              </span>
            </h2>
            {missing.length ? (
              <>
                <h3 className="mt-4 text-sm font-semibold text-wait">To improve, most important first</h3>
                <ul className="divide-y divide-line">
                  {missing.map((c) => (
                    <ToFix key={c.label} check={c} />
                  ))}
                </ul>
              </>
            ) : (
              <p className="mt-3 text-good">Every check passed.</p>
            )}
            {!!passed.length && !!missing.length && (
              <details className="mt-3 text-sm">
                <summary className="cursor-pointer font-semibold text-good">Passed ({passed.length})</summary>
                <ul className="mt-2 list-disc space-y-1 pl-5">
                  {passed.map((c) => (
                    <li key={c.label}>{c.label}</li>
                  ))}
                </ul>
              </details>
            )}
          </Panel>
        );
      })}
    </>
  );
}

interface Saved {
  running: boolean;
  error: string;
  audit: WebsiteAudit | null;
  before: { created_at: string; scores: Record<string, number> } | null;
}

function Website({ brand }: { brand: Brand }) {
  const path = `/brands/${brand.id}/website`;
  const { data, mutate } = useApi<Saved>(path, { refreshInterval: (d) => (d?.running ? 2000 : 0) });
  const [typed, setTyped] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  if (!data) return <Empty>Loading…</Empty>;
  const url = typed ?? (data.audit?.url || brand.website);
  return (
    <div className="space-y-5">
      <Panel>
        <p className="mb-4 text-sm text-muted">
          Opens up to 10 public pages and checks them against fixed rules. It uses no Gemini requests. The scores show
          what to improve. They do not predict rankings.
        </p>
        {can(brand, "editor") && (
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await mutate(await api<Saved>("POST", path, { url }), { revalidate: false });
              });
            }}
          >
            <div className="min-w-0 flex-1 basis-60">
              <Labeled label="Website address">
                <input
                  className={INPUT}
                  required
                  maxLength={2000}
                  placeholder="www.example.com"
                  value={url}
                  onChange={(e) => setTyped(e.target.value)}
                />
              </Labeled>
            </div>
            <Button tone="primary" type="submit" disabled={busy || data.running}>
              {data.running ? "Checking…" : "Audit website"}
            </Button>
          </form>
        )}
        <div role="status" className="mt-3 empty:hidden">
          {data.running && <p className="text-sm">Reading the website. This takes up to two minutes.</p>}
        </div>
        {(error || data.error) && (
          <div className="mt-3">
            <Notice tone="bad">{error || data.error}</Notice>
          </div>
        )}
      </Panel>
      {data.audit && <Results audit={data.audit} before={data.before} timezone={brand.timezone} />}
    </div>
  );
}

export default function Page() {
  const { brand } = useSession();
  return (
    <>
      <PageTitle title="Website audit" />
      <Website key={brand.id} brand={brand} />
    </>
  );
}
