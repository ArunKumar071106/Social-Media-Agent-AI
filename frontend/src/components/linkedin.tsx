"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { api, useApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { can, useSession } from "@/lib/session";
import type { Brand, Connection } from "@/lib/types";
import { Button, Notice, Panel, useAction } from "./ui";

const WARN_DAYS = 14;
const PROBLEMS: Record<string, string> = {
  expired: "That LinkedIn sign-in took too long or was started elsewhere. Connect again.",
  declined: "LinkedIn was not connected because access was not given.",
  failed: "LinkedIn could not be connected. Try again. If it keeps failing, check the server log.",
  no_pages: "This LinkedIn account is not an administrator of any Page.",
};

export function useLinkedIn(brand: Brand) {
  const { data, mutate } = useApi<Connection[]>(`/brands/${brand.id}/connections`);
  const found = data?.find((c) => c.platform === "linkedin");
  return { loading: !data, connection: found?.real ? found : undefined, reload: mutate };
}

/** Says when access to a real account is about to end, or already has. */
export function ExpiryNotice({ connection, timezone }: { connection?: Connection; timezone: string }) {
  const [now] = useState(() => Date.now());
  if (!connection?.expires_at) return null;
  const left = Date.parse(connection.expires_at) - now;
  if (left > WARN_DAYS * 86_400_000) return null;
  return (
    <Notice tone={left > 0 ? "wait" : "bad"}>
      {left > 0
        ? `Access to ${connection.account} on LinkedIn ends ${dateTime(connection.expires_at, timezone)}. An owner should reconnect it on the Brand page before then.`
        : `Access to ${connection.account} on LinkedIn has expired. Posts will not go out until an owner reconnects it on the Brand page.`}
    </Notice>
  );
}

// Change this whenever the wording below changes, here and in backend/app/api/connections.py.
const CONSENT_VERSION = "2026-12";

function Consent({ brand, label }: { brand: Brand; label: string }) {
  const { config } = useSession();
  const [open, setOpen] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const { busy, error, run } = useAction();
  if (!open) return <Button onClick={() => setOpen(true)}>{label}</Button>;
  return (
    <form
      className="space-y-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const body = { agreed, version: CONSENT_VERSION };
          window.location.href = (await api<{ url: string }>("POST", `/brands/${brand.id}/linkedin/connect`, body)).url;
        });
      }}
    >
      <h3 className="font-semibold">Before you connect LinkedIn</h3>
      <dl className="space-y-2">
        <dt className="font-semibold">What we collect</dt>
        <dd>
          The names and IDs of Pages you administer, access to the Page you choose, and links and total views, likes,
          comments, shares and clicks for posts published from here.
        </dd>
        <dt className="font-semibold">When</dt>
        <dd>When you connect, when a post is published, and about every hour after that to update results.</dd>
        <dt className="font-semibold">Why</dt>
        <dd>
          To publish posts your team approved, show how they did, and suggest topics and times. It is not sold, used for
          advertising or sent to our AI provider.
        </dd>
        <dt className="font-semibold">How to stop</dt>
        <dd>
          An owner can choose Disconnect here at any time, or Delete LinkedIn data to also remove what was collected.
          Results are deleted after one year in any case.
        </dd>
      </dl>
      <label className="flex min-h-11 items-start gap-3 py-2">
        <input
          type="checkbox"
          required
          className="mt-1"
          checked={agreed}
          onChange={(e) => setAgreed(e.target.checked)}
        />
        <span>
          I agree to this use of my LinkedIn data
          {config.privacy_policy_url && (
            <>
              , as described in the{" "}
              <a className="text-accent underline" href={config.privacy_policy_url} target="_blank" rel="noreferrer">
                privacy policy
              </a>
            </>
          )}
          .
        </span>
      </label>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button tone="primary" type="submit" disabled={busy || !agreed}>
          Continue to LinkedIn
        </Button>
        <Button disabled={busy} onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ForgetLinkedIn({ brand, onDone }: { brand: Brand; onDone: (withdrawn: number) => Promise<unknown> }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const { busy, error, run } = useAction();
  if (done) return <p className="text-sm text-good">LinkedIn data was deleted.</p>;
  if (!open)
    return (
      <Button tone="danger" onClick={() => setOpen(true)}>
        Delete LinkedIn data
      </Button>
    );
  return (
    <div className="space-y-3 text-sm">
      <p>
        This disconnects LinkedIn and deletes post links, results and what was learned from them. It cannot be undone.
        Posts on LinkedIn itself stay there.
      </p>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button
          tone="danger"
          disabled={busy}
          onClick={() =>
            run(async () => {
              const r = await api<{ withdrawn: number }>("DELETE", `/brands/${brand.id}/linkedin/data`);
              setDone(true);
              await onDone(r.withdrawn);
            })
          }
        >
          Yes, delete it
        </Button>
        <Button disabled={busy} onClick={() => setOpen(false)}>
          Keep it
        </Button>
      </div>
    </div>
  );
}

