import math
import unittest

from strategy_research import (
    validate_candles,
    simulate_strategy,
    simulate_buy_and_hold,
    run_walk_forward,
    STRATEGIES,
)


def synthetic_candles(count=720):
    candles = []
    close = 100.0
    for index in range(count):
        # Deterministic trend + cycle creates multiple market regimes without randomness.
        close = 100.0 + index * 0.035 + 5.0 * math.sin(index / 8.0) + 2.0 * math.sin(index / 2.7)
        open_price = close * (1.0 - 0.001 * math.sin(index / 3.0))
        high = max(open_price, close) * 1.004
        low = min(open_price, close) * 0.996
        candles.append([index * 86_400_000, open_price, high, low, close, 1000.0 + index])
    return candles


class StrategyResearchTests(unittest.TestCase):
    def test_candle_validation_rejects_duplicate_timestamps(self):
        candles = synthetic_candles(5)
        candles[3][0] = candles[2][0]
        with self.assertRaises(ValueError):
            validate_candles(candles)

    def test_buy_and_hold_applies_costs_and_returns_finite_metrics(self):
        result = simulate_buy_and_hold(synthetic_candles(100), start_index=60)
        self.assertTrue(math.isfinite(result['final_equity']))
        self.assertGreater(result['fees_paid'], 0)
        self.assertEqual(result['trades'], 0)
        self.assertIn('max_drawdown_pct', result)

    def test_all_strategy_variants_run_without_lookahead_errors(self):
        candles = synthetic_candles(180)
        for strategy in STRATEGIES:
            result = simulate_strategy(strategy, candles, start_index=60)
            self.assertTrue(math.isfinite(result['final_equity']))
            self.assertGreaterEqual(result['max_drawdown_pct'], 0)
            self.assertIn('trade_log', result)

    def test_walk_forward_test_windows_are_chronological_and_non_overlapping(self):
        result = run_walk_forward(synthetic_candles(720))
        folds = result['folds']
        self.assertGreater(len(folds), 1)
        for index, fold in enumerate(folds):
            self.assertLess(fold['train_start'], fold['train_end'])
            self.assertLess(fold['train_end'], fold['test_start'])
            self.assertLess(fold['test_start'], fold['test_end'])
            if index:
                self.assertLess(folds[index - 1]['test_end'], fold['test_start'])
        self.assertEqual(result['summary']['folds'], len(folds))


if __name__ == '__main__':
    unittest.main(verbosity=2)
