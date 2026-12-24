"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { Editor, MediaView } from "@/components/editor";
import { Research } from "@/components/research";
import { Resolve, Scheduler } from "@/components/scheduler";
import { Button, Empty, INPUT, Labeled, Notice, PageTitle, Panel, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { dateTime, statusLabel } from "@/lib/format";
import { can, usePlatforms, useSession } from "@/lib/session";
import type { Brand, Item, Variant } from "@/lib/types";

const WORKING = ["queued", "generating", "finalizing"];

function Part({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-1 text-sm font-semibold text-muted">{label}</h3>
      {children}
    </section>
  );
}

/** Caption and hashtags come from the server's preview, so together they are exactly what would be posted. */
function Post({ variant }: { variant: Variant }) {
  const spec = usePlatforms()(variant.platform);
  const field = (key: string) => spec.fields.find((f) => f.key === key);
  const caption = String(variant.content.text ?? "").trim();
  const separate = variant.platform === "youtube"; // its tags are not part of the text
  const tags = separate
    ? ((variant.content.hashtags as string[]) ?? []).join(", ")
    : variant.preview.slice(caption.length).trim();
  return (
    <div className="space-y-5">
      {variant.content.title && <Part label="Title"><p className="text-lg font-semibold">{variant.content.title}</p></Part>}
      <Part label={field("text")!.label}>
        <p className="max-w-prose wrap-anywhere whitespace-pre-wrap">{caption}</p>
      </Part>
      {tags && (
        <Part label={field("hashtags")!.label}>
          <p className="wrap-anywhere text-accent">{tags}</p>
        </Part>
      )}
      {variant.media.length > 0 && (
        <Part label="Images and video">
          <div className="space-y-4">
            {variant.media.map((m) => (
              <figure key={m.id}>
                <MediaView media={m} />
                <figcaption className="mt-2 max-w-prose text-sm wrap-anywhere text-muted">
                  {m.ai && <span className="block font-semibold">Made with AI</span>}
                  {m.content_type.startsWith("image/") && (m.alt ? `Alt text: ${m.alt}` : "No alt text yet")}
                </figcaption>
              </figure>
            ))}
          </div>
        </Part>
      )}
      {spec.fields
        .filter((f) => !["title", "text", "hashtags"].includes(f.key) && variant.content[f.key])
        .map((f) => (
          <details key={f.key} className="rounded-md bg-sunken px-4 py-3 text-sm">
            <summary className="cursor-pointer font-semibold">
              {f.label} {f.help && <span className="font-normal text-muted">({f.help.toLowerCase()})</span>}
            </summary>
            <p className="mt-2 whitespace-pre-wrap">{variant.content[f.key]}</p>
          </details>
        ))}
    </div>
  );
}

function Quality({ variant }: { variant: Variant }) {
  const issues = variant.qa.issues ?? [];
  const edited = variant.qa.edited && (
    <p className="text-sm text-wait">Edited by hand. Length and wording were checked again; facts were not.</p>
  );
  if (!issues.length)
    return edited || <p className="text-sm text-good">The quality check found no problems.</p>;
  return (
    <div className="space-y-2">
      {edited}
      <h3 className="mb-2 text-sm font-semibold">Quality check</h3>
      <ul className="space-y-1 text-sm">
        {issues.map((i, n) => (
          <li key={n} className={i.severity === "error" ? "text-bad" : "text-wait"}>
            <strong>{i.severity === "error" ? "Problem" : "Note"}:</strong> {i.message}
          </li>
        ))}
      </ul>
    </div>
  );
}

const SKILLS = [
  ["seo", "Search engines"],
  ["aeo", "Direct answers"],
  ["geo", "AI assistants"],
] as const;

function Visibility({ item, variant, label }: { item: Item; variant: Variant; label: string }) {
  const { draft_scores: drafts, applied } = item.optimization;
  return (
    <div className="space-y-5">
      <p className="text-sm text-muted">
        Points out of 100 from fixed rules, for this {label} version. The same text always gets the same score. A high
        score does not promise a ranking, so keep a post you like even if it misses a point.
      </p>
      {SKILLS.map(([key, about]) => {
        const skill = variant.visibility?.[key];
        if (!skill) return null;
        return (
          <section key={key}>
            <h3 className="flex flex-wrap items-baseline gap-x-3">
              <span className="font-semibold">{skill.label}</span>
              <span className="text-2xl font-semibold">{skill.score ?? "–"}</span>
              <span className="text-sm text-muted">{about}</span>
            </h3>
            <ul className="mt-1 space-y-1 text-sm">
              {skill.checks.map((c) => (
                <li key={c.label} className="flex justify-between gap-4">
                  <span className="wrap-anywhere">
                    <strong className={c.passed ? "text-good" : "text-wait"}>{c.passed ? "Met:" : "Missed:"}</strong>{" "}
                    {c.label}
                  </span>
                  <span className="whitespace-nowrap text-muted">
                    {c.passed ? c.points : 0} of {c.points}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {!!applied?.length && (
        <section>
          <h3 className="mb-1 text-sm font-semibold">What the agent changed in the main draft</h3>
          {drafts && (
            <p className="mb-2 text-sm text-muted">
              Score before and after:{" "}
              {SKILLS.map(([key]) => `${key.toUpperCase()} ${drafts[key]?.map((n) => n ?? "–").join(" to ")}`).join(", ")}.
              Every platform version is written from this draft.
            </p>
          )}
          <ul className="space-y-1 text-sm">
            {applied.map((a, n) => (
              <li key={n}>
                <strong>{a.skill.toUpperCase()}:</strong> {a.change}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Decision({ variant, brand, reload }: { variant: Variant; brand: Brand; reload: () => Promise<unknown> }) {
  const { busy, error, run } = useAction();
  const label = usePlatforms()(variant.platform).label;
  const approver = can(brand, "approver");
  const send = (path: string, body?: object) =>
    run(async () => {
      await api("POST", `/variants/${variant.id}/${path}`, body);
      await reload();
    });
  const p = variant.publication;
  return (
    <Panel title={`${label} decision`} action={<Status value={variant.status} />}>
      <div className="space-y-4">
        {variant.approval && (
          <div className="border-l-4 border-good pl-3 text-sm">
            <p className="font-semibold text-good">Approved by {variant.approval.by}</p>
            <p className="text-muted">
              {dateTime(variant.approval.at, brand.timezone)}, for exactly this version. Any edit withdraws it.
            </p>
          </div>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {variant.status === "in_review" &&
          (approver ? (
            <>
              {variant.blocking.length > 0 && <Notice tone="bad">Fix first: {variant.blocking.join("; ")}</Notice>}
              <div className="flex flex-wrap gap-2">
                <Button
                  tone="good"
                  disabled={busy || variant.blocking.length > 0}
                  onClick={() => send("approve", { content_hash: variant.content_hash })}
                >
                  Approve {label}
                </Button>
                <Button tone="danger" disabled={busy} onClick={() => send("reject")}>
                  Reject
                </Button>
              </div>
              <p className="text-sm text-muted">{variant.real_account
                  ? `You are approving this for ${variant.real_account} on ${label}, a real account. `
                  : ""}
                Approving does not publish. You choose the time next.</p>
            </>
          ) : (
            <p className="text-muted">An approver needs to review this.</p>
          ))}
        {["approved", "scheduled", "failed"].includes(variant.status) && (
          <>
            {variant.status === "failed" && <Notice tone="bad">Not published: {p?.error}</Notice>}
            {approver ? (
              <Scheduler key={variant.publish_at} variant={variant} label={label} timezone={brand.timezone} onChange={reload} />
            ) : (
              variant.publish_at && <p>Scheduled for {dateTime(variant.publish_at, brand.timezone)}</p>
            )}
          </>
        )}
        {variant.status === "publishing" && <p>Publishing now…</p>}
        {variant.status === "needs_attention" && approver && <Resolve variant={variant} onChange={reload} />}
        {variant.status === "rejected" && <p className="text-muted">Rejected. Edit it to bring it back for review.</p>}
        {variant.status === "published" && p?.published_at && (
          <div>
            <p>Published {dateTime(p.published_at, brand.timezone)}</p>
            {p.simulated && <p className="text-sm text-wait">Simulated. Nothing was posted to {label}.</p>}
            {p.url && (
              <a href={p.url} target="_blank" rel="noreferrer" className="text-accent underline">
                View post
              </a>
            )}
          </div>
        )}
      </div>
    </Panel>
  );
}

function RequestChanges({ item, reload }: { item: Item; reload: () => Promise<unknown> }) {
  const [notes, setNotes] = useState("");
  const { busy, error, run } = useAction();
  return (
    <Panel title="Ask the agents to rewrite">
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await api("POST", `/content/${item.id}/request-changes`, { notes });
            setNotes("");
            await reload();
          });
        }}
      >
        <Labeled label="What should change?" help="Rewrites every platform version and withdraws their approvals.">
          <textarea
            className={INPUT}
            rows={3}
            required
            minLength={3}
            maxLength={3000}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </Labeled>
        {error && <Notice tone="bad">{error}</Notice>}
        <Button type="submit" disabled={busy}>
          Request changes
        </Button>
      </form>
    </Panel>
  );
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const chosen = useSearchParams().get("platform");
  const { brands } = useSession();
  const platform = usePlatforms();
  const [editing, setEditing] = useState(false);
  const { mutate: refreshAll } = useSWRConfig();
  const { data: item, error, mutate } = useApi<Item>(`/content/${id}`, {
    refreshInterval: (d) =>
      d && (WORKING.includes(d.status) || d.variants.some((v) => v.status === "publishing" || v.status === "scheduled"))
        ? 3000
        : 0,
  });
  if (error) return <Notice tone="bad">{error.status === 404 ? "This post does not exist." : error.message}</Notice>;
  if (!item) return <Empty>Loading…</Empty>;
  const brand = brands.find((b) => b.id === item.brand_id)!;
  const variant = item.variants.find((v) => v.platform === chosen) ?? item.variants[0];
  const writing = item.status === "queued" || item.status === "generating";
  const reload = async () => {
    await mutate();
    await refreshAll((key) => typeof key === "string" && key.startsWith("/brands/"));
  };
  const editable =
    can(brand, "editor") && ["in_review", "approved", "scheduled", "rejected", "failed"].includes(variant?.status);
  const rewritable =
    can(brand, "approver") &&
    ["in_review", "completed", "rejected"].includes(item.status) &&
    !item.variants.some((v) => ["publishing", "published", "needs_attention"].includes(v.status));
  return (
    <>
      <Link href={`/campaigns/${item.campaign_id}`} className="text-sm text-muted hover:text-ink">
        ← {item.campaign_goal}
      </Link>
      <PageTitle title={item.title} />
      {item.status === "failed" && <Notice tone="bad">Writing stopped: {item.error} Try again from the campaign.</Notice>}
      {writing || !variant ? (
        <Panel>
          <p>The agents are working on this post. This page updates by itself.</p>
          {item.review_notes && <p className="mt-2 text-sm text-muted">Your notes: {item.review_notes}</p>}
        </Panel>
      ) : (
        <>
          <div role="tablist" aria-label="Platform versions" className="mb-5 flex gap-1 overflow-x-auto border-b border-line">
            {item.variants.map((v) => (
              <button
                key={v.id}
                role="tab"
                type="button"
                aria-selected={v.id === variant.id}
                onClick={() => {
                  setEditing(false);
                  router.replace(`/review/${id}?platform=${v.platform}`, { scroll: false });
                }}
                className="-mb-px flex min-h-11 items-center gap-2 border-b-2 border-transparent px-3 text-sm font-semibold whitespace-nowrap text-muted aria-selected:border-accent aria-selected:text-ink"
              >
                {platform(v.platform).label} <Status value={v.status} />
              </button>
            ))}
          </div>
          <div className="grid items-start gap-5 lg:grid-cols-[3fr_2fr]">
            <div className="space-y-5">
              <Panel title="Post idea">
                <p>{item.angle}</p>
                <p className="mt-1 text-sm text-muted">Topic: {item.pillar}</p>
              </Panel>
              <Panel
                title={editing ? "Edit" : "Post"}
                action={editable && !editing && <Button onClick={() => setEditing(true)}>Edit</Button>}
              >
                {editing ? (
                  <Editor
                    key={variant.id}
                    variant={variant}
                    spec={platform(variant.platform)}
                    brandId={brand.id}
                    onClose={() => setEditing(false)}
                    onSaved={reload}
                  />
                ) : (
                  <div className="space-y-5">
                    <Post variant={variant} />
                    <Quality variant={variant} />
                    {variant.teaches_style && (
                      <p className="mt-2 text-sm text-muted">
                        The agents can learn from your edit. See{" "}
                        <Link href="/brand" className="text-accent underline">
                          Style rules on the Brand page
                        </Link>
                        .
                      </p>
                    )}
                  </div>
                )}
              </Panel>
              <Panel title="Search and AI visibility">
                <Visibility item={item} variant={variant} label={platform(variant.platform).label} />
              </Panel>
              <Panel title="Research behind this post">
                <Research findings={item.research} />
              </Panel>
            </div>
            <div className="space-y-5">
              {!editing && <Decision key={variant.id} variant={variant} brand={brand} reload={reload} />}
              {rewritable && <RequestChanges item={item} reload={reload} />}
              {item.history.length > 0 && (
                <Panel title="History">
                  <ol className="space-y-2 text-sm">
                    {item.history.map((h, n) => (
                      <li key={n}>
                        <span className="font-medium">
                          {platform(h.platform).label}: {statusLabel(h.action).toLowerCase()}
                        </span>
                        <span className="block text-muted">
                          {h.by}, {dateTime(h.at, brand.timezone)}
                        </span>
                      </li>
                    ))}
                  </ol>
                </Panel>
              )}
            </div>
          </div>
        </>
      )}
    </>
  );
}
