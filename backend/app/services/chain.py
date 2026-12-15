import logging
import json
from functools import lru_cache
from pathlib import Path

from eth_account import Account
from web3 import Web3

try:  # web3 v7
    from web3.middleware import ExtraDataToPOAMiddleware as _POA
except ImportError:  # web3 v6
    from web3.middleware import geth_poa_middleware as _POA

from app.core.config import get_settings

MAX_UINT256 = 2**256 - 1

log = logging.getLogger("rwa.chain")


class ChainError(Exception):
    """A call would revert or reverted. The API maps this to HTTP 400."""


# Custom errors of the lab contracts -> Vietnamese text. The selector stays in the
# message so the frontend (friendlyError) can still match it.
REVERT_MESSAGES: dict[str, str] = {
    "NotVerified(address)": "Ví chưa được KYC / whitelist",
    "AccountFrozen(address)": "Ví đang bị đóng băng",
    "EnforcedPause()": "Token đang tạm dừng",
    "NotCompliance(address)": "Chỉ ví tuân thủ được thực hiện",
    "ForeignCapExceeded(uint256,uint256)": "Vượt trần sở hữu của người nước ngoài đối với tài sản này",
    "MaxHoldersReached(uint256)": "Tài sản đã đủ số người nắm giữ tối đa",
    "TokensLocked(address,uint256)": "Token mua sơ cấp đang trong thời gian khóa, chưa được chuyển",
    "InvalidRule()": "Thông số luật không hợp lệ",
    "SellerFrozen(address)": "Ví bên bán đang bị đóng băng với tài sản này, đợt bán tạm thời không giao dịch được",
    "SellerNotVerified(address)": "Ví bên bán chưa được KYC / whitelist, không thể mở đợt bán",
    "BuyerFrozen(address)": "Ví của bạn đang bị đóng băng với tài sản này",
    "SaleAlreadyOpen()": "Tài sản này đang có đợt bán mở, hãy đóng đợt bán trước khi mở đợt mới",
    # DocumentRegistry (EIP-712 chữ ký hồ sơ)
    "SignatureExpired(uint256)": "Chữ ký EIP-712 đã hết hạn (deadline), hãy ký lại",
    "InvalidPurpose(bytes32)": "Mục đích chữ ký không hợp lệ",
    "EmptyDocumentHash()": "Thiếu mã băm SHA-256 của tài liệu",
    "NotIssuer(address,address)": "Người ký không giữ ISSUER_ROLE của tài sản này",
    "ZeroAmount()": "Số lượng xác nhận mua phải lớn hơn 0",
    "InvalidAccountNonce(address,uint256)": "Nonce chữ ký không khớp (chữ ký cũ hoặc bị phát lại)",
    "ECDSAInvalidSignature()": "Chữ ký ECDSA không hợp lệ",
    "ECDSAInvalidSignatureLength(uint256)": "Chữ ký ECDSA sai độ dài",
    "ECDSAInvalidSignatureS(bytes32)": "Chữ ký ECDSA có s không hợp lệ (malleable)",
    # DividendDistributor (cổ tức Merkle, kiểu pull)
    "EmptyDistribution()": "Tổng cổ tức phải lớn hơn 0",
    "ZeroMerkleRoot()": "Thiếu Merkle root của đợt chia",
    "InvalidSnapshot(uint256)": "Khối snapshot phải là khối đã qua",
    "InvalidDeadline(uint64)": "Hạn nhận cổ tức không hợp lệ (từ 1 giờ đến 10 năm)",
    "UnknownDistribution(uint256)": "Không có đợt chia cổ tức này trên chain",
    "ClaimClosed(uint256,uint64)": "Đã quá hạn nhận cổ tức của đợt này",
    "AlreadyClaimed(uint256,address)": "Ví này đã nhận cổ tức của đợt này rồi",
    "InvalidProof()": "Merkle proof không hợp lệ (sai ví, sai số tiền hoặc sai đợt)",
    "ExceedsDistribution(uint256)": "Số tiền claim vượt quá số còn lại của đợt",
    "ClaimStillOpen(uint256,uint64)": "Đợt chia vẫn đang trong hạn nhận, chưa được thu hồi",
    "AlreadyReclaimed(uint256)": "Phần cổ tức chưa nhận của đợt này đã được thu hồi",
    # Quản trị: AssetGovernor (OZ Governor), TimelockController, AdminMultisig, AssetGovernanceFactory
    "VoterNotVerified(address)": "Ví chưa KYC nên không được đề xuất / bỏ phiếu",
    "VoterFrozen(address)": "Ví đang bị đóng băng với tài sản này nên không được đề xuất / bỏ phiếu",
    "NoVotingPower(address,uint256)": "Ví không giữ token tại khối snapshot của đề xuất nên không có phiếu",
    "IssuerVoteExcluded(address)": "Ví Issuer không được tính phiếu ở đề xuất buyback có xung đột lợi ích",
    "UnknownProposalTemplate(uint8)": "Mẫu đề xuất không hợp lệ",
    "GovernorAlreadyCastVote(address)": "Ví này đã bỏ phiếu cho đề xuất này rồi",
    "GovernorInsufficientProposerVotes(address,uint256,uint256)": "Chưa đủ số token tối thiểu để tạo đề xuất",
    "GovernorUnexpectedProposalState(uint256,uint8,bytes32)": "Đề xuất không ở trạng thái cho phép thao tác này",
    "GovernorNonexistentProposal(uint256)": "Không có đề xuất này trên chain",
    "GovernorInvalidSignature(address)": "Chữ ký bỏ phiếu không hợp lệ (sai người ký hoặc đã dùng rồi)",
    "TimelockUnexpectedOperationState(bytes32,bytes32)": "Thao tác timelock chưa tới hạn, chưa lên lịch hoặc đã thực thi / bị hủy",
    "TimelockInsufficientDelay(uint256,uint256)": "Độ trễ timelock ngắn hơn mức tối thiểu",
    "AccessControlUnauthorizedAccount(address,bytes32)": "Ví không giữ vai trò cần thiết cho thao tác này",
    "NotOwner(address)": "Ví không phải thành viên multisig",
    "BelowThreshold(uint256,uint256,uint256)": "Giao dịch multisig chưa đủ số xác nhận",
    "AlreadyConfirmed(uint256,address)": "Thành viên này đã xác nhận giao dịch multisig rồi",
    "AlreadyExecuted(uint256)": "Giao dịch multisig đã thực thi rồi",
    "InvalidSignature()": "Chữ ký EIP-712 xác nhận multisig không hợp lệ",
    "CallFailed(uint256,bytes)": "Lệnh bên trong giao dịch multisig bị revert",
    "BatchCallFailed(uint256,bytes)": "Một lệnh trong lô multisig bị revert, cả lô bị hủy",
    "NotAnAsset(address)": "Token không do AssetFactory hiện tại tạo, không bật biểu quyết được",
    "NotAssetIssuer(address,address)": "Chỉ issuer của tài sản (hoặc admin) được bật biểu quyết",
    "GovernanceExists(address)": "Tài sản này đã bật biểu quyết",
    "NotRevocableByGuardian(bytes32)": "Guardian không được thu hồi vai trò admin / guardian",
    "NotGovernance(address)": "Chỉ timelock của tài sản (qua biểu quyết) được ghi sổ vận hành",
    # ValuationOracle (thẩm định viên ký EIP-712)
    "BadBatch(uint256,uint256,uint256)": "Số bản thẩm định không đủ (cần ít nhất số thẩm định viên tối thiểu) hoặc thiếu chữ ký",
    "AssetMismatch(uint256)": "Các bản thẩm định trong lô phải cùng một tài sản",
    "InvalidAppraisal(uint256)": "Bản thẩm định có số liệu không hợp lệ (giá, khoảng AI hoặc thời hạn)",
    "Expired(uint256,uint64)": "Bản thẩm định đã hết hạn hiệu lực, thẩm định viên cần ký lại",
    "NotYetIssued(uint256,uint64)": "Bản thẩm định ghi thời điểm ký ở tương lai",
    "ValidityTooLong(uint256)": "Thời hạn hiệu lực dài hơn mức tối đa của oracle",
    "NotAppraiser(address)": "Người ký không phải thẩm định viên đang có quyền (chưa đăng ký, bị đình chỉ, hoặc chữ ký sai tài sản / mạng / số liệu)",
    "LicenseExpired(address,uint64)": "Giấy phép của thẩm định viên đã hết hạn",
    "SignersNotSorted(uint256)": "Một thẩm định viên chỉ được tính một lần trong mỗi lô",
    "NonceAlreadyUsed(address,uint256)": "Bản thẩm định này đã được ghi hoặc đã bị hủy (nonce đã dùng)",
    "StaleAppraisal(uint256,uint64,uint64)": "Bản thẩm định cũ hơn bản đang ghi trên chain, không dùng để quay lui giá được",
    "AppraisalsDisagree(uint256,uint256,uint256)": "Các thẩm định viên lệch nhau quá ngưỡng cho phép",
    "ModelMismatch(uint256)": "Các bản thẩm định trong một lô phải tham chiếu cùng một mô hình AI (model hash)",
    "InvalidParams()": "Thông số oracle hoặc giấy phép không hợp lệ",
    "NoFreshAppraisal(address)": "Tài sản chưa có bản thẩm định còn hạn",
    "AppraisalFlagged(address)": "Bản thẩm định đang bị gắn cờ (lệch khỏi khoảng AI), cần thêm một thẩm định viên độc lập",
    "PriceOutsideBand(address,uint256,uint256,uint256)": "Giá lệch quá xa giá thẩm định",
    # OfferingEscrow (sales v2) and fixed-supply offering assets
    "NotAssetIssuer()": "Chỉ issuer của tài sản (hoặc admin nền tảng) được thao tác đợt chào bán này",
    "NotOfferingAsset()": "Token không phải tài sản chào bán mới (phải tạo bằng createOfferingAsset)",
    "RegistryMismatch()": "Token dùng sổ danh tính khác với escrow chào bán",
    "OfferingAlreadyActive()": "Tài sản đã có một đợt chào bán đang hoạt động",
    "NotWholeTokens()": "Chỉ mua / chào bán theo số token nguyên",
    "BadCaps()": "Soft cap / hard cap / mức mua tối thiểu không hợp lệ",
    "ExceedsMaxSupply()": "Hard cap cộng phần giữ lại vượt tổng cung tối đa của token",
    "NoTierAllowed()": "Phải cho phép ít nhất một bậc KYC mua",
    "FeeTooHigh()": "Phí nền tảng vượt mức tối đa",
    "NoticeTooShort()": "Thời điểm mở bán sớm hơn thời gian thông báo tối thiểu",
    "BadWindow()": "Thời gian mở / đóng đợt chào bán không hợp lệ",
    "ForeignOnlyNeedsFullForeignCap()": "Đợt chỉ dành cho nhà đầu tư nước ngoài cần token cho phép 100% sở hữu nước ngoài",
    "ZeroAddress()": "Địa chỉ ví nhận không được để trống",
    "NotActive()": "Đợt chào bán không ở trạng thái cho phép thao tác này",
    "NotOpen()": "Đợt chào bán chưa mở hoặc đã hết thời gian nhận đăng ký",
    "NotForeignResident(address)": "Đợt này chỉ dành cho nhà đầu tư nước ngoài",
    "TierNotAllowed()": "Bậc KYC của bạn không được mua trong đợt này",
    "TierLimitExceeded()": "Vượt hạn mức mua theo bậc KYC của bạn",
    "BelowMinimum()": "Số token thấp hơn mức mua tối thiểu",
    "SoldOut()": "Đợt chào bán đã bán hết",
    "TooManyInvestors()": "Đợt chào bán đã đủ số nhà đầu tư tối đa",
    "ForeignCapExceeded()": "Vượt hạn mức sở hữu nước ngoài của tài sản",
    "CancelWindowClosed()": "Đã quá hạn hủy đăng ký (chỉ được hủy trước khi đóng đợt 48 giờ)",
    "NothingToRefund()": "Không có khoản nào để hoàn tiền",
    "NotRefundable()": "Đợt chào bán không thất bại / không bị hủy nên chưa hoàn tiền",
    "NotEnded()": "Đợt chào bán chưa kết thúc (chưa tới giờ đóng và chưa bán hết)",
    "NotSucceeded()": "Đợt chào bán chưa thành công nên chưa phân bổ được",
    "AlreadySettled()": "Đợt chào bán đã phân bổ xong",
    "NotHeld()": "Vị thế này không ở trạng thái tạm giữ",
    "RetainedMintFailed()": "Không phát hành được phần token issuer giữ lại",
    "MaxSupplyExceeded(uint256,uint256)": "Vượt tổng cung tối đa của token",
    "OfferingMinterNotSet()": "AssetFactory chưa gắn escrow chào bán",
    "RoleConflict(address,bytes32)": "Một ví không được vừa là admin vừa giữ vai trò nghiệp vụ",
    # OrderSettlement (P2-01 secondary order book DvP)
    "TradingPaused(address)": "Giao dịch sổ lệnh của tài sản này đang tạm dừng",
    "AssetMismatch()": "Hai lệnh mua và bán không cùng một tài sản",
    "InvalidSide()": "Chiều lệnh mua/bán không hợp lệ",
    "SelfTrade()": "Không thể tự khớp lệnh với chính mình",
    "BadAmount()": "Số lượng hoặc giá trị khớp lệnh không hợp lệ",
    "BadPrice()": "Giá lệnh bán phải lớn hơn 0",
    "PriceCrossMismatch(uint256,uint256)": "Giá mua thấp hơn giá bán nên không thể khớp",
    "InvalidOrderSignature(address,address)": "Chữ ký EIP-712 của lệnh không khớp với người đặt lệnh",
    "OrderExpired(bytes32,uint64)": "Lệnh đã hết hạn hiệu lực",
    "InvalidOrderNonce(address,uint256,uint256)": "Nonce của lệnh không khớp với nonce hiện tại (lệnh đã bị vô hiệu hóa)",
    "OrderAlreadyCancelled(bytes32)": "Lệnh này đã bị hủy trước đó",
    "FillExceedsOrder(bytes32,uint256,uint256)": "Số lượng khớp vượt quá khối lượng còn lại của lệnh",
    "OrderPriceOutsideBand(address,uint256,uint256,uint16)": "Giá khớp nằm ngoài biên độ cho phép so với định giá tài sản",
    "OracleValuationExpired(address,uint64)": "Bản định giá oracle dùng để kiểm tra biên độ giá đã hết hạn",
    "OracleValuationFlagged(address)": "Bản định giá oracle đang bị gắn cờ bất thường, chưa thể dùng để khớp lệnh",
    "InsufficientPayment(uint256,uint256)": "Số dư mUSDC của người mua không đủ",
    "InsufficientPaymentAllowance(uint256,uint256)": "Người mua chưa cấp hạn mức mUSDC (approve) đủ cho hợp đồng thanh toán",
    "InsufficientAssetBalance(uint256,uint256)": "Số dư token tài sản của người bán không đủ",
    "InsufficientAssetAllowance(uint256,uint256)": "Người bán chưa cấp hạn mức token (approve) đủ cho hợp đồng thanh toán",
    "NotMaker(address,address)": "Chỉ người tạo lệnh mới được hủy lệnh này",
    "FeeTooHigh(uint256,uint256)": "Phí sàn vượt mức tối đa cho phép",
    "TaxTooHigh(uint256,uint256)": "Thuế TNCN vượt mức tối đa cho phép",
    "PriceBandTooHigh(uint256,uint256)": "Biên độ giá vượt mức tối đa cho phép (10000 bps)",
}
REVERT_SELECTORS: dict[str, str] = {
    "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x"): text for sig, text in REVERT_MESSAGES.items()
}


