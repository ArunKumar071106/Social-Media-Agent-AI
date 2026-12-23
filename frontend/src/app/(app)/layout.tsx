"use client";

import dynamic from "next/dynamic";
import { FirstBrand, Shell } from "@/components/shell";

// Everything here depends on the signed-in person, so there is nothing to render on the server.
const SessionProvider = dynamic(() => import("@/lib/session").then((m) => m.SessionProvider), { ssr: false });

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <SessionProvider empty={(reload) => <FirstBrand reload={reload} />}>
      <Shell>{children}</Shell>
    </SessionProvider>
  );
}
