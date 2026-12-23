export function dateTime(iso: string, timeZone: string) {
  return new Intl.DateTimeFormat("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
    timeZone,
  }).format(new Date(iso));
}

/** The value a datetime-local input needs, as wall-clock time in the given timezone. */
export function localInput(iso: string, timeZone: string) {
  const parts = new Intl.DateTimeFormat("sv-SE", {
    dateStyle: "short",
    timeStyle: "short",
    timeZone,
  }).format(new Date(iso));
  return parts.replace(" ", "T");
}

export const number = (n: number) => new Intl.NumberFormat("en").format(n);

const LABELS: Record<string, string> = {
  in_review: "Needs review",
  needs_attention: "Check platform",
  generating: "Writing",
  finalizing: "Finishing",
  completed: "Reviewed",
  planned: "Planned",
};
export const statusLabel = (s: string) =>
  LABELS[s] ?? (s.charAt(0).toUpperCase() + s.slice(1)).replaceAll("_", " ");

export const lines = (text: string) =>
  text
    .split(/[\n,]/)
    .map((t) => t.trim())
    .filter(Boolean);