def revert_detail(signature: str) -> str:
    """Same text an on-chain revert of `signature` would produce, for API pre-checks."""
    selector = "0x" + Web3.keccak(text=signature)[:4].hex().removeprefix("0x")
    return f"{REVERT_MESSAGES[signature]} [{selector}]"


WRAPPER_SELECTORS = {
    "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x") for sig in ("CallFailed(uint256,bytes)", "BatchCallFailed(uint256,bytes)")
}


def friendly_revert(text: str) -> str | None:
    """Vietnamese label for the first known custom error selector found in `text`. A multisig
    wrapper (CallFailed carries the inner revert data) is explained together with the inner error."""
    lower = text.lower()
    hits = sorted((lower.find(sel), sel) for sel in REVERT_SELECTORS if sel in lower)
    if not hits:
        return None
    pos, selector = hits[0]
    label = REVERT_SELECTORS[selector]
    if selector in WRAPPER_SELECTORS:
        hex_tail = lower[pos + len(selector):]
        inner = [(p, s) for p, s in sorted((hex_tail.find(s[2:]), s) for s in REVERT_SELECTORS if s not in WRAPPER_SELECTORS and s[2:] in hex_tail)]
        if inner:
            sel2 = inner[0][1]
            return f"{label}: {REVERT_SELECTORS[sel2]} [{selector}/{sel2}]"
    return f"{label} [{selector}]"


