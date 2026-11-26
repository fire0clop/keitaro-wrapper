"""Распределение долей офферов в потоке.

Правила (как в существующем редакторе):
* удалённые офферы получают 0 и в Keitaro не уходят;
* закреплённые (pinned) офферы сохраняют свою долю;
* остаток 100 − Σ(закреплённых) делится поровну между незакреплёнными,
  целыми процентами; лишние единицы получают первые по порядку
  (3 оффера → 34/33/33, закреплён 25 → 38/37).
"""
from dataclasses import dataclass

TOTAL = 100


class ShareError(ValueError):
    pass


@dataclass
class OfferShare:
    offer_id: int
    share: int = 0
    pinned: bool = False
    removed: bool = False


def split_evenly(total: int, n: int) -> list[int]:
    if n <= 0:
        return []
    base, extra = divmod(total, n)
    return [base + 1 if i < extra else base for i in range(n)]


def rebalance(offers: list[OfferShare]) -> list[OfferShare]:
    """Пересчитывает доли на месте и возвращает тот же список."""
    active = [o for o in offers if not o.removed]
    for o in offers:
        if o.removed:
            o.share = 0
            o.pinned = False

    pinned = [o for o in active if o.pinned]
    free = [o for o in active if not o.pinned]

    for o in pinned:
        if not 0 <= o.share <= TOTAL:
            raise ShareError(f"Доля оффера {o.offer_id} должна быть от 0 до 100")
    pinned_sum = sum(o.share for o in pinned)
    if pinned_sum > TOTAL:
        raise ShareError(f"Сумма закреплённых долей {pinned_sum}% больше 100%")

    for o, share in zip(free, split_evenly(TOTAL - pinned_sum, len(free))):
        o.share = share
    return offers


def validate_for_push(offers: list[OfferShare]) -> None:
    active = [o for o in offers if not o.removed]
    if not active:
        raise ShareError("В потоке должен остаться хотя бы один оффер")
    ids = [o.offer_id for o in offers]
    if len(ids) != len(set(ids)):
        raise ShareError("Оффер добавлен в поток дважды")
    total = sum(o.share for o in active)
    if total != TOTAL:
        raise ShareError(f"Сумма долей {total}%, а должна быть 100%")
