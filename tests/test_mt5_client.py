from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

from local_trading_assistant.core.exceptions import (
    ConfigurationError,
    Mt5ConnectionError,
)
from local_trading_assistant.mt5.client import (
    Mt5ReadOnlyClient,
    detect_server_utc_offset,
)


class FakeMt5:
    ACCOUNT_TRADE_MODE_DEMO = 0
    TIMEFRAME_M5 = 5
    TIMEFRAME_M15 = 15
    TIMEFRAME_H1 = 60
    TIMEFRAME_H4 = 240
    TIMEFRAME_D1 = 1440
    ORDER_TYPE_BUY = 0

    def __init__(self, trade_mode=0):
        self.trade_mode = trade_mode
        self.initialized_with = None
        self.shutdown_calls = 0
        self.selected_symbols = []
        self.utc_now = int(datetime.now(timezone.utc).timestamp())
        self.server_offset = 3 * 60 * 60

    def initialize(self, *args):
        self.initialized_with = args
        return True

    def terminal_info(self):
        return {"connected": True, "name": "Axi MT5", "path": "terminal64.exe"}

    def account_info(self):
        return {
            "login": 12345678,
            "server": "Axi-Demo",
            "currency": "USD",
            "balance": 10000,
            "equity": 9995,
            "margin_free": 9950,
            "leverage": 100,
            "trade_mode": self.trade_mode,
            "trade_allowed": True,
            "trade_expert": True,
        }

    def copy_rates_from_pos(self, symbol, timeframe, start, limit):
        base = (
            self.utc_now
            + self.server_offset
            - (limit - 1) * 900
        )
        return [
            {
                "time": base + index * 900,
                "open": 100 + index,
                "high": 101 + index,
                "low": 99 + index,
                "close": 100.5 + index,
                "tick_volume": 1000 + index,
            }
            for index in range(limit)
        ]

    def symbol_info_tick(self, symbol):
        return {
            "bid": 100,
            "ask": 101,
            "last": 100.5,
            "time": self.utc_now + self.server_offset,
        }

    def symbol_info(self, symbol):
        return {
            "visible": symbol in self.selected_symbols,
            "volume_min": 0.01,
            "volume_step": 0.01,
            "volume_max": 10,
            "digits": 2,
            "trade_contract_size": 1,
            "point": 0.01,
            "trade_stops_level": 10,
            "trade_mode": 4,
            "path": "Forex\\ROW_STANDARD_FX\\BTCUSD",
        }

    def order_calc_profit(self, _side, _symbol, volume, entry, exit_price):
        return (exit_price - entry) * volume

    def symbol_select(self, symbol, selected):
        if selected:
            self.selected_symbols.append(symbol)
        return True

    def last_error(self):
        return (0, "ok")

    def shutdown(self):
        self.shutdown_calls += 1


def test_mt5_is_disabled_and_read_only_by_default(settings):
    disabled = settings.mt5.model_copy(update={"enabled": False})
    client = Mt5ReadOnlyClient(disabled, FakeMt5())
    with pytest.raises(ConfigurationError, match="desactivada"):
        client.connect()
    assert not hasattr(client, "order_send")
    assert not hasattr(client, "create_order")


def test_mt5_demo_connects_and_reads_without_credentials(settings):
    configured = settings.mt5.model_copy(
        update={"enabled": True, "terminal_path": "C:/Axi/terminal64.exe"}
    )
    module = FakeMt5()
    client = Mt5ReadOnlyClient(configured, module)
    snapshot = client.connect()
    assert snapshot.account.trade_mode == "demo"
    assert snapshot.account.login_masked == "****5678"
    assert module.initialized_with == ("C:/Axi/terminal64.exe",)
    for timeframe in ("5m", "15m", "1h", "4h", "1d"):
        rows = client.fetch_ohlcv("BTCUSD", timeframe, 50)
        assert len(rows) == 50
        assert rows[-1][0] == module.utc_now * 1000
    assert client.fetch_ticker("BTCUSD")["ask"] == 101
    assert client.clock_snapshot()["server_offset_hours"] == 3
    assert client.fetch_market_constraints("BTCUSD")["minimum_amount"] == 0.01
    assert client.fetch_market_constraints("BTCUSD")["trade_mode"] == 4
    assert client.notional_for_one_lot("BTCUSD", 101) == 101
    assert "BTCUSD" in module.selected_symbols
    client.close()
    assert module.shutdown_calls == 1


@pytest.mark.parametrize("hours", [2, 3])
def test_mt5_detects_broker_dst_offsets(hours):
    observed = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    raw = observed.timestamp() + hours * 3600 + 8
    offset, residual = detect_server_utc_offset(
        raw, observed_at=observed
    )
    assert offset == hours * 3600
    assert residual == 8


def test_mt5_rejects_clock_that_cannot_be_reconciled():
    observed = datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(Mt5ConnectionError, match="hora del servidor"):
        detect_server_utc_offset(
            observed.timestamp() + 3 * 3600 + 600,
            observed_at=observed,
        )


def test_mt5_reports_stale_symbol_tick_after_clock_is_synchronized(settings):
    class StaleSymbolMt5(FakeMt5):
        def symbol_info_tick(self, symbol):
            tick = super().symbol_info_tick(symbol)
            if symbol == "US500":
                tick["time"] -= 10 * 60
            return tick

    configured = settings.mt5.model_copy(update={"enabled": True})
    client = Mt5ReadOnlyClient(configured, StaleSymbolMt5())
    client.connect()
    client.fetch_ticker("AUDUSD")

    with pytest.raises(Mt5ConnectionError, match="precio reciente"):
        client.fetch_ticker("US500")

    snapshot = client.clock_snapshot()
    assert snapshot["server_offset_hours"] == 3
    assert snapshot["source_symbol"] == "AUDUSD"
    client.close()


def test_mt5_real_account_is_rejected_and_disconnected(settings):
    configured = settings.mt5.model_copy(update={"enabled": True})
    module = FakeMt5(trade_mode=2)
    client = Mt5ReadOnlyClient(configured, module)
    with pytest.raises(ConfigurationError, match="únicamente cuentas MT5 demo"):
        client.connect()
    assert module.shutdown_calls == 1
