import type { GridDisplayRow } from "./cabinetGridApi.client";

export default function ScheduleRowMoveButtons({ row, blocked, onMove }: {
  row: GridDisplayRow;
  blocked: boolean;
  onMove: (scope: "employee" | "line", direction: -1 | 1) => void;
}) {
  if (!row.row_key || !row.employee_order_key) return null;
  const buttonClass = "rounded border px-1.5 py-0.5 text-xs disabled:opacity-50";
  return <>
    {row.show_employee_move && <>
      <button type="button" className={buttonClass} aria-label={`${row.employee_name}: блок выше`}
        disabled={blocked || !row.can_move_employee_up} onClick={() => onMove("employee", -1)}>Выше</button>
      <button type="button" className={buttonClass} aria-label={`${row.employee_name}: блок ниже`}
        disabled={blocked || !row.can_move_employee_down} onClick={() => onMove("employee", 1)}>Ниже</button>
    </>}
    <button type="button" className={buttonClass}
      aria-label={`${row.employee_name}, ${row.position_name ?? ""}: строку выше`}
      disabled={blocked || !row.can_move_line_up} onClick={() => onMove("line", -1)}>Строку выше</button>
    <button type="button" className={buttonClass}
      aria-label={`${row.employee_name}, ${row.position_name ?? ""}: строку ниже`}
      disabled={blocked || !row.can_move_line_down} onClick={() => onMove("line", 1)}>Строку ниже</button>
  </>;
}
