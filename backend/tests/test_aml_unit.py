"""AML detector, unit part (no chain): event join, rules, Isolation Forest, API queue."""

from __future__ import annotations

import json
from unittest.mock import patch
import os
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.db import AmlAlert, Base, RealEstate, User, get_db
from app.services.aml.constants import FEATURE_NAMES, USDC_UNIT
from app.services.aml.eval import evaluate
from app.services.aml.features import features_for, vector_row, zscores
from app.services.aml.generator import VALUATION, featurize, generate
from app.services.aml.report import compute_report_hash
from app.services.aml.rules import apply_rules
from app.services.aml.trades import Trade, events_to_trades
from app.services.auth import get_current_user

TOKEN = 10**18


def _ev(**kw):
    defaults = dict(
        id=kw.get("id", 0),
        block_number=kw.get("block_number", 1),
        block_timestamp=kw.get("block_timestamp", 1_700_000_000),
        tx_hash=kw.get("tx_hash", "0x" + "11" * 32),
        log_index=kw.get("log_index", 0),
        event_name=kw.get("event_name", "Transfer"),
        token_address=kw.get("token_address"),
        real_estate_id=kw.get("real_estate_id", 1),
        from_addr=kw.get("from_addr"),
        to_addr=kw.get("to_addr"),
        amount=kw.get("amount"),
        cost=kw.get("cost"),
        price_per_token=kw.get("price_per_token"),
        listing_id=kw.get("listing_id"),
        payload=kw.get("payload", "{}"),
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


class EventJoin(unittest.TestCase):
    def test_market_purchase_joins_listed(self):
        token = "0x" + "ab" * 20
        seller = "0x" + "11" * 20
        buyer = "0x" + "22" * 20
        evs = [
            _ev(
                id=1,
                event_name="Listed",
                listing_id=7,
                from_addr=seller,
                token_address=token,
                amount=str(10 * TOKEN),
                price_per_token=str(80 * USDC_UNIT),
                log_index=0,
                tx_hash="0x" + "aa" * 32,
            ),
            _ev(
                id=2,
                event_name="MarketPurchased",
                listing_id=7,
                to_addr=buyer,
                amount=str(3 * TOKEN),
                cost=str(240 * USDC_UNIT),
                log_index=2,
                tx_hash="0x" + "bb" * 32,
                block_number=2,
            ),
            _ev(
                id=3,
                event_name="Transfer",
                from_addr=seller,
                to_addr=buyer,
                token_address=token,
                amount=str(3 * TOKEN),
                log_index=3,
                tx_hash="0x" + "bb" * 32,
                block_number=2,
            ),
        ]
        trades = events_to_trades(evs)
        self.assertEqual(len(trades), 1)
        tr = trades[0]
        self.assertEqual(tr.kind, "market_buy")
        self.assertEqual(tr.from_addr, seller)
        self.assertEqual(tr.to_addr, buyer)
        self.assertEqual(tr.price_per_token, 80 * USDC_UNIT)
        self.assertEqual(tr.listing_id, 7)
        self.assertEqual(tr.token, token)

    def test_p2p_not_confused_with_settlement_transfer(self):
        token = "0x" + "ab" * 20
        evs = [
            _ev(id=1, event_name="PrimaryPurchased", token_address=token, from_addr="0x1", to_addr="0x2",
                amount=str(TOKEN), cost=str(50 * USDC_UNIT), price_per_token=str(50 * USDC_UNIT), tx_hash="0x" + "cc" * 32),
            _ev(id=2, event_name="Transfer", token_address=token, from_addr="0x1", to_addr="0x2",
                amount=str(TOKEN), tx_hash="0x" + "cc" * 32, log_index=1),
            _ev(id=3, event_name="Transfer", token_address=token, from_addr="0x2", to_addr="0x3",
                amount=str(TOKEN), tx_hash="0x" + "dd" * 32, block_number=4),
        ]
        trades = events_to_trades(evs)
        kinds = [t.kind for t in trades]
        self.assertEqual(kinds, ["primary_buy", "p2p_transfer"])
        self.assertEqual(trades[1].from_addr, "0x2")


class RulesAndFeatures(unittest.TestCase):
    def test_price_deviation_rule(self):
        tr = Trade(
            kind="market_buy",
            tx_hash="0x" + "01" * 32,
            log_index=0,
            block_number=1,
            timestamp=1_700_000_000 + 12 * 3600,
            token="0x" + "aa" * 20,
            real_estate_id=1,
            from_addr="0x" + "11" * 20,
            to_addr="0x" + "22" * 20,
            amount=5 * TOKEN,
            cost=5 * 150 * USDC_UNIT,
            price_per_token=150 * USDC_UNIT,
            valuation_per_token=50 * USDC_UNIT,
            wallet_first_ts=1_600_000_000,
        )
        feat = features_for(tr, [tr])
        self.assertGreaterEqual(feat["price_deviation"], 1.9)
        codes = [f["code"] for f in apply_rules(tr, feat)]
        self.assertIn("price_deviation", codes)

    def test_feature_vector_stable_length(self):
        rows = generate(n_normal=20, n_each=2, seed=1)
        X, y, types, feats, trades = featurize(rows)
        self.assertEqual(len(X[0]), len(FEATURE_NAMES))
        self.assertEqual(vector_row(feats[0]), X[0])
        self.assertTrue(any(y))
        self.assertTrue(any(t == "wash" for t in types))

    def test_zscores_top_deviation(self):
        feat = {n: 0.0 for n in FEATURE_NAMES}
        feat["price_deviation"] = 3.0
        means = {n: 0.0 for n in FEATURE_NAMES}
        stds = {n: 1.0 for n in FEATURE_NAMES}
        top = zscores(feat, means, stds, top_k=3)
        self.assertEqual(top[0]["feature"], "price_deviation")
        self.assertAlmostEqual(top[0]["z"], 3.0)


class ReportHash(unittest.TestCase):
    def test_stable_and_sensitive(self):
        kw = dict(
            tx_hash="0x" + "ab" * 32,
            log_index=3,
            risk_score=81.2,
            rule_codes=["wash", "velocity"],
            features={"price_deviation": 0.1, "cycle2": 1.0},
            model_version="iforest-v1",
            created_at_ts=1_700_000_000,
        )
        a = compute_report_hash(**kw)
        b = compute_report_hash(**kw)
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("0x"))
        self.assertEqual(len(a), 66)
        other = compute_report_hash(**{**kw, "risk_score": 81.3})
        self.assertNotEqual(a, other)