def _revert_text(exc: Exception) -> str:
    message = getattr(exc, "message", None) or str(exc)
    text = str(message).replace("\n", " ").strip()
    data = getattr(exc, "data", None)
    if data is not None and str(data) not in text:
        extra = str(data)
        if len(extra) > 600:  # room for a multisig CallFailed wrapper plus the inner selector
            extra = extra[:600] + "…"
        text = f"{text} ({extra})" if text else extra
    if len(text) > 1200:
        text = text[:1200] + "…"
    return text or "transaction reverted"


def load_deployments() -> dict:
    path = Path(get_settings().deployments_path)
    if not path.exists():
        return {}
    return json.loads(path.read_text())


@lru_cache
def load_abi(name: str) -> list:
    path = Path(get_settings().abi_dir) / f"{name}.json"
    return json.loads(path.read_text())


def rpc_url() -> str:
    s = get_settings()
    return s.chain_rpc_url or s.anvil_rpc_url


@lru_cache(maxsize=4)
def _web3_for(url: str) -> Web3:
    # One provider (one pooled HTTP session) per RPC URL. A new Web3 per call leaked
    # keep-alive connections; Besu caps RPC at 80 active connections and then refuses.
    w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 30}))
    # Besu QBFT puts validators + seals in extraData (>32 bytes); harmless on Anvil.
    w3.middleware_onion.inject(_POA, layer=0)
    return w3


