import { SERVICE_DOCUMENT_BASES } from "@/lib/serviceDocumentBases";

export default function ServiceDocumentBasesPage() {
  return (
    <main className="rounded-2xl border border-zinc-200 bg-white p-5 text-zinc-900 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-50">
      <h1 className="text-2xl font-semibold">Виды оснований</h1>
      <ol className="mt-5 divide-y divide-zinc-200 dark:divide-zinc-800" aria-label="Виды оснований">
        {SERVICE_DOCUMENT_BASES.map((basis, index) => (
          <li key={basis.code} className="flex gap-4 py-3 text-sm">
            <span className="w-5 shrink-0 text-zinc-500">{index + 1}.</span>
            <span>{basis.title}</span>
          </li>
        ))}
      </ol>
    </main>
  );
}
