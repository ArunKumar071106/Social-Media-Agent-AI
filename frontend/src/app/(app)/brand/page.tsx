"use client";

import { Suspense, useState } from "react";
import { DeleteAccount, DeleteForever } from "@/components/deletion";
import { LinkedInPanel } from "@/components/linkedin";
import { StylePanel } from "@/components/style";
import { Button, INPUT, Labeled, Notice, PageTitle, Panel, useAction } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { lines } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import type { Brand, Role } from "@/lib/types";

const TEXTS = [
  ["description", "What the brand does", "Products or services, and what makes it different."],
  ["audience", "Audience", "Who you want to reach, and what they care about."],
  ["tone", "Tone of voice", "How the brand sounds. A sentence you would write helps."],
] as const;
const LISTS = [
  ["topics", "Main topics", "The Strategy Agent plans around these. One per line."],
  ["competitors", "Competitors", "Names or websites to watch. One per line."],
  ["banned_words", "Words to avoid", "Posts that contain these cannot be approved. One per line."],
] as const;

function Profile({ brand, onSaved }: { brand: Brand; onSaved: () => Promise<unknown> }) {
  const [form, setForm] = useState({
    ...brand,
    topics: brand.topics.join("\n"),
    competitors: brand.competitors.join("\n"),
    banned_words: brand.banned_words.join("\n"),
  });
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  const bind = (key: keyof typeof form) => ({
    className: INPUT,
    value: form[key] as string,
    onChange: (e: { target: { value: string } }) => {
      setSaved(false);
      setForm({ ...form, [key]: e.target.value });
    },
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          await api("PUT", `/brands/${brand.id}`, {
            ...form,
            topics: lines(form.topics),
            competitors: lines(form.competitors),
            banned_words: lines(form.banned_words),
          });
          await onSaved();
          setSaved(true);
        });
      }}
    >
      <fieldset disabled={!can(brand, "editor")} className="space-y-5">
        <div className="grid gap-5 sm:grid-cols-2">
          <Labeled label="Brand name">
            <input required maxLength={200} {...bind("name")} />
          </Labeled>
          <Labeled label="Timezone">
            <select {...bind("timezone")}>
              {[...new Set([brand.timezone, ...Intl.supportedValuesOf("timeZone")])].map((tz) => (
                <option key={tz}>{tz}</option>
              ))}
            </select>
          </Labeled>
          <Labeled label="Industry">
            <input maxLength={200} {...bind("industry")} />
          </Labeled>
          <Labeled label="Website">
            <input maxLength={500} {...bind("website")} />
          </Labeled>
        </div>
        {TEXTS.map(([key, label, help]) => (
          <Labeled key={key} label={label} help={help}>
            <textarea rows={3} maxLength={5000} {...bind(key)} />
          </Labeled>
        ))}
        <div className="grid gap-5 sm:grid-cols-3">
          {LISTS.map(([key, label, help]) => (
            <Labeled key={key} label={label} help={help}>
              <textarea rows={5} {...bind(key)} />
            </Labeled>
          ))}
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        <div className="flex items-center gap-3">
          <Button tone="primary" type="submit" disabled={busy}>
            Save profile
          </Button>
          <span role="status" className="text-sm text-good">
            {saved && "Saved"}
          </span>
        </div>
      </fieldset>
    </form>
  );
}

const ROLES: [Role, string][] = [
  ["viewer", "Viewer: can look"],
  ["editor", "Editor: can create and edit"],
  ["approver", "Approver: can approve and schedule"],
  ["owner", "Owner: can also manage people"],
];

