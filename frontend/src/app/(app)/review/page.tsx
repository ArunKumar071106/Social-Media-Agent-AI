"use client";

import Link from "next/link";
import { Empty, PageTitle, Panel, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { usePlatforms, useSession } from "@/lib/session";
import type { ItemSummary } from "@/lib/types";

export default function Page() {
  const { brand } = useSession();
  const platform = usePlatforms();
  const { data } = useApi<ItemSummary[]>(`/brands/${brand.id}/review`, { refreshInterval: 8000 });
  return (
    <>
      <PageTitle title="Review" />
      <Panel>
        {!data ? (
          <Empty>Loading…</Empty>
        ) : !data.length ? (
          <Empty>You are up to date. Finished posts from your campaigns appear here.</Empty>
        ) : (
          <ul className="divide-y divide-line">
            {data.map((i) => (
              <li key={i.id}>
                <Link href={`/review/${i.id}`} className="block py-4 hover:text-accent">
                  <span className="font-medium">{i.title}</span>
                  <span className="mt-2 flex flex-wrap gap-x-5 gap-y-2 text-sm text-ink">
                    {i.variants.map((v) => (
                      <span key={v.id} className="flex items-center gap-2">
                        {platform(v.platform).label} <Status value={v.status} />
                      </span>
                    ))}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}
