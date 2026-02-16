# Python
from dataclasses import dataclass


@dataclass
class RiskConfig:
    balance_usdt: float
    risk_per_trade_pct: float = 0.01  # 1%
    max_portfolio_risk_pct: float = 0.05  # 5%
    max_open_trades: int = 5
    leverage: int = 25
    stop_loss_pct: float = 0.01  # 1%


class RiskManager:
    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg

    def can_open_trade(
        self, open_trades: int, current_portfolio_risk_pct: float
    ) -> bool:
        if open_trades >= self.cfg.max_open_trades:
            return False

        if (
            current_portfolio_risk_pct + self.cfg.risk_per_trade_pct
            > self.cfg.max_portfolio_risk_pct
        ):
            return False

        return True

    def position_size_usdt(self) -> float:
        """
        Notional position size (USDT)
        """
        risk_usdt = self.cfg.balance_usdt * self.cfg.risk_per_trade_pct
        position = risk_usdt / self.cfg.stop_loss_pct
        return round(position, 2)

    def required_margin_usdt(self) -> float:
        position = self.position_size_usdt()
        margin = position / self.cfg.leverage
        return round(margin, 2)
