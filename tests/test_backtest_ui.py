from datetime import datetime, timezone

import pyarrow as pa

from local_trading_assistant.backtesting.models import BacktestTrade
from local_trading_assistant.ui.backtest_page import _trades_dataframe


def test_trade_table_is_arrow_compatible():
    now = datetime.now(timezone.utc)
    trade = BacktestTrade(
        entry_time=now,
        exit_time=now,
        entry_price=100,
        exit_price=103,
        quantity=0.1,
        entry_fee=0.01,
        exit_fee=0.01,
        gross_pnl=0.3,
        net_pnl=0.28,
        exit_reason="Take profit",
        capital_before_entry=1000,
        allocation_fraction=0.01,
    )
    frame = _trades_dataframe([trade])
    table = pa.Table.from_pandas(frame)
    assert table.num_rows == 1
    assert str(frame["entry_time"].dtype) == "datetime64[ns, UTC]"
    assert frame.iloc[0]["exit_reason"] == "Take profit"
