from __future__ import annotations

from bot.models import ClosedTrade


def build_report(trades: list[ClosedTrade]) -> dict[str, float | int | dict[str, float]]:
    total = sum(trade.net_pnl for trade in trades)
    wins = [trade for trade in trades if trade.net_pnl > 0]
    losses = [trade for trade in trades if trade.net_pnl < 0]
    fees = sum(trade.fees for trade in trades)
    total_gross = sum(trade.gross_pnl for trade in trades)
    reference_basis_cost = sum(getattr(trade, "reference_basis_cost", 0.0) for trade in trades)
    slippage_cost = sum(getattr(trade, "slippage_cost", 0.0) for trade in trades)
    spread_cost = sum(getattr(trade, "spread_cost", 0.0) for trade in trades)
    funding_cost = sum(getattr(trade, "funding_cost", 0.0) for trade in trades)
    total_cost = sum(_trade_total_cost(trade) for trade in trades)
    gross_win = sum(trade.net_pnl for trade in wins)
    gross_loss = abs(sum(trade.net_pnl for trade in losses))
    average_win = gross_win / len(wins) if wins else 0.0
    average_loss = sum(trade.net_pnl for trade in losses) / len(losses) if losses else 0.0
    payoff_ratio = average_win / abs(average_loss) if average_loss else 0.0
    expectancy = total / len(trades) if trades else 0.0
    by_grade: dict[str, float] = {}
    by_strategy: dict[str, float] = {}
    for trade in trades:
        by_grade[trade.grade] = by_grade.get(trade.grade, 0.0) + trade.net_pnl
        strategy_name = getattr(trade, "strategy_name", "breakout") or "breakout"
        by_strategy[strategy_name] = by_strategy.get(strategy_name, 0.0) + trade.net_pnl
    return {
        "trade_count": len(trades),
        "total_gross_pnl": round(total_gross, 8),
        "total_net_pnl": round(total, 8),
        "fees": round(fees, 8),
        "reference_basis_cost": round(reference_basis_cost, 8),
        "slippage_cost": round(slippage_cost, 8),
        "spread_cost": round(spread_cost, 8),
        "funding_cost": round(funding_cost, 8),
        "total_cost": round(total_cost, 8),
        "cost_drag_pct": round(total_cost / abs(total_gross), 8) if total_gross else 0.0,
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "profit_factor": gross_win / gross_loss if gross_loss else (float("inf") if gross_win else 0.0),
        "average_win": round(average_win, 8),
        "average_loss": round(average_loss, 8),
        "payoff_ratio": round(payoff_ratio, 8),
        "expectancy": round(expectancy, 8),
        "max_drawdown": round(_max_drawdown(trades), 8),
        "largest_win": max((trade.net_pnl for trade in trades), default=0.0),
        "largest_loss": min((trade.net_pnl for trade in trades), default=0.0),
        "by_grade": by_grade,
        "by_strategy": by_strategy,
    }


def _max_drawdown(trades: list[ClosedTrade]) -> float:
    equity = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for trade in trades:
        equity += trade.net_pnl
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
    return max_drawdown


def _trade_total_cost(trade: ClosedTrade) -> float:
    explicit = getattr(trade, "total_cost", None)
    if explicit is not None:
        return float(explicit)
    return (
        trade.fees
        + getattr(trade, "reference_basis_cost", 0.0)
        + getattr(trade, "slippage_cost", 0.0)
        + getattr(trade, "spread_cost", 0.0)
        + getattr(trade, "funding_cost", 0.0)
    )