function Team({ brand }: { brand: Brand }) {
  const org = brand.organization;
  const { data, mutate } = useApi<{ id: string; email: string; role: Role }[]>(`/orgs/${org.id}/members`);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("editor");
  const { busy, error, run } = useAction();
  const owner = can(brand, "owner");
  return (
    <Panel title={`People at ${org.name}`}>
      <ul className="mb-4 divide-y divide-line">
        {data?.map((m) => (
          <li key={m.id} className="flex items-center justify-between gap-3 py-2">
            <span className="min-w-0">
              <span className="block truncate">{m.email}</span>
              <span className="text-sm text-muted capitalize">{m.role}</span>
            </span>
            {owner && (
              <button
                type="button"
                disabled={busy}
                className="text-sm font-semibold text-bad"
                aria-label={`Remove ${m.email}`}
                onClick={() =>
                  run(async () => {
                    await api("DELETE", `/orgs/${org.id}/members/${m.id}`);
                    await mutate();
                  })
                }
              >
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
      {error && <Notice tone="bad">{error}</Notice>}
      {owner && (
        <form
          className="mt-3 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api("PUT", `/orgs/${org.id}/members`, { email, role });
              setEmail("");
              await mutate();
            });
          }}
        >
          <Labeled label="Email" help="They sign in with this address. No email is sent.">
            <input className={INPUT} type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Labeled>
          <Labeled label="Role">
            <select className={INPUT} value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Labeled>
          <Button type="submit" disabled={busy}>
            Add or update person
          </Button>
        </form>
      )}
    </Panel>
  );
}

function AddBrand() {
  const { brand, me, chooseBrand, reloadBrands } = useSession();
  const [name, setName] = useState("");
  const [target, setTarget] = useState(brand.organization.id);
  const { busy, error, run } = useAction();
  const owned = me.organizations.filter((o) => o.role === "owner");
  return (
    <Panel title="Add a brand">
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const org = target === "new" ? (await api<{ id: string }>("POST", "/orgs", { name })).id : target;
            const added = await api<Brand>("POST", `/orgs/${org}/brands`, {
              name,
              timezone: brand.timezone,
            });
            await reloadBrands();
            chooseBrand(added.id);
          });
        }}
      >
        <Labeled label="Brand name">
          <input className={INPUT} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </Labeled>
        <Labeled label="Client" help="People only see brands of clients they belong to.">
          <select className={INPUT} value={target} onChange={(e) => setTarget(e.target.value)}>
            {owned.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
            <option value="new">New client with this name</option>
          </select>
        </Labeled>
        {error && <Notice tone="bad">{error}</Notice>}
        <Button type="submit" disabled={busy}>
          Add brand
        </Button>
      </form>
    </Panel>
  );
}

export default function Page() {
  const { brand, me, reloadBrands } = useSession();
  const org = brand.organization;
  return (
    <>
      <PageTitle title="Brand" />
      <div className="grid items-start gap-5 lg:grid-cols-[2fr_1fr]">
        <div className="space-y-5">
          <Panel>
            {brand.is_placeholder && (
              <div className="mb-5">
                <Notice tone="info">
                  This is placeholder text, not real information about {brand.name}. Replace it and save; the agents
                  base everything on it.
                </Notice>
              </div>
            )}
            <Profile key={brand.id} brand={brand} onSaved={reloadBrands} />
          </Panel>
          <StylePanel key={`style-${brand.id}`} brand={brand} />
        </div>
        <div className="space-y-5">
          <Suspense>
            <LinkedInPanel key={`linkedin-${brand.id}`} brand={brand} />
          </Suspense>
          <Team key={brand.organization.id} brand={brand} />
          <AddBrand key={brand.id} />
          {can(brand, "owner") && (
            <Panel title={`Delete ${org.name}`}>
              <DeleteForever key={org.id} what="Delete this client" confirm={org.name} path={`/orgs/${org.id}/delete`}>
                <p>
                  This deletes every brand of {org.name}, with its campaigns, posts, files, results and history. People
                  who belong to no other client lose their account.
                </p>
                <p>Posts that are already on LinkedIn stay there. Delete those on LinkedIn.</p>
              </DeleteForever>
            </Panel>
          )}
          <Panel title="Your account">
            <p className="mb-4 text-sm text-muted">Signed in as {me.email}</p>
            <DeleteAccount email={me.email} />
          </Panel>
        </div>
      </div>
    </>
  );
}
