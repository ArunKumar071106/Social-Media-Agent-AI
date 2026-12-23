"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { lines } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { Content, Media, PlatformSpec, Variant } from "@/lib/types";
import { Button, INPUT, Labeled, Notice, useAction } from "./ui";

const MAX_MB = 50;
const IMPROVABLE = ["title", "text", "hashtags"];

/** Asks for a better version of one field. It only changes the draft, never the saved post. */
function Improve({ label, value, ask, onChange }: {
  label: string;
  value: string;
  ask: (wish: string) => Promise<{ value: string | string[]; problems: string[] }>;
  onChange: (value: string) => void;
}) {
  const [wish, setWish] = useState("");
  const [before, setBefore] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const name = label.toLowerCase();
  return (
    <div className="mt-2 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <input
          aria-label={`Wish for the ${name}`}
          placeholder={label === "Hashtags" || label === "Tags" ? "Optional: for startups, local…" : "Optional: shorter, friendlier…"}
          className={`${INPUT} min-w-40 flex-1`}
          maxLength={500}
          value={wish}
          onChange={(e) => setWish(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && e.preventDefault()}
        />
        <Button
          disabled={busy || !value.trim()}
          onClick={() =>
            run(async () => {
              const result = await ask(wish);
              setBefore(value);
              setProblems(result.problems);
              onChange(Array.isArray(result.value) ? result.value.join(", ") : result.value);
            })
          }
        >
          {busy ? "Improving…" : `Improve ${name}`}
        </Button>
        {before !== null && (
          <Button
            disabled={busy}
            onClick={() => {
              onChange(before);
              setBefore(null);
              setProblems([]);
            }}
          >
            Undo
          </Button>
        )}
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      {before !== null && (
        <p role="status" className="text-sm text-muted">
          This is a suggestion. Check the facts, then save.
          {problems.length > 0 && ` To fix: ${problems.join("; ")}.`}
        </p>
      )}
    </div>
  );
}

const isImage = (m: Media) => m.content_type.startsWith("image/");

export function MediaView({ media, small = false }: { media: Media; small?: boolean }) {
  const src = `/api/media/${media.id}`;
  const size = small ? "max-h-40 rounded-md" : "max-h-80 rounded-md";
  return isImage(media) ? (
    // eslint-disable-next-line @next/next/no-img-element -- private, per-user files cannot go through the optimiser
    <img src={src} alt={media.alt || media.filename} className={size} />
  ) : (
    <video src={src} controls className={size} />
  );
}

/** One attached file with its alt text, which is part of what gets approved. */
function MediaItem({ media, text, onChange, onRemove }: {
  media: Media;
  text: string;
  onChange: (alt: string) => void;
  onRemove: () => void;
}) {
  const { busy, error, run } = useAction();
  return (
    <li className="space-y-3 rounded-md border border-line p-4">
      <MediaView media={media} small />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="wrap-anywhere">{media.filename}</span>
        {media.ai && <span className="text-muted">Made with AI</span>}
        <button type="button" className="font-semibold text-bad" onClick={onRemove}>
          Remove
        </button>
      </div>
      {isImage(media) && (
        <>
          <Labeled label="Alt text" help="Read aloud to people who cannot see the image.">
            <textarea
              className={INPUT}
              rows={2}
              maxLength={1000}
              value={media.alt ?? ""}
              onChange={(e) => onChange(e.target.value)}
            />
          </Labeled>
          <Button
            disabled={busy}
            onClick={() =>
              run(async () => onChange((await api<{ alt: string }>("POST", `/media/${media.id}/alt-text`, { text })).alt))
            }
          >
            {busy ? "Looking at the image…" : "Suggest alt text"}
          </Button>
          {error && <Notice tone="bad">{error}</Notice>}
        </>
      )}
    </li>
  );
}

export function Editor({
  variant,
  spec,
  brandId,
  onClose,
  onSaved,
}: {
  variant: Variant;
  spec: PlatformSpec;
  brandId: string;
  onClose: () => void;
  onSaved: () => Promise<unknown>;
}) {
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      spec.fields.map((f) => {
        const value = variant.content[f.key] ?? "";
        return [f.key, Array.isArray(value) ? value.join(", ") : value];
      }),
    ),
  );
  const [media, setMedia] = useState(variant.media);
  const { config } = useSession();
  const creating = useAction();
  const setAlt = (id: string, alt: string) => setMedia((all) => all.map((m) => (m.id === id ? { ...m, alt } : m)));
  const create = () =>
    creating.run(async () => {
      const text = draft.text.slice(0, 10000);
      const made = await api<Media>("POST", `/variants/${variant.id}/image`, { brief: draft.visual_brief, text });
      setMedia((m) => [...m, made]);
      const { alt } = await api<{ alt: string }>("POST", `/media/${made.id}/alt-text`, { text });
      setAlt(made.id, alt);
    });
  const { busy, error, run } = useAction();
  const written = (): Content =>
    Object.fromEntries(spec.fields.map((f) => [f.key, f.kind === "list" ? lines(draft[f.key]) : draft[f.key]]));
  const save = () =>
    run(async () => {
      const content = written();
      const body = { content, media: media.map((m) => ({ id: m.id, alt: m.alt ?? "" })), content_hash: variant.content_hash };
      await api("PUT", `/variants/${variant.id}`, body);
      await onSaved();
      onClose();
    });
  const upload = (file: File) =>
    run(async () => {
      if (file.size > MAX_MB * 1024 * 1024) throw new Error(`Files can be up to ${MAX_MB} MB`);
      const form = new FormData();
      form.append("file", file);
      const added = await api<Media>("POST", `/brands/${brandId}/media`, form);
      setMedia((m) => [...m, added]);
    });
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      {variant.approval && (
        <Notice tone="wait">Saving a change withdraws the approval{variant.publish_at && " and the schedule"}.</Notice>
      )}
      {spec.fields.map((f) => {
        const props = {
          className: INPUT,
          value: draft[f.key],
          onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [f.key]: e.target.value }),
        };
        const help = [
          f.kind === "list" && "Separate with commas",
          f.max_length && f.max_length < 10000 && `Up to ${f.max_length} characters`,
          f.help,
        ].filter(Boolean);
        return (
          <div key={f.key}>
            <Labeled label={f.label} help={help.join(". ")}>
              {f.kind === "textarea" ? <textarea rows={f.key === "text" ? 9 : 4} {...props} /> : <input {...props} />}
            </Labeled>
            {IMPROVABLE.includes(f.key) && (
              <Improve
                label={f.label}
                value={draft[f.key]}
                ask={(wish) => api("POST", `/variants/${variant.id}/improve`, { field: f.key, content: written(), wish })}
                onChange={(value) => setDraft((d) => ({ ...d, [f.key]: value }))}
              />
            )}
          </div>
        );
      })}
      <div>
        <Labeled label="Images and video" help={`JPEG, PNG, WebP or MP4, up to ${MAX_MB} MB`}>
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp,video/mp4"
            className="block text-sm"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) upload(file);
              e.target.value = "";
            }}
          />
        </Labeled>
        {config.create_images && spec.creates_images && (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Button disabled={creating.busy || (draft.visual_brief ?? "").trim().length < 10} onClick={create}>
              {creating.busy ? "Creating…" : "Create image"}
            </Button>
            <p className="text-sm text-muted">
              Made with AI from the visual brief above. {!config.demo_ai && "Google charges for each image."}
            </p>
          </div>
        )}
        {creating.error && <Notice tone="bad">{creating.error}</Notice>}
        <ul className="mt-3 space-y-3">
          {media.map((m) => (
            <MediaItem
              key={m.id}
              media={m}
              text={draft.text.slice(0, 10000)}
              onChange={(alt) => setAlt(m.id, alt)}
              onRemove={() => setMedia((all) => all.filter((x) => x.id !== m.id))}
            />
          ))}
        </ul>
      </div>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex gap-2">
        <Button tone="primary" type="submit" disabled={busy || creating.busy}>
          Save changes
        </Button>
        <Button onClick={onClose}>Discard</Button>
      </div>
    </form>
  );
}
