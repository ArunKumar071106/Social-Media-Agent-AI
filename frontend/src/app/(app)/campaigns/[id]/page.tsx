"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { Research, Sources } from "@/components/research";
import { Button, Empty, Notice, PageTitle, Panel, Status, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { number } from "@/lib/format";
import type { CampaignDetail, Run } from "@/lib/types";

const STEPS = [
  ["research", "Research"],
  ["strategy", "Strategy"],
  ["creation", "Creation"],
  ["optimization", "Optimisation"],
  ["adaptation", "Adaptation"],
  ["quality", "Quality check"],
] as const;
const WORKING = ["queued", "planning", "generating", "finalizing"];

function Progress({ runs, posts }: { runs: Run[]; posts: number }) {
  return (
    <ol className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-3 lg:grid-cols-6">
      {STEPS.map(([key, label], n) => {
        const mine = runs.filter((r) => r.agent === key);
        const done = new Set(mine.filter((r) => r.status === "done").map((r) => r.item_id)).size;
        const goal = n < 2 ? 1 : posts;
        const running = mine.some((r) => r.status === "running");
        const complete = done >= goal;
        const model = mine.findLast((r) => r.model)?.model.split("/").at(-1);
        return (
          <li key={key} className="bg-panel p-4">
            <p className="text-sm font-semibold">{label}</p>
            <p className={`text-sm ${complete ? "text-good" : running ? "text-accent" : "text-muted"}`}>
              {complete ? "Done" : running ? "Working…" : done ? `${done} of ${goal}` : "Waiting"}
            </p>
            {model && <p className="text-xs wrap-anywhere text-muted">{model}</p>}
          </li>
        );
      })}
    </ol>
  );
}

export default function Page() {
  const { id } = useParams<{ id: string }>();
  const { data, error, mutate } = useApi<CampaignDetail>(`/campaigns/${id}`, {
    refreshInterval: (d) =>
      !d || WORKING.includes(d.status) || d.items.some((i) => WORKING.includes(i.status)) ? 2000 : 15000,
  });
  const action = useAction();
  if (error) return <Notice tone="bad">{error.status === 404 ? "This campaign does not exist." : error.message}</Notice>;
  if (!data) return <Empty>Loading…</Empty>;
  const tokens = data.runs.reduce((sum, r) => sum + r.input_tokens + r.output_tokens, 0);
  const retry = (path: string) =>
    action.run(async () => {
      await api("POST", path);
      await mutate();
    });
  return (
    <>
      <PageTitle title={data.goal}>
        <Status value={data.status} />
      </PageTitle>
      <div className="space-y-5">
        {action.error && <Notice tone="bad">{action.error}</Notice>}
        {data.status === "failed" && (
          <Notice tone="bad">
            <p className="mb-2">Planning stopped: {data.error}</p>
            <Button disabled={action.busy} onClick={() => retry(`/campaigns/${id}/retry`)}>
              Try again
            </Button>
          </Notice>
        )}
        <Progress runs={data.runs} posts={data.post_count} />
        <div className="grid items-start gap-5 lg:grid-cols-[3fr_2fr]">
          <Panel title="Posts">
            {!data.items.length ? (
              <Empty>The Strategy Agent has not picked the topics yet.</Empty>
            ) : (
              <ul className="divide-y divide-line">
                {data.items.map((i) => (
                  <li key={i.id} className="py-4 first:pt-0 last:pb-0">
                    <div className="flex items-start justify-between gap-3">
                      {i.variants.length ? (
                        <Link href={`/review/${i.id}`} className="font-medium hover:text-accent">
                          {i.title}
                        </Link>
                      ) : (
                        <span className="font-medium">{i.title}</span>
                      )}
                      <Status value={i.status} />
                    </div>
                    <p className="text-sm text-muted">{i.angle}</p>
                    <p className="mt-1 text-sm text-muted">
                      Topic score {i.utility.total}
                      {i.utility.learned_factor !== undefined &&
                        i.utility.learned_factor !== 1 &&
                        `, adjusted ×${i.utility.learned_factor} from past results`}
                    </p>
                    {i.status === "failed" && (
                      <div className="mt-2">
                        <Notice tone="bad">
                          <p className="mb-2">Writing stopped: {i.error}</p>
                          <Button disabled={action.busy} onClick={() => retry(`/content/${i.id}/retry`)}>
                            Try again
                          </Button>
                        </Notice>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <div className="space-y-5">
            {data.plan.rationale && (
              <Panel title="Why these topics">
                <p>{data.plan.rationale}</p>
                {!!data.plan.not_chosen?.length && (
                  <details className="mt-3 text-sm">
                    <summary className="cursor-pointer font-semibold">Ideas not chosen</summary>
                    <ul className="mt-2 space-y-1 text-muted">
                      {data.plan.not_chosen.map((t) => (
                        <li key={t.title}>
                          {t.title} ({t.utility.total})
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </Panel>
            )}
            <Panel title="Research">
              {data.summary && <p className="mb-4">{data.summary}</p>}
              {data.status === "queued" || data.status === "planning" ? (
                <Empty>The Research Agent is working.</Empty>
              ) : (
                <Research findings={data.research} />
              )}
              <Sources links={data.links} notes={data.notes} />
            </Panel>
            {tokens > 0 && <p className="text-sm text-muted">{number(tokens)} AI tokens used</p>}
          </div>
        </div>
      </div>
    </>
  );
}
