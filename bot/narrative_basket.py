from __future__ import annotations

from dataclasses import replace

from bot.models import Candidate


def mark_basket_leaders(candidates: list[Candidate], min_basket_size: int = 4, leader_count: int = 2) -> list[Candidate]:
    if len(candidates) < min_basket_size:
        return list(candidates)
    up = [candidate for candidate in candidates if candidate.change_15m > 0 and candidate.volume_ratio_5m >= 1.5]
    down = [candidate for candidate in candidates if candidate.change_15m < 0 and candidate.volume_ratio_5m >= 1.5]
    selected = up if len(up) >= min_basket_size else down if len(down) >= min_basket_size else []
    leaders = {
        candidate.symbol
        for candidate in sorted(selected, key=lambda item: (abs(item.change_15m), item.quote_volume_24h), reverse=True)[:leader_count]
    }
    basket_name = "SYNC_UP" if selected is up and selected else "SYNC_DOWN" if selected else None
    basket_symbols = {candidate.symbol for candidate in selected}
    return [
        replace(
            candidate,
            basket_name=basket_name if candidate.symbol in basket_symbols else None,
            is_basket_leader=candidate.symbol in leaders,
        )
        for candidate in candidates
    ]
