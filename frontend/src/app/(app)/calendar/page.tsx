"use client";

import Link from "next/link";
import { Empty, PageTitle, Panel, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { usePlatforms, useSession } from "@/lib/session";
import type { Variant } from "@/lib/types";

function List({ rows, note }: { rows: Variant[]; note: (v: Variant) => string }) {
  const platform = usePlatforms();
  return (
    <ul className="divide-y divide-line">
      {rows.map((v) => (
        <li key={v.id}>
          <Link
            href={`/review/${v.item_id}?platform=${v.platform}`}
            className="grid gap-x-5 py-3 hover:text-accent sm:grid-cols-[11rem_6rem_1fr_auto] sm:items-center"
          >
            <span className="text-sm font-semibold tabular-nums">{note(v)}</span>
            <span className="text-sm text-muted">{platform(v.platform).label}</span>
            <span>{v.title}</span>
            <span>
              <Status value={v.status} />
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function Page() {
  const { brand } = useSession();
  const { data } = useApi<Variant[]>(`/brands/${brand.id}/calendar`, { refreshInterval: 10000 });
  if (!data) return <Empty>Loading…</Empty>;
  const pick = (...s: string[]) => data.filter((v) => s.includes(v.status));
  const problems = pick("failed", "needs_attention");
  const scheduled = pick("scheduled", "publishing").sort((a, b) =>
    (a.publish_at ?? "").localeCompare(b.publish_at ?? ""),
  );
  const approved = pick("approved");
  const published = pick("published").sort((a, b) =>
    (b.publication?.published_at ?? "").localeCompare(a.publication?.published_at ?? ""),
  );
  const at = (iso?: string | null) => (iso ? dateTime(iso, brand.timezone) : "Now");
  return (
    <>
      <PageTitle title="Calendar">
        <p className="text-sm text-muted">Times are in {brand.timezone.replaceAll("_", " ")}</p>
      </PageTitle>
      <div className="space-y-5">
        {problems.length > 0 && (
          <Panel title="Needs you">
            <List rows={problems} note={(v) => (v.status === "failed" ? "Not published" : "Not confirmed")} />
          </Panel>
        )}
        <Panel title="Scheduled">
          {scheduled.length ? (
            <List rows={scheduled} note={(v) => at(v.publish_at)} />
          ) : (
            <Empty>Nothing is scheduled. Approve a post, then pick a time for it.</Empty>
          )}
        </Panel>
        {approved.length > 0 && (
          <Panel title="Approved, no time chosen">
            <List
              rows={approved}
              note={(v) => (v.time_suggestions[0] ? `Try ${at(v.time_suggestions[0].publish_at)}` : "Choose a time")}
            />
          </Panel>
        )}
        <Panel title="Published">
          {published.length ? (
            <List rows={published} note={(v) => at(v.publication?.published_at)} />
          ) : (
            <Empty>Nothing has been published yet.</Empty>
          )}
        </Panel>
      </div>
    </>
  );
}
