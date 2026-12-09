from unittest import TestCase

from py_clob_client_v2 import ApiCreds, ClobClient, OpenOrderParams
from py_clob_client_v2.endpoints import ORDERS

TEST_HOST = "https://example.invalid"
TEST_KEY = "0x0000000000000000000000000000000000000000000000000000000000000001"


class TestClientOpenOrders(TestCase):
    """From December 14, 2026 the CLOB answers 400 to GET /data/orders with
    asset_id but no market, so the client refuses such a request."""

    def setUp(self):
        self.client = ClobClient(
            host=TEST_HOST,
            chain_id=80002,
            key=TEST_KEY,
            creds=ApiCreds(
                api_key="key",
                api_secret="c2VjcmV0LXNlY3JldC1zZWNyZXQ=",
                api_passphrase="passphrase",
            ),
        )
        self.calls = []

        def fake_get(endpoint, headers=None, params=None):
            self.calls.append({"endpoint": endpoint, "params": params})
            return {"data": [], "next_cursor": "LTE="}

        self.client._get = fake_get

    def test_rejects_asset_id_without_market(self):
        for params in (
            OpenOrderParams(asset_id="123"),
            OpenOrderParams(asset_id="123", market=" "),
        ):
            with self.assertRaisesRegex(ValueError, "requires market when asset_id is set"):
                self.client.get_open_orders(params)
        self.assertEqual(self.calls, [])

    def test_sends_asset_id_with_market(self):
        self.client.get_open_orders(OpenOrderParams(market="0xmarket", asset_id="123"))

        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["endpoint"], f"{TEST_HOST}{ORDERS}")
        self.assertEqual(self.calls[0]["params"]["market"], "0xmarket")
        self.assertEqual(self.calls[0]["params"]["asset_id"], "123")

    def test_market_only_and_unfiltered_unchanged(self):
        self.client.get_open_orders(OpenOrderParams(market="0xmarket"))
        self.client.get_open_orders()

        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0]["params"]["market"], "0xmarket")
        self.assertNotIn("asset_id", self.calls[0]["params"])
        self.assertNotIn("asset_id", self.calls[1]["params"])