function ChoosePage({ grantId, onDone }: { grantId: string; onDone: (withdrawn: number) => Promise<unknown> }) {
  const { chooseBrand } = useSession();
  const { data, error: gone } = useApi<{ brand_id: string; brand: string; pages: { id: string; name: string }[] }>(
    `/linkedin/grants/${grantId}`,
    { revalidateOnFocus: false },
  );
  const [chosen, setChosen] = useState("");
  const { busy, error, run } = useAction();
  if (gone) return <Notice tone="bad">{gone.message}</Notice>;
  if (!data) return <p className="text-muted">Loading your Pages…</p>;
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          const body = { grant_id: grantId, account_id: chosen };
          const result = await api<{ withdrawn: number }>("POST", `/brands/${data.brand_id}/linkedin`, body);
          chooseBrand(data.brand_id);
          await onDone(result.withdrawn);
        });
      }}
    >
      <fieldset>
        <legend className="mb-2 font-semibold">Which Page should {data.brand} post to?</legend>
        {data.pages.map((p) => (
          <label key={p.id} className="flex min-h-11 items-center gap-3">
            <input type="radio" name="page" required checked={chosen === p.id} onChange={() => setChosen(p.id)} />
            {p.name}
          </label>
        ))}
      </fieldset>
      <Notice tone="wait">
        LinkedIn posts you approve and publish after this will be public on this Page. Posts approved earlier go back to
        review, so nothing goes out that was approved for somewhere else.
      </Notice>
      {error && <Notice tone="bad">{error}</Notice>}
      <Button tone="primary" type="submit" disabled={busy}>
        Connect this Page
      </Button>
    </form>
  );
}

export function LinkedInPanel({ brand }: { brand: Brand }) {
  const { config } = useSession();
  const router = useRouter();
  const search = useSearchParams();
  const { mutate: refreshAll } = useSWRConfig();
  const { loading, connection, reload } = useLinkedIn(brand);
  const [confirming, setConfirming] = useState(false);
  const [withdrawn, setWithdrawn] = useState(0);
  const { busy, error, run } = useAction();
  const owner = can(brand, "owner");
  const grant = search.get("grant");
  const problem = PROBLEMS[search.get("linkedin") ?? ""];

  if (!config.linkedin && !connection)
    return (
      <Panel title="LinkedIn">
        <p className="text-muted">
          LinkedIn posts are simulated. To post for real, add the LinkedIn app details to the server. The README explains
          how.
        </p>
      </Panel>
    );
  const done = async (count: number) => {
    setWithdrawn(count);
    setConfirming(false);
    router.replace("/brand");
    await refreshAll((key) => typeof key === "string" && /^\/(brands|content)\//.test(key));
  };
  if (grant)
    return (
      <Panel title="LinkedIn">
        <ChoosePage grantId={grant} onDone={done} />
      </Panel>
    );
  return (
    <Panel title="LinkedIn">
      <div className="space-y-4">
        {problem && <Notice tone="bad">{problem}</Notice>}
        {error && <Notice tone="bad">{error}</Notice>}
        {withdrawn > 0 && (
          <Notice tone="info">
            {withdrawn === 1 ? "1 post went" : `${withdrawn} posts went`} back to review because the account changed.
          </Notice>
        )}
        {loading ? (
          <p className="text-muted">Loading…</p>
        ) : connection ? (
          <>
            <div>
              <p className="font-semibold">{connection.account}</p>
              <p className="text-sm text-muted">
                Approved posts are published here for real.
                {connection.connected_by && ` Connected by ${connection.connected_by}.`}
                {connection.expires_at && ` Access ends ${dateTime(connection.expires_at, brand.timezone)}.`}
              </p>
            </div>
            <ExpiryNotice connection={connection} timezone={brand.timezone} />
            {owner && (
              <div className="flex flex-wrap gap-2">
                {config.linkedin && <Consent brand={brand} label="Reconnect or change Page" />}
                <Button
                  tone="danger"
                  disabled={busy}
                  onClick={() =>
                    confirming
                      ? run(async () => {
                          const r = await api<{ withdrawn: number }>("DELETE", `/brands/${brand.id}/linkedin`);
                          await reload();
                          await done(r.withdrawn);
                        })
                      : setConfirming(true)
                  }
                >
                  {confirming ? "Yes, disconnect" : "Disconnect"}
                </Button>
              </div>
            )}
          </>
        ) : (
          <>
            <p className="text-muted">Not connected. LinkedIn posts are simulated.</p>
            {owner ? (
              <Consent brand={brand} label="Connect LinkedIn" />
            ) : (
              <p className="text-sm text-muted">An owner can connect a Page.</p>
            )}
          </>
        )}
        {owner && !loading && <ForgetLinkedIn brand={brand} onDone={done} />}
      </div>
    </Panel>
  );
}
