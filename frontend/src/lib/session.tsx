"use client";

import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { setCsrf, useApi } from "./api";
import type { Brand, Config, Me, Role } from "./types";

interface Session {
  me: Me;
  config: Config;
  brands: Brand[];
  brand: Brand;
  chooseBrand: (id: string) => void;
  reloadBrands: () => Promise<unknown>;
}

const Context = createContext<Session | null>(null);
const RANK: Role[] = ["viewer", "editor", "approver", "owner"];

export const can = (brand: Brand, role: Role) => RANK.indexOf(brand.role) >= RANK.indexOf(role);

export function useSession() {
  const session = useContext(Context);
  if (!session) throw new Error("useSession needs SessionProvider");
  return session;
}

export function usePlatforms() {
  const { config } = useSession();
  return (key: string) => config.platforms.find((p) => p.key === key)!;
}

export function SessionProvider({
  children,
  empty,
}: {
  children: React.ReactNode;
  empty: (reload: () => Promise<unknown>) => React.ReactNode;
}) {
  const router = useRouter();
  const { data: me, error } = useApi<Me>("/auth/me");
  const { data: config } = useApi<Config>("/config", { revalidateOnFocus: false });
  const { data: brands, mutate } = useApi<Brand[]>(me ? "/brands" : null);
  const [chosen, setChosen] = useState<string | null>(() =>
    typeof window === "undefined" ? null : localStorage.getItem("brand"),
  );

  useEffect(() => {
    if (error?.status === 401) router.replace("/login");
  }, [error, router]);
  useEffect(() => {
    if (me) setCsrf(me.csrf);
  }, [me]);

  if (error && error.status !== 401)
    return (
      <p role="alert" className="p-10 text-center text-bad">
        {error.message}
      </p>
    );
  if (!me || !config || !brands) return <p className="p-10 text-center text-muted">Loading…</p>;
  if (!brands.length) return empty(mutate);

  const chooseBrand = (id: string) => {
    localStorage.setItem("brand", id);
    setChosen(id);
  };
  const brand = brands.find((b) => b.id === chosen) ?? brands[0];
  return (
    <Context value={{ me, config, brands, brand, chooseBrand, reloadBrands: mutate }}>{children}</Context>
  );
}
