"""Thin Stellar testnet client: account funding and transaction submission.

Everything network-facing lives here so the escrow and agent logic can be
unit-tested offline. Defaults to Stellar testnet; pass a different Horizon
URL and network passphrase to run elsewhere.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

from stellar_sdk import Account, Keypair, Network, Server

TESTNET_HORIZON = "https://horizon-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"
EXPLORER_TX = "https://stellar.expert/explorer/testnet/tx/{tx_hash}"
EXPLORER_ACCOUNT = "https://stellar.expert/explorer/testnet/account/{account_id}"

# 100 stroops is the network minimum; 1000 keeps demo transactions landing
# quickly even if the testnet fee market spikes. Cost is negligible.
BASE_FEE = 1000


@dataclass
class SubmittedTx:
    """Result of a successfully submitted transaction."""

    hash: str
    ledger: int

    @property
    def explorer_url(self) -> str:
        return EXPLORER_TX.format(tx_hash=self.hash)


class StellarClient:
    """Minimal wrapper around Horizon for the operations this app needs."""

    def __init__(
        self,
        horizon_url: str = TESTNET_HORIZON,
        network_passphrase: str = Network.TESTNET_NETWORK_PASSPHRASE,
    ) -> None:
        self.server = Server(horizon_url)
        self.network_passphrase = network_passphrase

    # -- accounts ---------------------------------------------------------

    def fund_with_friendbot(self, public_key: str) -> None:
        """Create and fund a testnet account via Friendbot (testnet only)."""
        url = f"{FRIENDBOT}?{urllib.parse.urlencode({'addr': public_key})}"
        request = urllib.request.Request(
            url, headers={"User-Agent": "agentpay-escrow/0.1"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            json.load(response)

    def load_account(self, public_key: str) -> Account:
        return self.server.load_account(public_key)

    def account_exists(self, public_key: str) -> bool:
        try:
            self.server.load_account(public_key)
            return True
        except Exception:
            return False

    def balance_xlm(self, public_key: str) -> float:
        account = self.server.accounts().account_id(public_key).call()
        for balance in account["balances"]:
            if balance["asset_type"] == "native":
                return float(balance["balance"])
        return 0.0

    def data_value(self, public_key: str, key: str) -> bytes | None:
        """Read a manage-data entry (used to anchor deliverable hashes)."""
        import base64

        account = self.server.accounts().account_id(public_key).call()
        raw = account.get("data", {}).get(key)
        return base64.b64decode(raw) if raw is not None else None

    # -- transactions -----------------------------------------------------

    def submit(self, transaction) -> SubmittedTx:
        response = self.server.submit_transaction(transaction)
        return SubmittedTx(hash=response["hash"], ledger=response["ledger"])


def new_keypair() -> Keypair:
    return Keypair.random()
