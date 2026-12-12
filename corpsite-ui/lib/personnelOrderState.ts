export function personnelOrderStateText(
  orderStatus: string | null | undefined,
  applicationStatus: "APPLIED" | "NOT_APPLIED" | null | undefined,
): string[] {
  const order: Record<string, string> = {
    DRAFT: "Приказ: черновик",
    SIGNED: "Приказ: подписан",
    REGISTERED: "Приказ: зарегистрирован",
    VOIDED: "Приказ: аннулирован",
    CANCELLED: "Приказ: аннулирован",
  };
  const result: string[] = [];
  if (orderStatus) result.push(order[orderStatus] || `Статус приказа: ${orderStatus}`);
  if (applicationStatus === "APPLIED") result.push("Кадровое действие: применено");
  if (applicationStatus === "NOT_APPLIED") result.push("Кадровое действие: не применено");
  return result;
}