def get_web3() -> Web3:
    url = rpc_url()
    w3 = _web3_for(url)
    if not w3.is_connected():
        raise RuntimeError(f"Cannot connect to chain RPC at {url}")
    return w3


def expected_chain_id(w3: Web3) -> int:
    """CHAIN_ID from env, checked against the node so a tx is never signed for the wrong chain."""
    actual = int(w3.eth.chain_id)
    want = get_settings().chain_id
    if want is not None and int(want) != actual:
        raise ChainError(
            f"Sai mạng: cấu hình CHAIN_ID={want} nhưng RPC {rpc_url()} trả về chainId {actual}. "
            "Kiểm tra biến CHAIN / CHAIN_RPC_URL rồi chạy lại demo-up."
        )
    return actual


def fee_fields(w3: Web3) -> dict:
    """Gas price fields for this chain.

    - Besu QBFT lab (zeroBaseFee, --min-gas-price=0): base fee 0 -> free EIP-1559 tx.
    - Anvil: EIP-1559 with a small tip, as before.
    - A chain without London (no baseFeePerGas): legacy gasPrice.
    """
    base_fee = w3.eth.get_block("latest").get("baseFeePerGas")
    if base_fee is None:
        return {"gasPrice": int(w3.eth.gas_price)}
    if int(base_fee) == 0:
        return {"maxFeePerGas": 0, "maxPriorityFeePerGas": 0}
    return {"maxFeePerGas": w3.to_wei(2, "gwei"), "maxPriorityFeePerGas": w3.to_wei(1, "gwei")}


