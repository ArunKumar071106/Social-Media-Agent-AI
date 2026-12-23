import type { Finding } from "@/lib/types";
import { Empty } from "./ui";

export function Research({ findings }: { findings: Finding[] }) {
  if (!findings.length) return <Empty>No findings yet.</Empty>;
  return (
    <ul className="space-y-4">
      {findings.map((f, n) => (
        <li key={n}>
          <p className="font-medium">{f.title}</p>
          <p className="text-sm text-muted">{f.summary}</p>
          {f.sources.length ? (
            <ul className="mt-1 flex flex-wrap gap-x-4 text-sm">
              {f.sources.map((s) => (
                <li key={s.url}>
                  <a href={s.url} target="_blank" rel="noreferrer" className="text-accent underline">
                    {s.title}
                  </a>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-sm text-wait">No source found for this one</p>
          )}
        </li>
      ))}
    </ul>
  );
}
