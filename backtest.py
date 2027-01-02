"""Baseline historical comparison (daily by default); simulation only."""
from strategy_research import main

if __name__ == "__main__":
    main(default_mode="compare", default_timeframe="1d")