def private_key_for_role(role: str) -> str:
    s = get_settings()
    mapping = {
        "admin": s.admin_private_key,
        "issuer": s.issuer_private_key,
        "compliance": s.compliance_private_key,
    }
    if role not in mapping:
        raise ValueError(f"No signing key for role={role}")
    return mapping[role]


def extra_lab_keys() -> list[str]:
    """Lab wallets #5..#9 handed out to self-registered investors (EXTRA_LAB_KEYS, comma separated)."""
    return [k.strip() for k in get_settings().extra_lab_keys.split(",") if k.strip()]


def extra_lab_addresses() -> list[str]:
    return [Account.from_key(k).address for k in extra_lab_keys()]


def operator_keys() -> list[str]:
    """The only keys the backend holds outside the lab fallback: admin, issuer, compliance."""
    s = get_settings()
    return [k for k in (s.admin_private_key, s.issuer_private_key, s.compliance_private_key) if k]


def custodial_lab_keys() -> list[str]:
    """Public lab investor keys the backend may sign with, only with LAB_MODE + LAB_CUSTODIAL_SIGNING."""
    s = get_settings()
    if not (s.lab_mode and s.lab_custodial_signing):
        return []
    return [k for k in (s.investor_a_private_key, s.investor_b_private_key, *extra_lab_keys()) if k]


