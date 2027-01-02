"""Walk-forward BTC/USD and QNT/USD strategy research. No real orders are placed."""
from strategy_research import main

if __name__ == "__main__":
    main(default_mode="walk-forward", default_timeframe="1d")
