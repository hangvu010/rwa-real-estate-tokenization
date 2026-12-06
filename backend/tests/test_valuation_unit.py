"""Offline valuation model + EIP-712 Appraisal encoding (no lab needed)."""

from __future__ import annotations

import hashlib
import json
import math
import unittest
from pathlib import Path

from eth_account import Account
from web3 import Web3

from app.services.valuation import features as F
from app.services.valuation import oracle as O
from app.services.valuation.model import DEFAULT_ARTIFACT, ValuationModel

ROOT = Path(__file__).resolve().parents[2]
APT_Q7 = {"property_type": "apartment", "province": "Hồ Chí Minh", "district": "Quận 7", "area_m2": 75, "bedrooms": 2, "legal_status": "so_do_hong"}


class ModelArtifact(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = ValuationModel()

    def test_hash_is_sha256_of_artifact_file(self):
        self.assertEqual(self.m.model_hash, "0x" + hashlib.sha256(DEFAULT_ARTIFACT.read_bytes()).hexdigest())
        metrics = json.loads((ROOT / "docs" / "valuation-metrics.json").read_text())
        self.assertEqual(metrics["model_hash"], self.m.model_hash, "docs/valuation-metrics.json is from another training run")

    def test_provenance_is_real_public_data_not_synthetic(self):
        d = self.m.art["data"]
        self.assertFalse(d["synthetic"])
        self.assertEqual(d["source"], "https://huggingface.co/datasets/tinixai/vietnam-real-estates")
        self.assertEqual(len(d["revision"]), 40)
        self.assertEqual(d["license"], "CC BY-NC 4.0")
        self.assertIn("asking", d["kind"])

    def test_held_out_metrics_and_conformal_coverage(self):
        t = self.m.art["metrics"]["test"]
        self.assertGreater(t["n"], 10_000)
        self.assertLess(t["mape"], 0.40)
        self.assertGreater(t["r2_log"], 0.75)
        self.assertAlmostEqual(t["coverage_80"], 0.80, delta=0.03)
        self.assertAlmostEqual(t["coverage_90"], 0.90, delta=0.03)
        metrics = json.loads((ROOT / "docs" / "valuation-metrics.json").read_text())["metrics"]
        # the deployed ridge must beat the naive district price-per-m² baseline
        self.assertLess(t["mape"], metrics["baseline_district_ppm2"]["test"]["mape"])

    def test_feature_order_matches_code(self):
        self.assertEqual(F.feature_names(self.m.spec), self.m.art["feature_names"])
        self.assertEqual(len(self.m.coef), len(self.m.names))


class Prediction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = ValuationModel()

    def test_point_inside_interval(self):
        r = self.m.predict(APT_Q7)
        self.assertLess(r["low90_vnd"], r["low_vnd"])
        self.assertLess(r["low_vnd"], r["estimate_vnd"])
        self.assertLess(r["estimate_vnd"], r["high_vnd"])
        self.assertLess(r["high_vnd"], r["high90_vnd"])
        self.assertEqual(r["model_hash"], self.m.model_hash)

    def test_contributions_add_up_exactly_in_log_space(self):
        r = self.m.predict(APT_Q7)
        total = sum(c["log_contribution"] for c in r["contributions"])
        self.assertAlmostEqual(math.log(r["estimate_vnd"] / r["baseline_vnd"]), total, places=4)
        labels = [c["factor"] for c in r["contributions"]]
        self.assertEqual(len(labels), len(set(labels)))
        self.assertIn("district", labels)

    def test_bigger_area_costs_more(self):
        for ptype in F.PROPERTY_TYPES:
            small = self.m.predict(APT_Q7 | {"property_type": ptype, "area_m2": 50})["estimate_vnd"]
            big = self.m.predict(APT_Q7 | {"property_type": ptype, "area_m2": 120})["estimate_vnd"]
            self.assertGreater(big, small, ptype)

    def test_numbered_hcm_district_accepts_both_spellings(self):
        a = self.m.predict(APT_Q7)["estimate_vnd"]
        b = self.m.predict(APT_Q7 | {"district": "7"})["estimate_vnd"]
        self.assertEqual(a, b)

    def test_input_validation(self):
        bad = [
            APT_Q7 | {"property_type": "castle"},
            APT_Q7 | {"province": "Đà Nẵng"},
            APT_Q7 | {"district": "Quận 99"},
            APT_Q7 | {"area_m2": 3},
            APT_Q7 | {"area_m2": 50_000},
            APT_Q7 | {"legal_status": "unknown"},
            APT_Q7 | {"floors": "abc"},
        ]
        for inp in bad:
            with self.assertRaises(F.InputError, msg=str(inp)):
                self.m.predict(inp)

    def test_missing_optional_numbers_are_allowed(self):
        r = self.m.predict({"property_type": "land", "province": "Hà Nội", "district": "Đông Anh", "area_m2": 100})
        self.assertGreater(r["estimate_vnd"], 0)


class TextRules(unittest.TestCase):
    def test_legal_status_keywords(self):
        self.assertEqual(F.legal_from_text("Nhà đẹp, sổ đỏ chính chủ"), "so_do_hong")
        self.assertEqual(F.legal_from_text("Căn hộ HĐMB, đang chờ sổ"), "chua_so")
        self.assertEqual(F.legal_from_text("Sổ hồng nhưng mua bán vi bằng"), "chua_so")  # pending wins
        self.assertEqual(F.legal_from_text("Liên hệ xem nhà"), "khong_ro")

    def test_location_keywords(self):
        self.assertEqual(F.location_from_text("Nhà MẶT PHỐ kinh doanh"), "mat_tien")
        self.assertEqual(F.location_from_text("Nhà trong ngõ 3 gác"), "hem_ngo")
        self.assertEqual(F.location_from_text("Căn hộ tầng 12"), "khong_ro")


class AppraisalTypedData(unittest.TestCase):
    MSG = {
        "asset": Web3.to_checksum_address("0x" + "11" * 20),
        "valueUSDC": 215_000_000_000,
        "aiEstimateUSDC": 210_000_000_000,
        "aiLowUSDC": 130_000_000_000,
        "aiHighUSDC": 340_000_000_000,
        "modelHash": "0x" + "ab" * 32,
        "reportHash": "0x" + "cd" * 32,
        "reportCid": "bafkreiexample",
        "issuedAt": 1_800_000_000,
        "validUntil": 1_807_776_000,
        "nonce": 42,
    }
    ORACLE = Web3.to_checksum_address("0x" + "22" * 20)

    def test_digest_matches_manual_eip712_encoding(self):
        td = O.typed_data(self.MSG, self.ORACLE, chain_id=31337)
        k = Web3.keccak
        enc = Web3().codec.encode
        domain = k(enc(["bytes32", "bytes32", "bytes32", "uint256", "address"], [
            k(text="EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"),
            k(text="ValuationOracle"), k(text="1"), 31337, self.ORACLE]))
        typehash = k(text="Appraisal(address asset,uint256 valueUSDC,uint256 aiEstimateUSDC,uint256 aiLowUSDC,uint256 aiHighUSDC,bytes32 modelHash,bytes32 reportHash,string reportCid,uint64 issuedAt,uint64 validUntil,uint256 nonce)")
        m = self.MSG
        struct = k(enc(
            ["bytes32", "address", "uint256", "uint256", "uint256", "uint256", "bytes32", "bytes32", "bytes32", "uint64", "uint64", "uint256"],
            [typehash, m["asset"], m["valueUSDC"], m["aiEstimateUSDC"], m["aiLowUSDC"], m["aiHighUSDC"], bytes.fromhex(m["modelHash"][2:]),
             bytes.fromhex(m["reportHash"][2:]), k(text=m["reportCid"]), m["issuedAt"], m["validUntil"], m["nonce"]],
        ))
        expected = "0x" + k(b"\x19\x01" + domain + struct).hex().removeprefix("0x")
        self.assertEqual(O.digest(td), expected)

    def test_sign_recover_and_domain_binding(self):
        acct = Account.create()
        td = O.typed_data(self.MSG, self.ORACLE, chain_id=31337)
        sig = O.sign(td, acct.key.hex())
        self.assertEqual(O.recover(td, sig), acct.address)
        other_chain = O.typed_data(self.MSG, self.ORACLE, chain_id=2026)
        self.assertNotEqual(O.recover(other_chain, sig), acct.address)
        tampered = O.typed_data(self.MSG | {"valueUSDC": self.MSG["valueUSDC"] + 1}, self.ORACLE, chain_id=31337)
        self.assertNotEqual(O.recover(tampered, sig), acct.address)

    def test_wallet_json_uses_decimal_strings(self):
        js = O.typed_data_json(O.typed_data(self.MSG, self.ORACLE, chain_id=31337))
        self.assertEqual(js["message"]["valueUSDC"], "215000000000")
        self.assertEqual(js["message"]["nonce"], "42")
        self.assertEqual(js["message"]["asset"], self.MSG["asset"])
        json.dumps(js)

    def test_lab_appraisers_are_the_deployed_addresses(self):
        addrs = [a.address for a in O.lab_appraisers()]
        self.assertEqual(addrs[:2], ["0xFABB0ac9d68B0B445fB7357272Ff202C5651694a", "0x1CBd3b2770909D4e10f157cABC84C7264073C9Ec"])
        src = (ROOT / "contracts" / "script" / "DeployValuationOracle.s.sol").read_text()
        for a in addrs[:2]:
            self.assertIn(a, src)

    def test_vnd_to_usdc(self):
        from app.core.config import get_settings

        rate = get_settings().valuation_vnd_per_usdc
        self.assertEqual(O.vnd_to_usdc_raw(rate * 1000), 1000 * 10**6)


if __name__ == "__main__":
    unittest.main()