def key_for_address(address: str) -> str | None:
    target = Web3.to_checksum_address(address)
    for pk in [*operator_keys(), *custodial_lab_keys()]:
        if Account.from_key(pk).address == target:
            return pk
    return None


def contract(name: str, address: str | None = None):
    w3 = get_web3()
    deps = load_deployments()
    addr = address or deps.get(name)
    if not addr:
        raise RuntimeError(f"Missing deployment address for {name}")
    return w3.eth.contract(address=Web3.to_checksum_address(addr), abi=load_abi(name))


def asset_token(address: str):
    w3 = get_web3()
    return w3.eth.contract(address=Web3.to_checksum_address(address), abi=load_abi("AssetToken"))


def send_signed_tx(
    *,
    private_key: str,
    role_label: str,
    user_id: int | None,
    action: str,
    contract_name: str,
    fn,
    db,
    note: str | None = None,
) -> str:
    """Sign & send a contract function call; append audit_signs row."""

    w3 = get_web3()
    acct = Account.from_key(private_key)
    base = {
        "from": acct.address,
        # "pending": Besu mines every ~2 s, so count txs still in the pool too.
        "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
        "chainId": expected_chain_id(w3),
        **fee_fields(w3),
    }
    try:
        estimated = fn.estimate_gas(base)
    except Exception as exc:
        text = _revert_text(exc)
        raise ChainError(friendly_revert(text) or f"Transaction would revert: {text}") from exc
    gas = max(int(estimated * 1.3) + 50_000, 1_500_000)
    tx = fn.build_transaction({**base, "gas": gas})

    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    tx_hash = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120, poll_latency=0.25)
    if receipt.status != 1:
        raise ChainError(f"Transaction reverted: {tx_hash.hex()}")

    hex_hash = tx_hash.hex() if hasattr(tx_hash, "hex") else w3.to_hex(tx_hash)
    if not hex_hash.startswith("0x"):
        hex_hash = f"0x{hex_hash}"
    record_tx(db, receipt=receipt, tx_hash=hex_hash, role_label=role_label, user_id=user_id, action=action,
              contract_name=contract_name, fn=fn, note=note)
    return hex_hash


def record_tx(db, *, receipt, tx_hash: str, role_label: str, user_id: int | None, action: str, contract_name: str,
              fn=None, note: str | None = None) -> None:
    """audit_signs row + AML hook for a mined transaction (sent by the backend or by a wallet)."""
    from app.models.db import AuditSign

    hex_hash = tx_hash
    db.add(
        AuditSign(
            user_id=user_id,
            role_label=role_label,
            action=action,
            contract=contract_name,
            tx_hash=hex_hash,
            payload=str(getattr(fn, "args", "")) + (f" | {note}" if note else ""),
        )
    )
    db.commit()
    try:
        from app.services.aml.pipeline import on_new_transaction

        on_new_transaction(db, receipt=receipt)
    except Exception:  # noqa: BLE001
        log.exception("AML post-tx hook failed")


