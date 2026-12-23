from local_trading_assistant.market_data.data_service import MarketDataService


class FakeExchange:
    def fetch_ohlcv(self, symbol, timeframe, limit):
        return [
            [1_700_000_000_000 + index * 900_000, 10, 12, 9, 11, 100]
            for index in range(limit)
        ]

    def close(self):
        pass


def test_market_data_normalizes_public_candles_to_utc():
    frame = MarketDataService(FakeExchange()).download_candles("BTC/USDT", "15m", 60)
    assert len(frame) == 60
    assert str(frame["timestamp"].dt.tz) == "UTC"
    assert set(frame["symbol"]) == {"BTC/USDT"}
    assert set(frame["timeframe"]) == {"15m"}
