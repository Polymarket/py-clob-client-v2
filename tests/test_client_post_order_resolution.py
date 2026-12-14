import base64
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from py_clob_client_v2.client import ClobClient
from py_clob_client_v2.clob_types import (
    ApiCreds,
    OrderType,
    PostOrdersV1Args,
)
from py_clob_client_v2.constants import AMOY
from py_clob_client_v2.order_utils.model.side import Side

# publicly known private key
PRIVATE_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"


def _make_client() -> ClobClient:
    return ClobClient(
        host="http://localhost:8080",
        chain_id=AMOY,
        key=PRIVATE_KEY,
        creds=ApiCreds(
            api_key="key",
            api_secret=base64.urlsafe_b64encode(b"secret-secret-secret").decode(),
            api_passphrase="passphrase",
        ),
    )


def _make_signed_order():
    return SimpleNamespace(
        salt="1000",
        maker="0xmaker",
        signer="0xsigner",
        taker="0xtaker",
        tokenId="123",
        makerAmount="50",
        takerAmount="100",
        side=Side.BUY,
        expiration="0",
        nonce="0",
        feeRateBps="0",
        signatureType=0,
        signature="0xsig",
    )


def _make_order_response(**overrides) -> dict:
    response = {
        "success": True,
        "errorMsg": "",
        "orderID": "0xorder",
        "status": "matched",
        "takingAmount": "100",
        "makingAmount": "50",
    }
    response.update(overrides)
    return response


class TestPostOrder(unittest.TestCase):
    def test_returns_matched_response_without_polling_trades(self):
        client = _make_client()
        response = _make_order_response(tradeIDs=["trade-1"])
        with (
            patch.object(client, "_post", return_value=response),
            patch.object(client, "get_trades") as get_trades,
        ):
            res = client.post_order(_make_signed_order(), OrderType.FAK)

        self.assertEqual(res, response)
        get_trades.assert_not_called()

    def test_post_orders_returns_responses_without_polling_trades(self):
        client = _make_client()
        responses = [
            _make_order_response(orderID="0xorder-1", tradeIDs=["trade-1"]),
            _make_order_response(orderID="0xorder-2", status="live"),
        ]
        with (
            patch.object(client, "_post", return_value=responses),
            patch.object(client, "get_trades") as get_trades,
        ):
            res = client.post_orders(
                [
                    PostOrdersV1Args(
                        order=_make_signed_order(), orderType=OrderType.FOK
                    ),
                    PostOrdersV1Args(
                        order=_make_signed_order(), orderType=OrderType.GTC
                    ),
                ]
            )

        self.assertEqual(res, responses)
        get_trades.assert_not_called()


if __name__ == "__main__":
    unittest.main()
