// Only these cabinet downloads use the server's localized unit filename.
export function cabinetExcelFilename(response: Response, fallback: string): string {
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) {
    try { return decodeURIComponent(encoded.replace(/^"|"$/g, "")); }
    catch { /* Fall back when a proxy supplies a malformed header. */ }
  }
  return disposition.match(/filename="([^"]+)"/)?.[1] ?? fallback;
}
