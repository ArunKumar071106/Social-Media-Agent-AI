"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Empty, INPUT, Labeled, Notice, PageTitle, Panel, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { can, usePlatforms, useSession } from "@/lib/session";
import type { Campaign, FoundLinks } from "@/lib/types";

const split = (text: string) => text.split(/\s+/).filter(Boolean);

// Each link and the plan; findings if there is material; then for each post: draft, three reviews, edit, check, versions.
const requests = (links: number, notes: boolean, posts: number, platforms: number) =>
  links + 1 + (links || notes ? 1 : 0) + posts * (6 + platforms);

/** Suggests pages. Nothing is used until the person adds it to the campaign. */
function FindLinks({ goal, links, onAdd }: { goal: string; links: string[]; onAdd: (urls: string[]) => void }) {
  const { brand } = useSession();
  const [found, setFound] = useState<FoundLinks | null>(null);
  const [kept, setKept] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const room = 10 - links.length;
  const fresh = found?.links.filter((l) => !links.includes(l.url)) ?? [];
  const chosen = fresh.filter((l) => kept.includes(l.url));
  const find = () =>
    run(async () => {
      setFound(null);
      const result = await api<FoundLinks>("POST", `/brands/${brand.id}/find-links`, { goal });
      setKept(result.links.map((l) => l.url));
      setFound(result);
    });
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={busy || goal.trim().length < 5} onClick={find}>
          {busy ? "Searching…" : "Find links"}
        </Button>
        <p className="text-sm text-muted">
          {goal.trim().length < 5
            ? "Write the goal first."
            : "Searches the web for pages about your goal. You choose which to use."}
        </p>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {found && (
        <div role="status" className="text-sm text-muted">
          Searched for: {found.searches.join("; ")}.
          {!found.links.length && " No suitable pages found. Try a more specific goal."}
        </div>
      )}
      {fresh.length > 0 && (
        <fieldset className="space-y-3 rounded-md border border-line p-4">
          <legend className="px-1 text-sm font-semibold">Untick pages you do not trust</legend>
          {fresh.map((l) => (
            <div key={l.url} className="flex gap-3 text-sm">
              <input
                id={l.url}
                type="checkbox"
                className="mt-1 size-4 shrink-0 accent-(--accent)"
                checked={kept.includes(l.url)}
                onChange={(e) => setKept(e.target.checked ? [...kept, l.url] : kept.filter((u) => u !== l.url))}
              />
              <div className="min-w-0 wrap-anywhere">
                <label htmlFor={l.url} className="font-medium">
                  {l.title}
                </label>
                <p className="text-muted">{l.text}</p>
                <a href={l.url} target="_blank" rel="noreferrer" className="text-accent underline">
                  Open {l.site}
                </a>
              </div>
            </div>
          ))}
          {chosen.length > room && (
            <p className="text-sm text-wait">A campaign can have 10 links. Untick some first.</p>
          )}
          <Button disabled={!chosen.length || chosen.length > room} onClick={() => onAdd(chosen.map((l) => l.url))}>
            Add {chosen.length} {chosen.length === 1 ? "link" : "links"}
          </Button>
        </fieldset>
      )}
    </div>
  );
}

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
            const body = { goal, platforms, post_count: count, links: split(links), notes };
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
        {config.find_links && (
          <FindLinks
            goal={goal}
            links={split(links)}
            onAdd={(urls) => setLinks([...split(links), ...urls].join("\n"))}
          />
        )}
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
        {!config.demo_ai && count > 0 && platforms.length > 0 && (
          <p className="text-sm text-muted">
            Uses about {requests(split(links).length, !!notes.trim(), count, platforms.length)} AI requests, or more if
            posts need rewriting. Free AI plans have small daily limits.
          </p>
        )}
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
                  <Link
                    href={`/campaigns/${c.id}`}
                    className="flex items-start justify-between gap-4 py-3 hover:text-accent"
                  >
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
