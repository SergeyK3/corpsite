/** The termination date in an applied event or order item is the last day worked. */
export function terminationPlanningText(lastWorkingDay: string | null | undefined): string {
  if (!lastWorkingDay || !/^\d{4}-\d{2}-\d{2}$/.test(lastWorkingDay)) {
    return "Последний день работы не указан в кадровом событии или приказе.";
  }
  const [year, month, day] = lastWorkingDay.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.toISOString().slice(0, 10) !== lastWorkingDay) {
    return "Последний день работы не указан в кадровом событии или приказе.";
  }
  date.setUTCDate(date.getUTCDate() + 1);
  const nextDay = date.toISOString().slice(0, 10);
  const display = (iso: string) => iso.split("-").reverse().join(".");
  return `Последний день работы — ${display(lastWorkingDay)}. С ${display(nextDay)} не включать в график и табель.`;
}
