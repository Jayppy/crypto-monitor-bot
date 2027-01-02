"""Final untouched holdout test for Kraken daily spot strategies."""
from strategy_research import main

if __name__ == "__main__":
    main(default_mode="holdout", default_timeframe="1d")
