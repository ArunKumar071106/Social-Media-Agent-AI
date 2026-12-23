"use client";

import Link from "next/link";
import { Empty, Notice, PageTitle, Panel, Status } from "@/components/ui";
import { ExpiryNotice, useLinkedIn } from "@/components/linkedin";
import { useApi } from "@/lib/api";
import { dateTime, number } from "@/lib/format";
import { usePlatforms, useSession } from "@/lib/session";
import type { Analytics, Dashboard, ItemSummary } from "@/lib/types";

export default function Page() {
  const { brand } = useSession();
  const platform = usePlatforms();
  const { data } = useApi<Dashboard>(`/brands/${brand.id}/dashboard`, { refreshInterval: 10000 });
  const { data: queue } = useApi<ItemSummary[]>(`/brands/${brand.id}/review`, { refreshInterval: 10000 });
  const { data: stats } = useApi<Analytics>(`/brands/${brand.id}/analytics`);
  const { connection } = useLinkedIn(brand);
  const attention = (data?.counts.needs_attention ?? 0) + (data?.counts.failed ?? 0);
  return (
    <>
      <PageTitle title={brand.name}>
        <Link
          href="/campaigns"
          className="inline-flex min-h-10 items-center rounded-md bg-accent px-4 text-sm font-semibold text-on-accent"
        >
          New campaign
        </Link>
      </PageTitle>
      <div className="space-y-5">
        {brand.is_placeholder && (
          <Notice tone="info">
            The brand profile is a placeholder, so posts will be generic.{" "}
            <Link href="/brand" className="font-semibold underline">
              Complete the {brand.name} profile
            </Link>
          </Notice>
        )}
        <ExpiryNotice connection={connection} timezone={brand.timezone} />
        {attention > 0 && (
          <Notice tone="bad">
            {attention} {attention === 1 ? "post was" : "posts were"} not published cleanly.{" "}
            <Link href="/calendar" className="font-semibold underline">
              Open the calendar
            </Link>
          </Notice>
        )}
        <div className="grid gap-5 lg:grid-cols-[3fr_2fr]">
          <Panel title="Waiting for your approval">
            {!queue ? (
              <Empty>Loading…</Empty>
            ) : !queue.length ? (
              <Empty>Nothing to review. New posts appear here when the agents finish them.</Empty>
            ) : (
              <ul className="divide-y divide-line">
                {queue.slice(0, 6).map((i) => (
                  <li key={i.id}>
                    <Link href={`/review/${i.id}`} className="block py-3 hover:text-accent">
                      <span className="font-medium">{i.title}</span>
                      <span className="block text-sm text-muted">
                        {i.variants
                          .filter((v) => v.status === "in_review")
                          .map((v) => platform(v.platform).label)
                          .join(", ")}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="Going out next">
            {!data ? (
              <Empty>Loading…</Empty>
            ) : !data.upcoming.length ? (
              <Empty>Nothing is scheduled.</Empty>
            ) : (
              <ul className="space-y-3">
                {data.upcoming.map((u) => (
                  <li key={u.id}>
                    <Link href={`/review/${u.item_id}?platform=${u.platform}`} className="block hover:text-accent">
                      <span className="block text-sm font-semibold tabular-nums">
                        {dateTime(u.publish_at, brand.timezone)}
                      </span>
                      <span className="text-sm text-muted">
                        {platform(u.platform).label}: {u.title}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title="Recent campaigns">
            {!data ? (
              <Empty>Loading…</Empty>
            ) : !data.campaigns.length ? (
              <Empty>No campaigns yet. Start one and the agents will research and plan it.</Empty>
            ) : (
              <ul className="divide-y divide-line">
                {data.campaigns.map((c) => (
                  <li key={c.id}>
                    <Link href={`/campaigns/${c.id}`} className="flex items-start justify-between gap-3 py-3 hover:text-accent">
                      <span className="line-clamp-2">{c.goal}</span>
                      <Status value={c.status} />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel title={stats?.simulated ? "Performance (simulated)" : "Performance"}>
            {!stats ? (
              <Empty>Loading…</Empty>
            ) : !stats.totals.posts ? (
              <Empty>Results appear after your first post.</Empty>
            ) : (
              <dl className="space-y-2">
                {(
                  [
                    ["Published posts", stats.totals.posts],
                    ["Impressions", stats.totals.impressions],
                    ["Engagements", stats.totals.engagements],
                  ] as const
                ).map(([label, value]) => (
                  <div key={label} className="flex justify-between">
                    <dt className="text-muted">{label}</dt>
                    <dd className="font-semibold tabular-nums">{number(value)}</dd>
                  </div>
                ))}
              </dl>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
