import Link from "next/link";

export default function DocumentsSubnav({ active }: { active: "orders" | "memos" | "approvals" | "my-order-projects" }) {
  return <nav aria-label="Разделы документов" className="flex flex-wrap gap-4 border-b border-zinc-200 pb-3 text-sm dark:border-zinc-700">
    <Link href="/profile/documents" aria-current={active === "orders" ? "page" : undefined}
          className={active === "orders" ? "font-semibold text-blue-700" : "text-zinc-600 underline dark:text-zinc-300"}>Приказы</Link>
    <Link href="/profile/documents/memos" aria-current={active === "memos" ? "page" : undefined}
          className={active === "memos" ? "font-semibold text-blue-700" : "text-zinc-600 underline dark:text-zinc-300"}>Записки</Link>
    <Link href="/profile/documents/approvals" aria-current={active === "approvals" ? "page" : undefined}
          className={active === "approvals" ? "font-semibold text-blue-700" : "text-zinc-600 underline dark:text-zinc-300"}>На согласование</Link>
    <Link href="/profile/documents/my-order-projects" aria-current={active === "my-order-projects" ? "page" : undefined}
          className={active === "my-order-projects" ? "font-semibold text-blue-700" : "text-zinc-600 underline dark:text-zinc-300"}>Мои проекты приказов</Link>
  </nav>;
}
