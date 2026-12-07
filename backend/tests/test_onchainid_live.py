"""ONCHAINID claims against a real chain (skips unless deployments with ClaimIdentityRegistry are reachable).

Run against a throwaway Anvil: deploy with contracts/script/Deploy.s.sol, then
DEPLOYMENTS_PATH=<json> CHAIN_RPC_URL=<rpc> pytest tests/test_onchainid_live.py"""

from __future__ import annotations

import os
import tempfile
import unittest

from eth_account import Account
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.db import Base
from app.services import onchainid


class LiveOnchainId(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from app.services.chain import get_web3

            get_web3().eth.block_number
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"chain not reachable: {exc}")
        if not onchainid.available():
            raise unittest.SkipTest("ONCHAINID not deployed")
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        engine = create_engine(f"sqlite:///{cls.tmp.name}")
        Base.metadata.create_all(engine)
        cls.db = sessionmaker(bind=engine)()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        os.unlink(cls.tmp.name)

    def test_issue_update_revoke_reissue(self):
        wallet = Account.create().address
        out = onchainid.issue_claims(self.db, wallet=wallet, tier=2, country=704, actor_id=None)
        self.assertTrue(out["identity"])
        st = onchainid.status(wallet)
        self.assertEqual((st["verified"], st["tier"], st["country"], st["foreign"]), (True, 2, 704, False))

        onchainid.update_residency(self.db, wallet=wallet, country=410, actor_id=None)
        st = onchainid.status(wallet)
        self.assertEqual((st["country"], st["foreign"]), (410, True))

        self.assertEqual(len(onchainid.revoke_claims(self.db, wallet=wallet, actor_id=None)), 3)
        self.assertFalse(onchainid.status(wallet)["verified"])

        again = onchainid.issue_claims(self.db, wallet=wallet, tier=1, country=704, actor_id=None, valid_days=400)
        self.assertEqual(again["identity"], out["identity"], "the same ONCHAINID is reused")
        st = onchainid.status(wallet)
        self.assertEqual((st["verified"], st["tier"]), (True, 1))


if __name__ == "__main__":
    unittest.main()
