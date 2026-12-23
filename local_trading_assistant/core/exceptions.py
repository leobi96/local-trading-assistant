class TradingAssistantError(Exception):
    """Error base que puede mostrarse de forma segura al usuario."""


class ConfigurationError(TradingAssistantError):
    pass


class MarketDataError(TradingAssistantError):
    pass


class StaleMarketDataError(MarketDataError):
    pass


class IncompleteMarketDataError(MarketDataError):
    pass


class SandboxError(TradingAssistantError):
    pass


class SandboxNetworkError(SandboxError):
    pass


class SandboxRejectedError(SandboxError):
    pass


class SandboxExchangeError(SandboxError):
    pass


class ExecutionHaltedError(TradingAssistantError):
    pass


class Mt5ConnectionError(TradingAssistantError):
    pass


class NotificationError(TradingAssistantError):
    pass
