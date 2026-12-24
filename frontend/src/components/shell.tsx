"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Dashboard, Me } from "@/lib/types";
import { DeleteAccount } from "./deletion";
import { Button, INPUT, Labeled, Notice, useAction } from "./ui";

const NAV = [
  ["/", "Dashboard"],
  ["/campaigns", "Campaigns"],
  ["/review", "Review"],
  ["/calendar", "Calendar"],
  ["/analytics", "Analytics"],
  ["/website", "Website"],
  ["/brand", "Brand"],
];

export function Shell({ children }: { children: React.ReactNode }) {
  const { me, config, brands, brand, chooseBrand } = useSession();
  const path = usePathname();
  const router = useRouter();
  const { data } = useApi<Dashboard>(`/brands/${brand.id}/dashboard`, { refreshInterval: 15000 });
  const waiting = data?.counts.in_review ?? 0;
  const { run } = useAction();
  return (
    <div className="min-h-dvh md:grid md:grid-cols-[220px_1fr]">
      <aside className="border-b border-line bg-panel md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:border-r md:border-b-0">
        <div className="p-4">
          <label className="block">
            <span className="mb-1 block text-xs text-muted">Brand</span>
            <select
              className={`${INPUT} font-semibold`}
              value={brand.id}
              onChange={(e) => {
                chooseBrand(e.target.value);
                router.push("/");
              }}
            >
              {brands.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-col">
          {NAV.map(([href, label]) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-10 items-center justify-between gap-2 rounded-md px-3 text-sm font-medium whitespace-nowrap ${active ? "bg-accent-soft text-accent" : "text-muted hover:text-ink"}`}
              >
                {label}
                {href === "/review" && waiting > 0 && (
                  <span className="rounded bg-wait-soft px-1.5 text-xs font-semibold text-wait">
                    {waiting}
                    <span className="sr-only"> waiting</span>
                  </span>
                )}
              </Link>
            );
          })}
        </nav>
        <div className="flex justify-between gap-4 px-4 pb-3 text-sm md:mt-auto md:block md:py-4">
          <p className="truncate text-muted" title={me.email}>
            {me.email}
          </p>
          <button
            type="button"
            className="font-semibold hover:underline"
            onClick={() =>
              run(async () => {
                await api("POST", "/auth/logout");
                // A full page load, so nothing from this account stays in memory.
                // eslint-disable-next-line @next/next/no-location-assign-relative-destination
                window.location.href = "/login";
              })
            }
          >
            Sign out
          </button>
        </div>
      </aside>
      <div className="min-w-0">
        {config.demo_ai && (
          <p className="bg-wait-soft px-6 py-2 text-sm text-wait">
            <strong>Demo AI.</strong> Posts and research are sample text. Add a Gemini API key to get real ones.
          </p>
        )}
        <main className="mx-auto max-w-6xl p-5 md:p-8">{children}</main>
      </div>
    </div>
  );
}

export function FirstBrand({ reload }: { reload: () => Promise<unknown> }) {
  const { data: me } = useApi<Me>("/auth/me");
  const [name, setName] = useState("");
  const { busy, error, run } = useAction();
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-4 p-6">
      <h1 className="text-2xl font-semibold tracking-tight">Add your first brand</h1>
      <p className="text-muted">Joining an existing team? Ask its owner to add your email address, then reload.</p>
      {error && <Notice tone="bad">{error}</Notice>}
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            const org = await api<{ id: string }>("POST", "/orgs", { name });
            const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
            await api("POST", `/orgs/${org.id}/brands`, { name, timezone });
            await reload();
          });
        }}
      >
        <Labeled label="Brand name">
          <input className={INPUT} required value={name} onChange={(e) => setName(e.target.value)} />
        </Labeled>
        <Button tone="primary" type="submit" disabled={busy}>
          Create brand
        </Button>
      </form>
      {me && <DeleteAccount email={me.email} />}
    </main>
  );
}
