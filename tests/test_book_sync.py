import unittest

from py_clob_client_v2.book_sync import MarketBookSync, ResyncReason, SyncAction
from py_clob_client_v2.utilities import (
    generate_orderbook_summary_hash,
    parse_raw_orderbook_summary,
)

EPOCH_1 = "11111111-2222-4333-8444-555555555555"
EPOCH_2 = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


class TestMarketBookSync(unittest.TestCase):
    def test_quiet_market_starts_at_seq_zero(self):
        sync = MarketBookSync("0xmarket1")
        res = sync.on_book({
            "market": "0xmarket1",
            "asset_id": "100",
            "bids": [{"price": "0.45", "size": "10"}],
            "asks": [],
            "epoch": EPOCH_1,
            "seq": 0,
        })
        self.assertEqual(res.action, SyncAction.APPLIED)
        self.assertEqual(sync.seq, 0)

        res = sync.on_price_change({
            "market": "0xmarket1",
            "price_changes": [
                {"asset_id": "100", "price": "0.46", "size": "20", "side": "BUY", "epoch": EPOCH_1, "seq": 1},
                {"asset_id": "101", "price": "0.54", "size": "20", "side": "SELL", "epoch": EPOCH_1, "seq": 1},
            ],
        })
        self.assertEqual(res.action, SyncAction.APPLIED)
        self.assertEqual(sync.seq, 1)
        self.assertEqual(sync.get_book("100").bids["0.46"], "20")

    def test_buffer_drop_stale_and_apply_contiguous(self):
        sync = MarketBookSync("0xmarket1")
        sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.40", "size": "5", "side": "BUY", "epoch": EPOCH_1, "seq": 9},
        ]})
        sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.41", "size": "15", "side": "BUY", "epoch": EPOCH_1, "seq": 10},
        ]})
        sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.42", "size": "25", "side": "BUY", "epoch": EPOCH_1, "seq": 11},
        ]})

        res = sync.on_book({
            "market": "0xmarket1",
            "asset_id": "100",
            "bids": [{"price": "0.41", "size": "15"}],
            "asks": [],
            "epoch": EPOCH_1,
            "seq": 10,
        })
        self.assertEqual(res.action, SyncAction.APPLIED)
        self.assertEqual(sync.seq, 11)
        self.assertEqual(sync.get_book("100").bids, {"0.41": "15", "0.42": "25"})

    def test_snapshot_lagged_triggers_resync(self):
        sync = MarketBookSync("0xmarket1")
        sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.50", "size": "10", "side": "BUY", "epoch": EPOCH_1, "seq": 15},
        ]})
        res = sync.on_book({
            "market": "0xmarket1",
            "asset_id": "100",
            "bids": [],
            "asks": [],
            "epoch": EPOCH_1,
            "seq": 10,
        })
        self.assertEqual(res.action, SyncAction.NEEDS_RESYNC)
        self.assertEqual(res.reason, ResyncReason.SNAPSHOT_LAGGED)

    def test_trade_book_equal_seq_and_epoch_change(self):
        sync = MarketBookSync("0xmarket1")
        sync.on_book({"market": "0xmarket1", "asset_id": "100", "bids": [], "asks": [], "epoch": EPOCH_1, "seq": 5})
        sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.50", "size": "0", "side": "BUY", "epoch": EPOCH_1, "seq": 6},
        ]})
        res = sync.on_book({"market": "0xmarket1", "asset_id": "100", "bids": [], "asks": [], "epoch": EPOCH_1, "seq": 6})
        self.assertEqual(res.action, SyncAction.APPLIED)
        self.assertEqual(sync.seq, 6)

        res = sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.50", "size": "1", "side": "BUY", "epoch": EPOCH_1, "seq": 8},
        ]})
        self.assertEqual(res.action, SyncAction.NEEDS_RESYNC)
        self.assertEqual(res.reason, ResyncReason.SEQUENCE_GAP)

        res = sync.on_price_change({"market": "0xmarket1", "price_changes": [
            {"asset_id": "100", "price": "0.50", "size": "1", "side": "BUY", "epoch": EPOCH_2, "seq": 1},
        ]})
        self.assertEqual(res.action, SyncAction.NEEDS_RESYNC)
        self.assertEqual(res.reason, ResyncReason.EPOCH_CHANGED)

    def test_parse_summary_preserves_seq_zero_and_hash_unchanged(self):
        raw = {
            "market": "0xmarket1",
            "asset_id": "100",
            "timestamp": "1700000000000",
            "bids": [{"price": "0.5", "size": "10"}],
            "asks": [{"price": "0.6", "size": "10"}],
            "min_order_size": "5",
            "neg_risk": False,
            "tick_size": "0.01",
            "last_trade_price": "0.55",
            "hash": "",
            "epoch": EPOCH_1,
            "seq": 0,
        }
        obs = parse_raw_orderbook_summary(raw)
        self.assertEqual(obs.epoch, EPOCH_1)
        self.assertEqual(obs.seq, 0)
        h_with = generate_orderbook_summary_hash(obs)
        obs.epoch = None
        obs.seq = None
        h_without = generate_orderbook_summary_hash(obs)
        self.assertEqual(h_with, h_without)


if __name__ == "__main__":
    unittest.main()
