from local_trading_assistant.exchange.base_exchange import BaseExchange
from local_trading_assistant.exchange.ccxt_exchange import CcxtExchange


def create_public_exchange(exchange_id: str) -> BaseExchange:
    return CcxtExchange(exchange_id)
