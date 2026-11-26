"""Live-test helpers for the EIP-712 gate: a primary sale needs a deed signed by Issuer and
Compliance, a primary buy needs the buyer's PurchaseAck. `call` is each test module's own
`_call(method, path, body=None, token=None) -> (status, json)`."""

from __future__ import annotations


def sign_deed(call, asset_id: int, issuer_token: str, compliance_token: str) -> dict:
    status, res = call("POST", f"/assets/{asset_id}/documents/deed", None, issuer_token)
    assert status == 200, res
    cid = res["document"]["cid"]
    status, body = call("POST", f"/assets/{asset_id}/documents/{cid}/sign", {"purpose": "issuer_attest"}, issuer_token)
    assert status == 200, body
    status, body = call(
        "POST", f"/assets/{asset_id}/documents/{cid}/sign", {"purpose": "compliance_review"}, compliance_token
    )
    assert status == 200, body
    assert body["signatures"]["complete"], body
    return res["document"]


def ack(call, asset_id: int, amount: str, token: str) -> dict:
    status, body = call("POST", f"/sales/{asset_id}/ack", {"amount": str(amount)}, token)
    assert status == 200, body
    return body


def ack_and_buy(call, asset_id: int, body: dict, token: str):
    """PurchaseAck for body['amount'], then POST /sales/{id}/buy with the same body."""
    status, res = call("POST", f"/sales/{asset_id}/ack", {"amount": str(body["amount"])}, token)
    if status != 200:
        return status, res
    return call("POST", f"/sales/{asset_id}/buy", body, token)
