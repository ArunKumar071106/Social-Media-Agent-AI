"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Empty, INPUT, Labeled, Notice, PageTitle, Panel, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { can, usePlatforms, useSession } from "@/lib/session";
import type { Campaign } from "@/lib/types";

function NewCampaign() {
  const { brand, config } = useSession();
  const router = useRouter();
  const [goal, setGoal] = useState("");
  const [platforms, setPlatforms] = useState(config.platforms.map((p) => p.key));
  const [count, setCount] = useState(3);
  const [links, setLinks] = useState("");
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();
  return (
    <Panel title="New campaign">
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const body = { goal, platforms, post_count: count, links: links.split(/\s+/).filter(Boolean), notes };
            const c = await api<Campaign>("POST", `/brands/${brand.id}/campaigns`, body);
            router.push(`/campaigns/${c.id}`);
          });
        }}
      >
        <Labeled label="What should this campaign achieve?">
          <textarea
            className={INPUT}
            rows={3}
            required
            minLength={5}
            maxLength={2000}
            placeholder="Help startup founders understand when to build their own AI tool"
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
          />
        </Labeled>
        <Labeled
          label="Links to learn from"
          help="Articles, reports or pages the posts should be based on. One per line, up to 10. Pages that need a sign-in or payment, and YouTube videos, cannot be read."
        >
          <textarea
            className={INPUT}
            rows={3}
            placeholder="https://"
            value={links}
            onChange={(e) => setLinks(e.target.value)}
          />
        </Labeled>
        <Labeled
          label="Notes"
          help="Facts, numbers or customer questions. Leave out anything confidential; links and notes are sent to the AI."
        >
          <textarea
            className={INPUT}
            rows={4}
            maxLength={20000}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </Labeled>
        {!links.trim() && !notes.trim() && (
          <p className="text-sm text-muted">
            Without links or notes, posts are based only on the brand profile and cannot cite sources.
          </p>
        )}
        <fieldset>
          <legend className="mb-1 text-sm font-semibold">Platforms</legend>
          <div className="flex flex-wrap gap-2">
            {config.platforms.map((p) => (
              <label
                key={p.key}
                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-line px-3 text-sm has-checked:border-accent has-checked:bg-accent-soft"
              >
                <input
                  type="checkbox"
                  className="accent-(--accent)"
                  checked={platforms.includes(p.key)}
                  onChange={(e) =>
                    setPlatforms(e.target.checked ? [...platforms, p.key] : platforms.filter((k) => k !== p.key))
                  }
                />
                {p.label}
              </label>
            ))}
          </div>
        </fieldset>
        <Labeled label="Number of posts" help="Each post gets its own version for every platform you picked.">
          <input
            className={`${INPUT} max-w-24`}
            type="number"
            min={1}
            max={10}
            required
            value={count}
            onChange={(e) => setCount(Number(e.target.value))}
          />
        </Labeled>
        {error && <Notice tone="bad">{error}</Notice>}
        <Button tone="primary" type="submit" disabled={busy || !platforms.length}>
          Start campaign
        </Button>
      </form>
    </Panel>
  );
}

export default function Page() {
  const { brand } = useSession();
  const platform = usePlatforms();
  const { data } = useApi<Campaign[]>(`/brands/${brand.id}/campaigns`, { refreshInterval: 8000 });
  return (
    <>
      <PageTitle title="Campaigns" />
      <div className="grid items-start gap-5 lg:grid-cols-2">
        {can(brand, "editor") && <NewCampaign />}
        <Panel title="All campaigns">
          {!data ? (
            <Empty>Loading…</Empty>
          ) : !data.length ? (
            <Empty>No campaigns yet.</Empty>
          ) : (
            <ul className="divide-y divide-line">
              {data.map((c) => (
                <li key={c.id}>
                  <Link href={`/campaigns/${c.id}`} className="flex items-start justify-between gap-4 py-3 hover:text-accent">
                    <span>
                      <span className="line-clamp-2 font-medium">{c.goal}</span>
                      <span className="text-sm text-muted">
                        {c.post_count} {c.post_count === 1 ? "post" : "posts"} for{" "}
                        {c.platforms.map((p) => platform(p).label).join(", ")}
                      </span>
                    </span>
                    <Status value={c.status} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </>
  );
}
