import type { ReactNode } from "react";

export type PersonnelCardTableRow = { key: string | number; cells: ReactNode[]; actions?: ReactNode; testId?: string };

export default function PersonnelCardTable({ columns, rows, empty, testId, actionColumn = true }: {
  columns: string[]; rows: PersonnelCardTableRow[]; empty: string; testId?: string; actionColumn?: boolean;
}) {
  return <div className="overflow-x-auto" data-testid={testId}><table className="w-full min-w-[850px] table-fixed text-left text-sm">
    <thead className="bg-zinc-50 dark:bg-zinc-900"><tr>{columns.map((column) => <th key={column} className="px-3 py-2 font-semibold">{column}</th>)}
      {actionColumn && <th className="w-56 px-3 py-2 font-semibold">Действия</th>}</tr></thead>
    <tbody>{rows.map((row) => <tr key={row.key} data-testid={row.testId} className="border-t align-top dark:border-zinc-800">
      {row.cells.map((value, index) => <td key={index} className="break-words px-3 py-2">{value ?? "—"}</td>)}
      {actionColumn && <td className="px-3 py-2"><div className="flex flex-wrap gap-2 [&_button]:whitespace-nowrap [&_a]:whitespace-nowrap">{row.actions ?? "—"}</div></td>}
    </tr>)}
      {rows.length === 0 && <tr><td colSpan={columns.length + Number(actionColumn)} className="px-3 py-3 text-zinc-500">{empty}</td></tr>}
    </tbody></table></div>;
}

export function PersonnelCardFieldTable({ rows, testId }: { rows: Array<[string, ReactNode]>; testId?: string }) {
  return <div className="overflow-x-auto" data-testid={testId}><table className="w-full table-fixed text-left text-sm">
    <thead className="bg-zinc-50 dark:bg-zinc-900"><tr><th className="w-56 px-3 py-2">Поле</th><th className="px-3 py-2">Значение</th></tr></thead>
    <tbody>{rows.map(([name, value]) => <tr key={name} className="border-t dark:border-zinc-800"><th scope="row" className="px-3 py-2 text-left font-medium">{name}</th><td className="break-words px-3 py-2">{value ?? "—"}</td></tr>)}</tbody>
  </table></div>;
}
