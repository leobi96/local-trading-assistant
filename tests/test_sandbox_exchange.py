from local_trading_assistant.exchange import sandbox_exchange as module
from local_trading_assistant.exchange.sandbox_exchange import CcxtSandboxExchange
from local_trading_assistant.security_credentials import ExchangeCredentials


def test_sandbox_is_first_client_call(monkeypatch):
    events = []

    class FakeClient:
        def __init__(self, options):
            events.append("constructed")

        def set_sandbox_mode(self, enabled):
            events.append(("sandbox", enabled))

        def fetch_balance(self):
            events.append("balance")
            return {"free": {}, "used": {}, "total": {}}

    monkeypatch.setattr(module.ccxt, "fakeexchange", FakeClient, raising=False)
    exchange = CcxtSandboxExchange(
        "fakeexchange", ExchangeCredentials(api_key="key", secret="secret")
    )
    assert events == ["constructed", ("sandbox", True)]
    exchange.fetch_balance()
    assert events[-1] == "balance"
