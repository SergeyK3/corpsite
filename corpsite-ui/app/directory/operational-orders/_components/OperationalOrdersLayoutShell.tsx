"use client";

import * as React from "react";
import { usePathname } from "next/navigation";

import { apiAuthMe } from "@/lib/api";
import { loadWithTimeout } from "@/lib/loadWithTimeout";
import type { MeInfo } from "@/lib/types";

import { canSeeOperationalOrdersNav } from "../_lib/permissions";
import AccessDeniedPanel from "./AccessDeniedPanel";
import OperationalOrdersSectionHeader from "./OperationalOrdersSectionHeader";

export default function OperationalOrdersLayoutShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [me, setMe] = React.useState<MeInfo | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [retry, setRetry] = React.useState(0);

  React.useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    loadWithTimeout(apiAuthMe(), "Не удалось загрузить профиль")
      .then(value => { if (live) setMe(value); })
      .catch(reason => { if (live) setError(reason instanceof Error ? reason.message : "Не удалось загрузить профиль."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [retry]);

  const denied = !loading && (me == null || !canSeeOperationalOrdersNav(me));

  return (
    <div className="mx-auto w-full max-w-[1440px] px-4 py-3">
      <div className="rounded-2xl border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-950">
        {pathname === "/directory/operational-orders" && <div className="border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
          <OperationalOrdersSectionHeader />
        </div>}
        <div className="min-w-0 p-4">
          {loading ? (
            <p className="text-sm text-zinc-500">Загрузка…</p>
          ) : error ? (
            <div role="alert" className="space-y-2 text-sm text-red-700">
              <p>{error}</p>
              <button type="button" onClick={() => setRetry(value => value + 1)} className="rounded border px-3 py-1">Повторить</button>
            </div>
          ) : denied ? (
            <AccessDeniedPanel me={me} />
          ) : (
            children
          )}
        </div>
      </div>
    </div>
  );
}