def send_role_tx(
    role: str, user_id: int | None, action: str, contract_name: str, fn, db, note: str | None = None
) -> str:
    return send_signed_tx(
        private_key=private_key_for_role(role),
        role_label=role,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=fn,
        db=db,
        note=note,
    )


def ensure_allowance(
    *,
    token,
    owner: str,
    spender: str,
    amount: int,
    role_label: str,
    user_id: int | None,
    action: str,
    contract_name: str,
    db,
) -> str | None:
    """Approve MAX if `owner` has not already allowed `spender` to pull `amount`."""
    owner_cs = Web3.to_checksum_address(owner)
    spender_cs = Web3.to_checksum_address(spender)
    current = token.functions.allowance(owner_cs, spender_cs).call()
    if current >= amount:
        return None
    return send_address_tx(
        address=owner_cs,
        role_label=role_label,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=token.functions.approve(spender_cs, MAX_UINT256),
        db=db,
    )


def send_address_tx(
    address: str,
    role_label: str,
    user_id: int | None,
    action: str,
    contract_name: str,
    fn,
    db,
    wallet_action: tuple[str, dict] | None = None,
) -> str:
    """Send `fn` from `address`.

    Operator wallets (admin / issuer / compliance, and lab investor wallets with
    LAB_CUSTODIAL_SIGNING) are signed here. Any other wallet signs in the browser: a matching
    transaction submitted with X-Wallet-Tx is verified and recorded, otherwise this raises
    WalletActionRequired with the unsigned transaction (and stores `wallet_action` = (finalizer
    kind, context) so POST /wallet/actions/{id}/confirm can finish the request later)."""
    from app.services import wallet

    pk = key_for_address(address)
    if pk:
        return send_signed_tx(
            private_key=pk,
            role_label=role_label,
            user_id=user_id,
            action=action,
            contract_name=contract_name,
            fn=fn,
            db=db,
        )
    sender = Web3.to_checksum_address(address)
    found = wallet.verify_submitted(
        db, sender=sender, to=fn.address, data=fn._encode_transaction_data(), candidates=wallet.submitted_tx_hashes()
    )
    if found:
        tx_hash, receipt = found
        record_tx(db, receipt=receipt, tx_hash=tx_hash, role_label=role_label, user_id=user_id, action=action,
                  contract_name=contract_name, fn=fn, note="wallet")
        return tx_hash
    wallet.require_tx(db, fn=fn, sender=sender, action=action, contract_name=contract_name, user_id=user_id,
                      wallet_action=wallet_action)
    raise AssertionError("unreachable")


GAS_TOP_UP_WEI = 10**17  # 0.1 ETH


def top_up_gas(address: str) -> str | None:
    """Lab only: send 0.1 ETH from the admin wallet to a browser-wallet investor below 0.05 ETH, so
    they can pay gas on Anvil. Besu QBFT here has zero base fee, so nothing is needed there."""
    s = get_settings()
    if not s.lab_mode:
        return None
    w3 = get_web3()
    target = Web3.to_checksum_address(address)
    fees = fee_fields(w3)
    if fees.get("maxFeePerGas") == 0 or w3.eth.get_balance(target) >= GAS_TOP_UP_WEI // 2:
        return None
    acct = Account.from_key(s.admin_private_key)
    tx = {
        "from": acct.address,
        "to": target,
        "value": GAS_TOP_UP_WEI,
        "gas": 21_000,
        "nonce": w3.eth.get_transaction_count(acct.address, "pending"),
        "chainId": expected_chain_id(w3),
        **fees,
    }
    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    h = w3.eth.send_raw_transaction(raw)
    w3.eth.wait_for_transaction_receipt(h, timeout=120, poll_latency=0.25)
    return w3.to_hex(h)


def relay_tx(role_label: str, user_id: int | None, action: str, contract_name: str, fn, db) -> str:
    """Relay a call whose authority is an EIP-712 signature checked on-chain (DocumentRegistry):
    the admin wallet only pays gas, it cannot forge the signer."""
    return send_signed_tx(
        private_key=get_settings().admin_private_key,
        role_label=role_label,
        user_id=user_id,
        action=action,
        contract_name=contract_name,
        fn=fn,
        db=db,
        note="relayed",
    )
