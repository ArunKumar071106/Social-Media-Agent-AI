"use client";

import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { can } from "@/lib/session";
import type { Brand } from "@/lib/types";
import { Button, INPUT, Labeled, Notice, Panel, useAction } from "./ui";

interface Rule {
  id: string;
  text: string;
  reason: string;
  seen_in: number;
  of: number;
  status: "suggested" | "active";
}
interface Style {
  rules: Rule[];
  new_edits: number;
}

function Suggested({
  rule,
  busy,
  decide,
}: {
  rule: Rule;
  busy: boolean;
  decide: (rule: Rule, status: string, text?: string) => void;
}) {
  const [text, setText] = useState(rule.text);
  return (
    <li className="rounded-md bg-sunken p-4">
      <Labeled label="Suggested rule" help="You can change the words before you use it.">
        <input className={INPUT} maxLength={200} value={text} onChange={(e) => setText(e.target.value)} />
      </Labeled>
      <p className="mt-2 text-sm text-muted">
        {rule.reason} Seen in {rule.seen_in} of {rule.of} edited {rule.of === 1 ? "post" : "posts"}.
        {rule.seen_in === 1 && " One edit is weak evidence, so check it carefully."}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button tone="primary" disabled={busy || !text.trim()} onClick={() => decide(rule, "active", text)}>
          Use this rule
        </Button>
        <Button disabled={busy} onClick={() => decide(rule, "dismissed")}>
          Dismiss
        </Button>
      </div>
    </li>
  );
}

export function StylePanel({ brand }: { brand: Brand }) {
  const { data, mutate } = useApi<Style>(`/brands/${brand.id}/style`);
  const { busy, error, run } = useAction();
  const [own, setOwn] = useState("");
  const [message, setMessage] = useState("");
  const editor = can(brand, "editor");
  if (!data) return null;
  const active = data.rules.filter((r) => r.status === "active");
  const suggested = data.rules.filter((r) => r.status === "suggested");
  const send = (method: string, path: string, body?: unknown, done?: (result: Style & { found?: number }) => void) =>
    run(async () => {
      setMessage("");
      const result = await api<Style & { found?: number }>(method, path, body);
      await mutate(result, { revalidate: false });
      done?.(result);
    });
  const decide = (rule: Rule, status: string, text = rule.text) => {
    send("PUT", `/style-rules/${rule.id}`, { text, status });
  };
  return (
    <Panel title="Style rules">
      <p className="mb-4 text-sm text-muted">
        The agents follow these in new posts and rewrites. They can suggest rules from the edits you approve, but a rule
        only counts after you accept it.
      </p>
      {active.length ? (
        <ul className="mb-4 divide-y divide-line">
          {active.map((r) => (
            <li key={r.id} className="flex items-start justify-between gap-4 py-2">
              <span className="min-w-0 wrap-anywhere">{r.text}</span>
              {editor && (
                <button
                  type="button"
                  disabled={busy}
                  className="text-sm font-semibold text-bad"
                  aria-label={`Remove rule: ${r.text}`}
                  onClick={() => decide(r, "dismissed")}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mb-4">No rules yet.</p>
      )}
      {editor && (
        <div className="space-y-5">
          {!!suggested.length && (
            <ul className="space-y-3">
              {suggested.map((r) => (
                <Suggested key={r.id} rule={r} busy={busy} decide={decide} />
              ))}
            </ul>
          )}
          <div>
            <Button
              disabled={busy || !data.new_edits}
              onClick={() =>
                send("POST", `/brands/${brand.id}/style/suggest`, undefined, (r) =>
                  setMessage(r.found ? "" : "No clear pattern in these edits yet."),
                )
              }
            >
              Suggest rules from my edits
            </Button>
            <p className="mt-2 text-sm text-muted">
              {data.new_edits
                ? `${data.new_edits} edited ${data.new_edits === 1 ? "post" : "posts"} to learn from. Uses 1 Gemini request for up to 10 posts.`
                : "Nothing new to learn from. Edit a post in Review and approve it first."}
            </p>
            <p role="status" className="text-sm">
              {message}
            </p>
          </div>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              send("POST", `/brands/${brand.id}/style`, { text: own }, () => setOwn(""));
            }}
          >
            <div className="min-w-0 flex-1 basis-60">
              <Labeled label="Add your own rule">
                <input
                  className={INPUT}
                  required
                  maxLength={200}
                  placeholder="Example: No more than one emoji per post."
                  value={own}
                  onChange={(e) => setOwn(e.target.value)}
                />
              </Labeled>
            </div>
            <Button type="submit" disabled={busy}>
              Add rule
            </Button>
          </form>
          {error && <Notice tone="bad">{error}</Notice>}
        </div>
      )}
    </Panel>
  );
}