class DetectorEval(unittest.TestCase):
    def test_hybrid_beats_or_matches_recall_on_small_set(self):
        rows = generate(n_normal=500, n_each=40, seed=3)
        X, y, types, feats, trades = featurize(rows)
        # Train into a temp dir so we do not overwrite the committed artifacts mid-suite.
        import app.services.aml.model as model_mod
        import app.services.aml.constants as const_mod

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        orig_dir, orig_model, orig_meta = const_mod.ARTIFACT_DIR, const_mod.MODEL_PATH, const_mod.META_PATH
        from pathlib import Path

        const_mod.ARTIFACT_DIR = Path(tmp.name)
        const_mod.MODEL_PATH = Path(tmp.name) / "iforest.joblib"
        const_mod.META_PATH = Path(tmp.name) / "meta.json"
        model_mod.ARTIFACT_DIR = const_mod.ARTIFACT_DIR
        model_mod.MODEL_PATH = const_mod.MODEL_PATH
        model_mod.META_PATH = const_mod.META_PATH
        model_mod.reload()
        try:
            report = evaluate(X, y, types, feats, trades, retrain=True)
        finally:
            const_mod.ARTIFACT_DIR, const_mod.MODEL_PATH, const_mod.META_PATH = orig_dir, orig_model, orig_meta
            model_mod.ARTIFACT_DIR = orig_dir
            model_mod.MODEL_PATH = orig_model
            model_mod.META_PATH = orig_meta
            model_mod.reload()
        self.assertGreaterEqual(report["hybrid"]["recall"], 0.85)
        self.assertGreaterEqual(report["hybrid"]["f1"], 0.80)
        self.assertGreaterEqual(report["rule_only"]["recall"], 0.70)
        # Every injected type should be caught at least once by the hybrid.
        for name, rec in report["hybrid"]["per_type"].items():
            self.assertGreater(rec["caught"], 0, name)


