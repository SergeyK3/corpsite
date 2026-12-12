import { describe, expect, it } from "vitest";
import { displayAbsenceCode, normalizeAbsenceCode } from "./absenceCodes";

describe("timesheet reason codes", () => {
  it("accepts every Kazakh variant and stores one canonical code", () => {
    expect(normalizeAbsenceCode("ж/п")).toBe("Б");
    expect(normalizeAbsenceCode("Е/Д")).toBe("О");
    expect(normalizeAbsenceCode("ә")).toBe("А");
    expect(normalizeAbsenceCode("Ә/Р")).toBe("А");
    expect(normalizeAbsenceCode("і")).toBe("К");
    expect(normalizeAbsenceCode("І/С")).toBe("К");
  });

  it("shows legacy leave without changing its stored value", () => {
    expect(displayAbsenceCode("ОТ", "kk")).toBe("Е/Д");
    expect(displayAbsenceCode("ОТ", "ru")).toBe("ОТ");
    expect(displayAbsenceCode("К", "kk")).toBe("І/С");
  });
});
