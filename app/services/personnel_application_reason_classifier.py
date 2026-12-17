"""Explicit application and order reasons used by timesheet notifications."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Reason:
    label_ru: str
    label_kk: str
    code: str


REASONS: dict[str, Reason] = {
    "SICK_LEAVE": Reason("Больничный", "Еңбекке жарамсыздық парағы", "Б"),
    "LEAVE.ANNUAL.GRANT": Reason("Трудовой отпуск", "Кезекті еңбек демалысы", "О"),
    "LEAVE.UNPAID.REQUEST": Reason("Административный отпуск", "Әкімшілік рұқсаты", "А"),
    "BUSINESS_TRIP": Reason("Командировка", "Іссапар", "К"),
}


def reason_for(type_code: str) -> Reason | None:
    return REASONS.get(type_code)
