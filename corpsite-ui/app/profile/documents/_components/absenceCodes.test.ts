import { describe, expect, it } from "vitest";
import { displayAbsenceCode, normalizeAbsenceCode } from "./absenceCodes";

describe("timesheet reason codes", () => {
  it("normalizes supported Kazakh codes and rejects unsupported markers", () => {
    expect(normalizeAbsenceCode("ж/п")).toBe("Б");
    expect(normalizeAbsenceCode("Е/Д")).toBe("О");
    expect(normalizeAbsenceCode("ә")).toBeNull();
    expect(normalizeAbsenceCode("Ә/Р")).toBeNull();
    expect(normalizeAbsenceCode("і")).toBeNull();
    expect(normalizeAbsenceCode("І/С")).toBe("К");
  });

  it("displays leave and trip with current localized codes", () => {
    expect(displayAbsenceCode("ОТ", "kk")).toBe("ЕД");
    expect(displayAbsenceCode("ОТ", "ru")).toBe("О");
    expect(displayAbsenceCode("К", "kk")).toBe("ІС");
  });
});