COMPLIANCE = SimpleNamespace(
    id=3, role_label="compliance", address="0x" + "33" * 20, username="compliance", display_name="Compliance", email=None
)


class ApiQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.engine = create_engine(f"sqlite:///{self.tmp.name}", connect_args={"check_same_thread": False})
        Base.metadata.create_all(self.engine)
        Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        self.Session = Session
        db = Session()
        db.add(User(id=3, username="compliance", display_name="Compliance", role_label="compliance",
                    address="0x" + "33" * 20, password="lab"))
        db.add(RealEstate(id=1, title="Căn hộ demo", subtype="apartment", location="Q1", symbol="CH1", issuer_id=3,
                          token_address="0x" + "aa" * 20, status="tokenized"))
        db.add(
            AmlAlert(
                tx_hash="0x" + "ef" * 32,
                log_index=0,
                kind="market_buy",
                wallet="0x" + "22" * 20,
                counterparty="0x" + "11" * 20,
                real_estate_id=1,
                token_address="0x" + "aa" * 20,
                amount=str(5 * TOKEN),
                cost=str(400 * USDC_UNIT),
                price_per_token=str(80 * USDC_UNIT),
                block_number=10,
                block_timestamp=1_700_000_000,
                risk_score=88.5,
                iforest_score=-0.2,
                rule_flags=json.dumps([{"code": "wash", "label": "rửa tiền", "severity": "high", "detail": "A→B→A"}]),
                feature_vector=json.dumps({"cycle2": 1.0, "price_deviation": 0.1}),
                contributions=json.dumps([{"feature": "cycle2", "value": 1.0, "z": 8.0}]),
                model_version="iforest-v1",
                status="open",
                report_hash="0x" + "cd" * 32,
                created_at=datetime.utcnow(),
            )
        )
        db.commit()
        db.close()

        def _db():
            s = Session()
            try:
                yield s
            finally:
                s.close()

        app.dependency_overrides[get_db] = _db
        app.dependency_overrides[get_current_user] = lambda: COMPLIANCE
        self._dep_patch = patch("app.api.aml.load_deployments", return_value={})
        self._dep_patch.start()
        self.client = TestClient(app)

    def tearDown(self):
        self._dep_patch.stop()
        app.dependency_overrides.clear()
        self.engine.dispose()
        os.unlink(self.tmp.name)

    def test_list_and_detail_and_dismiss_without_chain(self):
        res = self.client.get("/compliance/aml/alerts")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["open"], 1)
        self.assertEqual(body["items"][0]["kind"], "market_buy")
        self.assertEqual(body["items"][0]["rule_flags"][0]["code"], "wash")
        alert_id = body["items"][0]["id"]
        res = self.client.get(f"/compliance/aml/alerts/{alert_id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["symbol"], "CH1")
        # Dismiss: RiskAnchor is not in this test's deployments, so no chain call.
        res = self.client.post(f"/compliance/aml/alerts/{alert_id}/dismiss", json={"note": "Giao dịch lab, bỏ qua"})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["status"], "dismissed")
        self.assertEqual(res.json()["note"], "Giao dịch lab, bỏ qua")
        res = self.client.get("/compliance/aml/alerts?status=open")
        self.assertEqual(res.json()["items"], [])

    def test_investor_forbidden(self):
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
            id=4, role_label="investor", address="0x" + "44" * 20, username="inv", display_name="Inv", email=None
        )
        res = self.client.get("/compliance/aml/alerts")
        self.assertEqual(res.status_code, 403)
