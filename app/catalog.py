"""Витрина магазина. Цены Stars — целые числа, без копеек."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    code: str
    days: int
    stars: int
    title: str
    tagline: str
    popular: bool = False


PLANS: tuple[Plan, ...] = (
    Plan("month", 30, 150, "Старт", "30 дней защищённого интернета"),
    Plan("quarter", 90, 390, "Оптимум", "3 месяца · выгоднее на 13%", True),
    Plan("year", 365, 1290, "Максимум", "12 месяцев · лучшая цена"),
)
PLAN_MAP = {plan.code: plan for plan in PLANS}


def get_plan(code: str) -> Plan | None:
    return PLAN_MAP.get(code)
