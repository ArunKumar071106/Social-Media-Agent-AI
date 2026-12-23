import type { Campaign, Finding } from "@/lib/types";
import { Empty } from "./ui";

export function Research({ findings }: { findings: Finding[] }) {
  if (!findings.length) return <Empty>No research. Add links or notes when you start a campaign.</Empty>;
  return (
    <ul className="space-y-4">
      {findings.map((f, n) => (
        <li key={n}>
          <p className="font-medium">{f.title}</p>
          <p className="text-sm text-muted">{f.summary}</p>
          {f.sources.length ? (
            <ul className="mt-1 flex flex-wrap gap-x-4 text-sm">
              {f.sources.map((s) => (
                <li key={s.url} className="wrap-anywhere">
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noreferrer" className="text-accent underline">
                      {s.title}
                    </a>
                  ) : (
                    <span className="text-muted">{s.title}</span>
                  )}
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

/** What the team gave the agents, and whether each page could be read. */
export function Sources({ links, notes }: { links: Campaign["links"]; notes: string }) {
  if (!links.length && !notes) return null;
  return (
    <div className="mt-5 space-y-3 border-t border-line pt-4 text-sm">
      <h3 className="font-semibold">What your team added</h3>
      <ul className="space-y-2">
        {links.map((l) => (
          <li key={l.url} className="wrap-anywhere">
            <a href={l.url} target="_blank" rel="noreferrer" className="text-accent underline">
              {l.url}
            </a>
            {l.read === false && <span className="block text-wait">Could not be read, so it was not used</span>}
          </li>
        ))}
      </ul>
      {notes && (
        <details>
          <summary className="cursor-pointer font-semibold">Notes</summary>
          <p className="mt-2 wrap-anywhere whitespace-pre-wrap">{notes}</p>
        </details>
      )}
    </div>
  );
}
