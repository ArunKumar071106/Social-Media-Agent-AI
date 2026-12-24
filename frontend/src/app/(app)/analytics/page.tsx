"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, Empty, Notice, PageTitle, Panel, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { dateTime, number } from "@/lib/format";
import { can, usePlatforms, useSession } from "@/lib/session";
import type { Analytics, Group } from "@/lib/types";

/** Engagement rate per group. One measure, one hue; every bar carries its own value. */
function Bars({ rows }: { rows: Group[] }) {
  const max = Math.max(...rows.map((r) => r.engagement_rate), 0.01);
  return (
    <ul className="space-y-1">
      {rows.map((r) => (
        <li key={r.key} tabIndex={0} className="group relative rounded px-2 py-1.5 hover:bg-sunken">
          <div className="mb-1 flex justify-between gap-3 text-sm">
            <span>{r.label}</span>
            <span className="font-semibold tabular-nums">{r.engagement_rate}%</span>
          </div>
          <div className="h-3 border-l border-line">
            <div className="h-full rounded-r bg-bar" style={{ width: `${(100 * r.engagement_rate) / max}%` }} />
          </div>
          <div
            role="tooltip"
            className="pointer-events-none absolute right-2 bottom-full z-10 hidden rounded-md border border-line bg-panel px-3 py-2 text-sm shadow-lg group-hover:block group-focus:block"
          >
            {r.posts} {r.posts === 1 ? "post" : "posts"}, {number(r.impressions)} impressions
          </div>
        </li>
      ))}
    </ul>
  );
}

export default function Page() {
  const { brand } = useSession();
  const platform = usePlatforms();
  const { data, mutate } = useApi<Analytics>(`/brands/${brand.id}/analytics`, { refreshInterval: 10000 });
  const [asked, setAsked] = useState(false);
  const { busy, error, run } = useAction();
  if (!data) return <Empty>Loading…</Empty>;
  return (
    <>
      <PageTitle title="Analytics">
        {can(brand, "editor") && data.totals.posts > 0 && (
          <Button
            disabled={busy}
            onClick={() =>
              run(async () => {
                await api("POST", `/brands/${brand.id}/analytics/refresh`);
                setAsked(true);
                setTimeout(() => mutate(), 3000);
              })
            }
          >
            {asked ? "Refresh again" : "Refresh numbers"}
          </Button>
        )}
      </PageTitle>
      <div className="space-y-5">
        {error && <Notice tone="bad">{error}</Notice>}
        {data.simulated && (
          <Notice tone="wait">
            <strong>Simulated numbers.</strong> No real platform is connected, so these figures are invented to show how
            the page works. The agents do not learn from them.
          </Notice>
        )}
        {!data.totals.posts ? (
          <Panel>
            <Empty>Results appear here after your first post is published.</Empty>
          </Panel>
        ) : (
          <>
            <dl className="grid grid-cols-1 gap-5 sm:grid-cols-3">
              {(
                [
                  ["Published posts", data.totals.posts],
                  ["Impressions", data.totals.impressions],
                  ["Engagements", data.totals.engagements],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="rounded-lg border border-line bg-panel p-5">
                  <dt className="text-sm text-muted">{label}</dt>
                  <dd className="text-3xl font-semibold tracking-tight">{number(value)}</dd>
                </div>
              ))}
            </dl>
            <div className="grid items-start gap-5 lg:grid-cols-2">
              <Panel title="Engagement rate by platform">
                <Bars rows={data.by_platform} />
              </Panel>
              <Panel title="Engagement rate by topic">
                {data.by_topic.length ? <Bars rows={data.by_topic} /> : <Empty>No topics yet.</Empty>}
              </Panel>
            </div>
            <Panel title={data.simulated ? "Example insights from simulated numbers" : "What the results show"}>
              {data.insights.length ? (
                <ul className="space-y-3">
                  {data.insights.map((i) => (
                    <li key={i.id}>
                      <p className="font-medium">{i.title}</p>
                      <p className="text-muted">{i.body}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty>Nothing stands out yet. Insights compare your platforms and topics.</Empty>
              )}
            </Panel>
            <Panel title="Posts">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[720px] text-sm">
                  <thead className="text-left text-muted">
                    <tr className="border-b border-line">
                      <th className="py-2 pr-4 font-medium">Post</th>
                      <th className="pr-4 font-medium">Platform</th>
                      <th className="pr-4 font-medium">Published</th>
                      {["Impressions", "Likes", "Comments", "Shares", "Clicks", "Rate"].map((h) => (
                        <th key={h} className="pl-3 text-right font-medium">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {data.posts.map((p) => (
                      <tr key={p.variant_id}>
                        <td className="py-2 pr-4">
                          <Link href={`/review/${p.item_id}?platform=${p.platform}`} className="hover:text-accent">
                            {p.title}
                          </Link>
                        </td>
                        <td className="pr-4">{platform(p.platform).label}</td>
                        <td className="pr-4 whitespace-nowrap">{dateTime(p.published_at, brand.timezone)}</td>
                        {[p.impressions, p.likes, p.comments, p.shares, p.clicks].map((n, k) => (
                          <td key={k} className="pl-3 text-right tabular-nums">
                            {number(n)}
                          </td>
                        ))}
                        <td className="pl-3 text-right tabular-nums">{(100 * p.rate).toFixed(2)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mt-3 text-sm text-muted">
                Rate is likes, comments, shares and clicks divided by impressions.
              </p>
            </Panel>
          </>
        )}
      </div>
    </>
  );
}
