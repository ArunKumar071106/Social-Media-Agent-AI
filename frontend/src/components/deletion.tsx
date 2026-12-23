"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { Button, INPUT, Labeled, Notice, useAction } from "./ui";

/** Asks the person to type a name before deleting something for good. */
export function DeleteForever({
  what,
  confirm,
  path,
  children,
}: {
  what: string;
  confirm: string;
  path: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const { busy, error, run } = useAction();
  if (!open)
    return (
      <Button tone="danger" onClick={() => setOpen(true)}>
        {what}
      </Button>
    );
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        run(async () => {
          await api("POST", path, { confirm: typed });
          // A full page load, so nothing that was deleted stays in memory.
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination
          window.location.href = "/";
        });
      }}
    >
      <div className="space-y-2 text-sm">{children}</div>
      <Labeled label={`Type ${confirm} to confirm`}>
        <input
          className={INPUT}
          required
          autoComplete="off"
          autoCapitalize="off"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
      </Labeled>
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="flex flex-wrap gap-2">
        <Button
          tone="danger"
          type="submit"
          disabled={busy || typed.trim().toLowerCase() !== confirm.trim().toLowerCase()}
        >
          Delete forever
        </Button>
        <Button disabled={busy} onClick={() => setOpen(false)}>
          Keep it
        </Button>
      </div>
    </form>
  );
}

export function DeleteAccount({ email }: { email: string }) {
  return (
    <DeleteForever what="Delete my account" confirm={email} path="/account/delete">
      <p>This removes your name and email address, and you leave every team.</p>
      <p>
        LinkedIn Pages you connected are disconnected. Approvals you gave stay on record, shown as given by a deleted
        person.
      </p>
    </DeleteForever>
  );
}
