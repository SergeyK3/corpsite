"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

const href = "/directory/service-document-bases";

export default function SidebarServiceDocumentBasesGroup() {
  const pathname = usePathname();
  const active = pathname === href;
  const [open, setOpen] = useState(active);

  return (
    <div role="group" aria-label="Справочники" className="space-y-1">
      <button
        type="button"
        aria-expanded={open}
        aria-controls="service-document-base-directory-link"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center justify-between rounded-lg border border-zinc-200 bg-zinc-100 px-2.5 py-1 text-left text-sm leading-tight text-zinc-800 transition hover:bg-zinc-200 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-700"
      >
        <span>Справочники</span>
        <span aria-hidden="true" className={open ? "rotate-180" : ""}>▾</span>
      </button>
      <div id="service-document-base-directory-link" hidden={!open} className="ml-2 border-l border-zinc-200 pl-2 dark:border-zinc-800">
        <Link
          href={href}
          aria-current={active ? "page" : undefined}
          className={`block rounded-lg px-2.5 py-1 text-sm leading-tight ${active
            ? "bg-zinc-200 text-zinc-900 dark:bg-zinc-800 dark:text-zinc-50"
            : "text-zinc-600 hover:bg-zinc-200 dark:text-zinc-400 dark:hover:bg-zinc-700"}`}
        >
          Виды оснований
        </Link>
      </div>
    </div>
  );
}
