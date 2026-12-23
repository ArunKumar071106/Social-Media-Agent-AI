"use client";

import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { dateTime, localInput } from "@/lib/format";
import type { Suggestion, Variant } from "@/lib/types";
import { Button, INPUT, Labeled, Notice, useAction } from "./ui";

/** The agent suggests times; the person picks one, or types their own. */
export function Scheduler({
  variant,
  timezone,
  label,
  onChange,
}: {
  variant: Variant;
  label: string;
  timezone: string;
  onChange: () => Promise<unknown>;
}) {
  const { data: suggestions } = useApi<Suggestion[]>(`/variants/${variant.id}/suggestions`, {
    revalidateOnFocus: false,
  });
  const [time, setTime] = useState(variant.publish_at ? localInput(variant.publish_at, timezone) : "");
  const [confirming, setConfirming] = useState(false);
  const { busy, error, run } = useAction();
  const save = (body: object) =>
    run(async () => {
      await api("PUT", `/variants/${variant.id}/schedule`, body);
      setConfirming(false);
      await onChange();
    });
  return (
    <div className="space-y-4">
      {variant.publish_at && (
        <p className="font-semibold text-accent">Scheduled for {dateTime(variant.publish_at, timezone)}</p>
      )}
      {!!suggestions?.length && (
        <fieldset>
          <legend className="mb-2 text-sm font-semibold">Suggested times</legend>
          <ul className="space-y-2">
            {suggestions.map((s) => {
              const value = localInput(s.publish_at, timezone);
              return (
                <li key={s.publish_at}>
                  <button
                    type="button"
                    aria-pressed={time === value}
                    onClick={() => setTime(value)}
                    className="w-full rounded-md border border-line px-3 py-2 text-left hover:border-muted aria-pressed:border-accent aria-pressed:bg-accent-soft"
                  >
                    <span className="block text-sm font-semibold">{dateTime(s.publish_at, timezone)}</span>
                    <span className="block text-sm text-muted">{s.reason}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </fieldset>
      )}
      {variant.real_account && (
        <Notice tone="wait">
          This is a real post. It will be public on {variant.real_account} on {label}.
        </Notice>
      )}
      <Labeled label="Publish at" help={`Time in ${timezone.replaceAll("_", " ")}`}>
        <input className={INPUT} type="datetime-local" value={time} onChange={(e) => setTime(e.target.value)} />
      </Labeled>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button tone="primary" disabled={busy || !time} onClick={() => save({ local_time: time })}>
          {variant.publish_at ? "Change time" : "Schedule"}
        </Button>
        {confirming ? (
          <Button tone="good" disabled={busy} onClick={() => save({ publish_now: true })}>
            {variant.real_account ? `Yes, publish to ${variant.real_account}` : "Yes, publish now"}
          </Button>
        ) : (
          <Button disabled={busy} onClick={() => setConfirming(true)}>
            Publish now
          </Button>
        )}
        {variant.status === "scheduled" && (
          <Button
            tone="danger"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await api("DELETE", `/variants/${variant.id}/schedule`);
                setTime("");
                await onChange();
              })
            }
          >
            Cancel schedule
          </Button>
        )}
      </div>
    </div>
  );
}

export function Resolve({ variant, onChange }: { variant: Variant; onChange: () => Promise<unknown> }) {
  const [url, setUrl] = useState("");
  const { busy, error, run } = useAction();
  const send = (outcome: string) =>
    run(async () => {
      await api("POST", `/variants/${variant.id}/resolve`, { outcome, url });
      await onChange();
    });
  return (
    <div className="space-y-3">
      <Notice tone="bad">{variant.publication?.error}</Notice>
      <p>Look at the account itself. Is the post there?</p>
      <Labeled label="Link to the post (optional)">
        <input className={INPUT} type="url" value={url} onChange={(e) => setUrl(e.target.value)} />
      </Labeled>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => send("published")}>
          Yes, it was posted
        </Button>
        <Button disabled={busy} onClick={() => send("not_published")}>
          No, it was not
        </Button>
      </div>
    </div>
  );
}
