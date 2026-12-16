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
from app.core.i18n import tr

MAX_UINT256 = 2**256 - 1

log = logging.getLogger("rwa.chain")


class ChainError(Exception):
    """A call would revert or reverted. The API maps this to HTTP 400."""


# Custom contract errors -> plain-language (vi, en) pairs. Selectors are matched
# internally by `friendly_revert` and omitted from user-facing text.
REVERT_MESSAGES: dict[str, tuple[str, str]] = {
    "NotVerified(address)": (
        "Tài khoản ví của bạn chưa được xác minh KYC.",
        "Your wallet has not been KYC verified yet.",
    ),
    "AccountFrozen(address)": (
        "Tài khoản ví này đang bị tạm khóa.",
        "This wallet account is currently frozen.",
    ),
    "EnforcedPause()": (
        "Giao dịch token này hiện đang tạm dừng.",
        "Trading for this token is currently paused.",
    ),
    "NotCompliance(address)": (
        "Chỉ bộ phận tuân thủ mới được phép thực hiện thao tác này.",
        "Only compliance staff can perform this action.",
    ),
    "ForeignCapExceeded(uint256,uint256)": (
        "Vượt hạn mức sở hữu của nhà đầu tư nước ngoài đối với tài sản này.",
        "This exceeds the foreign ownership limit for this property.",
    ),
    "MaxHoldersReached(uint256)": (
        "Tài sản này đã đạt số lượng nhà đầu tư tối đa cho phép.",
        "This property has reached its maximum number of investors.",
    ),
    "TokensLocked(address,uint256)": (
        "Token mua sơ cấp đang trong thời gian khóa chuyển nhượng, chưa thể giao dịch.",
        "Primary-offering tokens are still in their lock-up period and cannot be transferred yet.",
    ),
    "InvalidRule()": (
        "Thông số quy định tuân thủ không hợp lệ.",
        "The compliance rule settings are invalid.",
    ),
    "SellerFrozen(address)": (
        "Tài khoản bên bán đang bị tạm khóa đối với tài sản này nên đợt bán tạm thời không thể giao dịch.",
        "The seller's account is frozen for this property, so this sale is temporarily unavailable.",
    ),
    "SellerNotVerified(address)": (
        "Tài khoản bên bán chưa được xác minh KYC nên không thể mở đợt bán.",
        "The seller's account is not KYC verified and cannot open a sale.",
    ),
    "BuyerFrozen(address)": (
        "Tài khoản của bạn đang bị tạm khóa đối với tài sản này.",
        "Your account is currently frozen for this property.",
    ),
    "SaleAlreadyOpen()": (
        "Tài sản này đang có đợt bán mở. Vui lòng đóng đợt bán hiện tại trước khi mở đợt mới.",
        "This property already has an open sale. Please close the current sale before opening a new one.",
    ),
    # Document signing (Digital Signature)
    "SignatureExpired(uint256)": (
        "Chữ ký xác nhận số đã hết hạn. Vui lòng ký lại.",
        "The digital signature has expired. Please sign again.",
    ),
    "InvalidPurpose(bytes32)": (
        "Mục đích ký xác nhận không hợp lệ.",
        "The signature purpose is invalid.",
    ),
    "EmptyDocumentHash()": (
        "Thiếu mã xác thực của tài liệu.",
        "The document verification hash is missing.",
    ),
    "NotIssuer(address,address)": (
        "Người ký không phải đơn vị phát hành của tài sản này.",
        "The signer is not the issuer of this property.",
    ),
    "ZeroAmount()": (
        "Số lượng xác nhận mua phải lớn hơn 0.",
        "The purchase confirmation amount must be greater than 0.",
    ),
    "InvalidAccountNonce(address,uint256)": (
        "Chữ ký đã cũ hoặc đã được sử dụng. Vui lòng ký lại.",
        "This signature is outdated or already used. Please sign again.",
    ),
    "ECDSAInvalidSignature()": (
        "Chữ ký xác nhận số không hợp lệ.",
        "The digital signature is invalid.",
    ),
    "ECDSAInvalidSignatureLength(uint256)": (
        "Chữ ký xác nhận số không đúng định dạng.",
        "The digital signature format is invalid.",
    ),
    "ECDSAInvalidSignatureS(bytes32)": (
        "Chữ ký xác nhận số không hợp lệ. Vui lòng ký lại.",
        "The digital signature is invalid. Please sign again.",
    ),
    # Verified Distribution (dividends)
    "EmptyDistribution()": (
        "Tổng số tiền chia lợi nhuận phải lớn hơn 0.",
        "Total dividend payout must be greater than 0.",
    ),
    "ZeroMerkleRoot()": (
        "Thiếu dữ liệu bảng phân bổ xác thực cho đợt chia lợi nhuận.",
        "Missing verified distribution summary for this dividend payout.",
    ),
    "InvalidSnapshot(uint256)": (
        "Thời điểm chốt danh sách nhà đầu tư không hợp lệ.",
        "The investor record snapshot time is invalid.",
    ),
    "InvalidDeadline(uint64)": (
        "Thời hạn nhận lợi nhuận không hợp lệ (cần từ 1 giờ đến 10 năm).",
        "The dividend claim deadline is invalid (must be between 1 hour and 10 years).",
    ),
    "UnknownDistribution(uint256)": (
        "Không tìm thấy đợt chia lợi nhuận này.",
        "This dividend distribution could not be found.",
    ),
    "ClaimClosed(uint256,uint64)": (
        "Đã quá thời hạn nhận lợi nhuận của đợt này.",
        "The claim window for this dividend payout has closed.",
    ),
    "AlreadyClaimed(uint256,address)": (
        "Ví này đã nhận lợi nhuận của đợt này rồi.",
        "This wallet has already claimed this dividend payout.",
    ),
    "InvalidProof()": (
        "Thông tin đối chiếu bảng phân bổ xác thực không khớp (sai ví, số tiền hoặc đợt chi trả).",
        "Your verified distribution record does not match (wallet, amount, or payout period).",
    ),
    "ExceedsDistribution(uint256)": (
        "Số tiền yêu cầu nhận vượt quá số dư còn lại của đợt chi trả.",
        "The claim amount exceeds the remaining payout balance.",
    ),
    "ClaimStillOpen(uint256,uint64)": (
        "Đợt chia lợi nhuận vẫn đang trong hạn nhận nên chưa thể thu hồi.",
        "The dividend claim window is still open and unclaimed funds cannot be reclaimed yet.",
    ),
    "AlreadyReclaimed(uint256)": (
        "Phần lợi nhuận chưa nhận của đợt này đã được thu hồi trước đó.",
        "Unclaimed funds for this dividend payout have already been reclaimed.",
    ),
    # Governance & Approvals
    "VoterNotVerified(address)": (
        "Ví chưa được xác minh KYC nên không thể tạo đề xuất hoặc bỏ phiếu.",
        "Your wallet must be KYC verified to create proposals or vote.",
    ),
    "VoterFrozen(address)": (
        "Tài khoản của bạn đang bị tạm khóa đối với tài sản này nên không thể tạo đề xuất hoặc bỏ phiếu.",
        "Your account is frozen for this property and cannot propose or vote.",
    ),
    "NoVotingPower(address,uint256)": (
        "Ví của bạn không nắm giữ token tại thời điểm chốt danh sách biểu quyết.",
        "Your wallet held no tokens at the voting record date.",
    ),
    "IssuerVoteExcluded(address)": (
        "Đơn vị phát hành không được bỏ phiếu cho đề xuất mua lại có xung đột lợi ích.",
        "The issuer cannot vote on a buyback proposal due to conflict of interest.",
    ),
    "UnknownProposalTemplate(uint8)": (
        "Loại đề xuất biểu quyết không hợp lệ.",
        "Invalid governance proposal type.",
    ),
    "GovernorAlreadyCastVote(address)": (
        "Ví của bạn đã bỏ phiếu cho đề xuất này rồi.",
        "Your wallet has already voted on this proposal.",
    ),
    "GovernorInsufficientProposerVotes(address,uint256,uint256)": (
        "Bạn chưa nắm giữ đủ số token tối thiểu để tạo đề xuất.",
        "You do not hold enough tokens to submit a proposal.",
    ),
    "GovernorUnexpectedProposalState(uint256,uint8,bytes32)": (
        "Đề xuất không ở trạng thái cho phép thực hiện thao tác này.",
        "This proposal is not in a valid state for this action.",
    ),
    "GovernorNonexistentProposal(uint256)": (
        "Không tìm thấy đề xuất biểu quyết này.",
        "This governance proposal could not be found.",
    ),
    "GovernorInvalidSignature(address)": (
        "Chữ ký bỏ phiếu không hợp lệ hoặc đã được sử dụng.",
        "The voting signature is invalid or has already been used.",
    ),
    "TimelockUnexpectedOperationState(bytes32,bytes32)": (
        "Yêu cầu chờ thực thi chưa tới hạn, chưa được lên lịch, hoặc đã xử lý trước đó.",
        "This scheduled action is not ready yet, not queued, or has already been processed.",
    ),
    "TimelockInsufficientDelay(uint256,uint256)": (
        "Thời gian chờ thực thi ngắn hơn mức tối thiểu cho phép.",
        "The scheduled waiting period is shorter than the required minimum.",
    ),
    "AccessControlUnauthorizedAccount(address,bytes32)": (
        "Tài khoản của bạn không có quyền thực hiện thao tác này.",
        "Your account does not have permission to perform this action.",
    ),
    "NotOwner(address)": (
        "Tài khoản của bạn không nằm trong ban phê duyệt quản trị.",
        "Your account is not an authorized governance approver.",
    ),
    "BelowThreshold(uint256,uint256,uint256)": (
        "Yêu cầu quản trị chưa đủ số lượt đồng thuận cần thiết.",
        "This administrative request does not have enough approvals yet.",
    ),
    "AlreadyConfirmed(uint256,address)": (
        "Bạn đã xác nhận yêu cầu quản trị này trước đó.",
        "You have already approved this administrative request.",
    ),
    "AlreadyExecuted(uint256)": (
        "Yêu cầu quản trị này đã được thực thi rồi.",
        "This administrative request has already been executed.",
    ),
    "InvalidSignature()": (
        "Chữ ký xác nhận số không hợp lệ.",
        "The digital approval signature is invalid.",
    ),
    "CallFailed(uint256,bytes)": (
        "Thao tác trong yêu cầu quản trị không thể thực hiện",
        "The administrative action could not be executed",
    ),
    "BatchCallFailed(uint256,bytes)": (
        "Một bước trong yêu cầu quản trị không thành công nên toàn bộ yêu cầu đã bị hủy",
        "One step in the administrative batch failed, so the entire batch was cancelled",
    ),
    "NotAnAsset(address)": (
        "Tài sản này không thuộc hệ thống phát hành hiện tại nên chưa thể bật biểu quyết.",
        "This property is not registered under the current issuance system and cannot enable governance.",
    ),
    "NotAssetIssuer(address,address)": (
        "Chỉ đơn vị phát hành tài sản hoặc quản trị viên mới được bật biểu quyết.",
        "Only the property issuer or platform administrator can enable governance.",
    ),
    "GovernanceExists(address)": (
        "Tài sản này đã bật chức năng biểu quyết rồi.",
        "Governance is already enabled for this property.",
    ),
    "NotRevocableByGuardian(bytes32)": (
        "Vai trò bảo vệ không thể thu hồi quyền của quản trị viên hoặc vai trò bảo vệ khác.",
        "A guardian cannot revoke administrator or guardian permissions.",
    ),
    "NotGovernance(address)": (
        "Chỉ quyết định đã thông qua biểu quyết mới được cập nhật sổ vận hành.",
        "Only an approved governance resolution can update the operations ledger.",
    ),
    # Valuation / Appraisals
    "BadBatch(uint256,uint256,uint256)": (
        "Chưa đủ số bản thẩm định tối thiểu hoặc thiếu chữ ký xác nhận của thẩm định viên.",
        "Not enough appraisal reports or missing appraiser signatures.",
    ),
    "AssetMismatch(uint256)": (
        "Các bản thẩm định trong cùng đợt phải thuộc cùng một tài sản.",
        "All appraisals in a batch must belong to the same property.",
    ),
    "InvalidAppraisal(uint256)": (
        "Bản thẩm định chứa số liệu không hợp lệ (giá trị, khoảng tham chiếu hoặc thời hạn).",
        "The appraisal contains invalid values (valuation, reference range, or validity period).",
    ),
    "Expired(uint256,uint64)": (
        "Bản thẩm định đã hết hạn hiệu lực. Thẩm định viên cần ký lại.",
        "This appraisal has expired. The appraiser needs to sign a new one.",
    ),
    "NotYetIssued(uint256,uint64)": (
        "Thời điểm ký bản thẩm định không hợp lệ (đang ở tương lai).",
        "The appraisal issue timestamp cannot be in the future.",
    ),
    "ValidityTooLong(uint256)": (
        "Thời hạn hiệu lực của bản thẩm định vượt quá mức tối đa cho phép.",
        "The appraisal validity period exceeds the allowed maximum.",
    ),
    "NotAppraiser(address)": (
        "Người ký không phải thẩm định viên hợp lệ hoặc thông tin chữ ký không khớp.",
        "The signer is not an active authorized appraiser or the signature details do not match.",
    ),
    "LicenseExpired(address,uint64)": (
        "Chứng chỉ hành nghề của thẩm định viên đã hết hạn.",
        "The appraiser's license has expired.",
    ),
    "SignersNotSorted(uint256)": (
        "Mỗi thẩm định viên chỉ được tính một lần trong cùng một đợt thẩm định.",
        "Each appraiser can only be counted once per appraisal batch.",
    ),
    "NonceAlreadyUsed(address,uint256)": (
        "Bản thẩm định này đã được ghi nhận hoặc đã bị hủy trước đó.",
        "This appraisal has already been recorded or cancelled.",
    ),
    "StaleAppraisal(uint256,uint64,uint64)": (
        "Bản thẩm định cũ hơn bản đang áp dụng nên không thể ghi đè giá hiện tại.",
        "This appraisal is older than the currently active valuation and cannot overwrite it.",
    ),
    "AppraisalsDisagree(uint256,uint256,uint256)": (
        "Mức định giá giữa các thẩm định viên chênh lệch vượt quá ngưỡng cho phép.",
        "The valuations from the appraisers diverge beyond the allowed threshold.",
    ),
    "ModelMismatch(uint256)": (
        "Các bản thẩm định trong cùng đợt phải sử dụng cùng một phiên bản tham chiếu định giá.",
        "All appraisals in a batch must reference the same valuation benchmark version.",
    ),
    "InvalidParams()": (
        "Thông số định giá hoặc chứng chỉ thẩm định không hợp lệ.",
        "Invalid valuation or license parameters.",
    ),
    "NoFreshAppraisal(address)": (
        "Tài sản này chưa có bản thẩm định còn hiệu lực.",
        "This property does not have an active, up-to-date appraisal.",
    ),
    "AppraisalFlagged(address)": (
        "Bản thẩm định đang bị gắn cờ chênh lệch, cần bổ sung thêm một thẩm định viên độc lập.",
        "This appraisal is flagged for deviation and requires an additional independent appraiser.",
    ),
    "PriceOutsideBand(address,uint256,uint256,uint256)": (
        "Mức giá đề xuất lệch quá xa so với giá thẩm định hiện tại.",
        "The proposed price is too far outside the current appraised value.",
    ),
    # Primary Offerings
    "NotAssetIssuer()": (
        "Chỉ đơn vị phát hành tài sản hoặc quản trị viên mới được thao tác đợt chào bán này.",
        "Only the property issuer or platform administrator can manage this offering.",
    ),
    "NotOfferingAsset()": (
        "Tài sản này chưa được khởi tạo đúng quy trình chào bán sơ cấp.",
        "This property was not created through the primary offering workflow.",
    ),
    "RegistryMismatch()": (
        "Tài sản đang liên kết với hệ thống định danh khác với cấu hình chào bán.",
        "This property's identity registry does not match the offering configuration.",
    ),
    "OfferingAlreadyActive()": (
        "Tài sản này đang có một đợt chào bán hoạt động.",
        "This property already has an active offering.",
    ),
    "NotWholeTokens()": (
        "Số lượng token mua hoặc chào bán phải là số nguyên.",
        "Token amounts for offerings must be whole numbers.",
    ),
    "BadCaps()": (
        "Hạn mức huy động tối thiểu, tối đa hoặc mức mua tối thiểu không hợp lệ.",
        "Invalid minimum target, maximum cap, or minimum subscription amount.",
    ),
    "ExceedsMaxSupply()": (
        "Tổng lượng chào bán và phần giữ lại vượt quá tổng cung tối đa của tài sản.",
        "The offering cap plus retained tokens exceeds the property's maximum supply.",
    ),
    "NoTierAllowed()": (
        "Cần cho phép ít nhất một hạng KYC tham gia đợt chào bán.",
        "At least one KYC tier must be allowed to participate.",
    ),
    "FeeTooHigh()": (
        "Mức phí nền tảng vượt quá giới hạn tối đa cho phép.",
        "The platform fee exceeds the maximum allowed limit.",
    ),
    "NoticeTooShort()": (
        "Thời điểm mở bán sớm hơn thời gian thông báo tối thiểu theo quy định.",
        "The offering open time is earlier than the required minimum notice period.",
    ),
    "BadWindow()": (
        "Thời gian mở và đóng đợt chào bán không hợp lệ.",
        "The offering open and close schedule is invalid.",
    ),
    "ForeignOnlyNeedsFullForeignCap()": (
        "Đợt chào bán chỉ dành cho NĐT nước ngoài yêu cầu tài sản cho phép 100% sở hữu nước ngoài.",
        "A Foreign Investors Only offering requires the property to allow 100% foreign ownership.",
    ),
    "ZeroAddress()": (
        "Địa chỉ ví nhận không được để trống.",
        "Recipient wallet address cannot be empty.",
    ),
    "NotActive()": (
        "Đợt chào bán không ở trạng thái cho phép thao tác này.",
        "This offering is not in an active state for this action.",
    ),
    "NotOpen()": (
        "Đợt chào bán chưa mở hoặc đã kết thúc thời gian nhận đăng ký.",
        "This offering is not open for subscriptions right now.",
    ),
    "NotForeignResident(address)": (
        "Đợt chào bán này chỉ dành cho NĐT nước ngoài.",
        "This offering is restricted to Foreign Investors Only.",
    ),
    "TierNotAllowed()": (
        "Hạng KYC của bạn chưa đủ điều kiện tham gia đợt chào bán này.",
        "Your KYC tier is not eligible for this offering.",
    ),
    "TierLimitExceeded()": (
        "Số tiền đăng ký vượt hạn mức đầu tư theo hạng KYC của bạn.",
        "This subscription exceeds your KYC tier investment limit.",
    ),
    "BelowMinimum()": (
        "Số lượng token thấp hơn mức mua tối thiểu của đợt chào bán.",
        "The token amount is below the minimum purchase requirement.",
    ),
    "SoldOut()": (
        "Đợt chào bán đã bán hết token.",
        "This offering is sold out.",
    ),
    "TooManyInvestors()": (
        "Đợt chào bán đã đạt số lượng nhà đầu tư tối đa.",
        "This offering has reached the maximum number of investors.",
    ),
    "ForeignCapExceeded()": (
        "Vượt hạn mức sở hữu nước ngoài của tài sản này.",
        "This exceeds the foreign ownership limit for this property.",
    ),
    "CancelWindowClosed()": (
        "Đã quá hạn hủy đăng ký (chỉ được hủy trước thời điểm đóng đợt ít nhất 48 giờ).",
        "The cancellation window has closed (cancellations are allowed up to 48 hours before closing).",
    ),
    "NothingToRefund()": (
        "Bạn không có khoản tiền nào đủ điều kiện hoàn trả.",
        "There is no eligible amount to refund.",
    ),
    "NotRefundable()": (
        "Đợt chào bán không bị hủy hoặc không thất bại nên chưa áp dụng hoàn tiền.",
        "This offering has not failed or been cancelled, so refunds are not available.",
    ),
    "NotEnded()": (
        "Đợt chào bán chưa kết thúc.",
        "This offering has not ended yet.",
    ),
    "NotSucceeded()": (
        "Đợt chào bán chưa đạt điều kiện thành công nên chưa thể phân bổ token.",
        "This offering has not succeeded yet, so tokens cannot be distributed.",
    ),
    "AlreadySettled()": (
        "Đợt chào bán đã hoàn tất phân bổ token rồi.",
        "This offering has already been settled.",
    ),
    "NotHeld()": (
        "Vị thế đầu tư này không ở trạng thái tạm giữ.",
        "This position is not currently held in escrow.",
    ),
    "RetainedMintFailed()": (
        "Không thể phát hành phần token giữ lại của đơn vị phát hành.",
        "Could not issue the issuer's retained token allocation.",
    ),
    "MaxSupplyExceeded(uint256,uint256)": (
        "Số lượng vượt quá tổng cung tối đa của tài sản.",
        "The amount exceeds the property's maximum token supply.",
    ),
    "OfferingMinterNotSet()": (
        "Hệ thống chào bán sơ cấp chưa được kết nối hoàn chỉnh.",
        "The primary offering settlement module is not configured yet.",
    ),
    "RoleConflict(address,bytes32)": (
        "Một tài khoản ví không được đồng thời giữ quyền quản trị hệ thống và vai trò nghiệp vụ.",
        "A single wallet cannot hold both platform administrator and operational roles.",
    ),
    # Secondary Order Book
    "TradingPaused(address)": (
        "Giao dịch sổ lệnh của tài sản này hiện đang tạm dừng.",
        "Order book trading for this property is currently paused.",
    ),
    "AssetMismatch()": (
        "Hai lệnh mua và bán không cùng một tài sản.",
        "The buy and sell orders are not for the same property.",
    ),
    "InvalidSide()": (
        "Loại lệnh mua hoặc bán không hợp lệ.",
        "Invalid order side (buy/sell).",
    ),
    "SelfTrade()": (
        "Bạn không thể tự khớp lệnh với chính mình.",
        "You cannot match an order against yourself.",
    ),
    "BadAmount()": (
        "Số lượng hoặc giá trị khớp lệnh không hợp lệ.",
        "The order quantity or trade amount is invalid.",
    ),
    "BadPrice()": (
        "Giá đặt lệnh phải lớn hơn 0.",
        "The order price must be greater than 0.",
    ),
    "PriceCrossMismatch(uint256,uint256)": (
        "Giá mua thấp hơn giá bán nên chưa thể khớp lệnh.",
        "The buy price is lower than the sell price and cannot be matched.",
    ),
    "InvalidOrderSignature(address,address)": (
        "Chữ ký xác nhận số của lệnh không khớp với người đặt lệnh.",
        "The order's digital signature does not match the trader's wallet.",
    ),
    "OrderExpired(bytes32,uint64)": (
        "Lệnh giao dịch đã hết hạn hiệu lực.",
        "This order has expired.",
    ),
    "InvalidOrderNonce(address,uint256,uint256)": (
        "Lệnh này đã bị vô hiệu hóa trước đó. Vui lòng đặt lệnh mới.",
        "This order is no longer valid. Please place a new order.",
    ),
    "OrderAlreadyCancelled(bytes32)": (
        "Lệnh giao dịch này đã bị hủy trước đó.",
        "This order has already been cancelled.",
    ),
    "FillExceedsOrder(bytes32,uint256,uint256)": (
        "Số lượng khớp vượt quá khối lượng còn lại của lệnh.",
        "The fill quantity exceeds the remaining order size.",
    ),
    "OrderPriceOutsideBand(address,uint256,uint256,uint16)": (
        "Giá khớp lệnh nằm ngoài biên độ cho phép so với giá thẩm định tài sản.",
        "The trade price is outside the allowed band around the appraised property value.",
    ),
    "OracleValuationExpired(address,uint64)": (
        "Bản thẩm định dùng để kiểm tra biên độ giá đã hết hạn.",
        "The reference valuation used for price-band checks has expired.",
    ),
    "OracleValuationFlagged(address)": (
        "Bản thẩm định hiện đang bị gắn cờ bất thường nên tạm chưa thể khớp lệnh.",
        "The reference valuation is currently flagged for review, so orders cannot settle yet.",
    ),
    "InsufficientPayment(uint256,uint256)": (
        "Số dư mUSDC của người mua không đủ.",
        "The buyer does not have enough mUSDC balance.",
    ),
    "InsufficientPaymentAllowance(uint256,uint256)": (
        "Người mua chưa cấp quyền chi tiêu mUSDC đủ cho giao dịch.",
        "The buyer has not approved enough mUSDC spending allowance.",
    ),
    "InsufficientAssetBalance(uint256,uint256)": (
        "Số dư token tài sản của người bán không đủ.",
        "The seller does not have enough property tokens.",
    ),
    "InsufficientAssetAllowance(uint256,uint256)": (
        "Người bán chưa cấp quyền chuyển token đủ cho giao dịch.",
        "The seller has not approved enough token transfer allowance.",
    ),
    "NotMaker(address,address)": (
        "Chỉ người đặt lệnh mới được quyền hủy lệnh này.",
        "Only the trader who placed this order can cancel it.",
    ),
    "FeeTooHigh(uint256,uint256)": (
        "Mức phí giao dịch vượt quá giới hạn tối đa cho phép.",
        "The trading fee exceeds the maximum allowed limit.",
    ),
    "TaxTooHigh(uint256,uint256)": (
        "Mức thuế suất vượt quá giới hạn tối đa cho phép.",
        "The tax rate exceeds the maximum allowed limit.",
    ),
    "PriceBandTooHigh(uint256,uint256)": (
        "Biên độ giá vượt quá mức tối đa cho phép (100%).",
        "The price band exceeds the maximum allowed limit (100%).",
    ),
}
REVERT_SELECTORS: dict[str, tuple[str, str]] = {
    "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x"): pair for sig, pair in REVERT_MESSAGES.items()
}


def revert_detail(signature: str) -> str:
    """Plain-language localized message for a contract error signature (no raw hex selector)."""
    return tr(*REVERT_MESSAGES[signature])


WRAPPER_SELECTORS = {
    "0x" + Web3.keccak(text=sig)[:4].hex().removeprefix("0x") for sig in ("CallFailed(uint256,bytes)", "BatchCallFailed(uint256,bytes)")
}


def friendly_revert(text: str) -> str | None:
    """Localized plain-language label for the first known custom error selector found in `text`.
    A batch/multisig wrapper (CallFailed carrying inner revert data) is explained together with
    the inner error, without leaking raw hex selectors to the user."""
    lower = text.lower()
    hits = sorted((lower.find(sel), sel) for sel in REVERT_SELECTORS if sel in lower)
    if not hits:
        return None
    pos, selector = hits[0]
    label = tr(*REVERT_SELECTORS[selector])
    if selector in WRAPPER_SELECTORS:
        hex_tail = lower[pos + len(selector):]
        inner = [(p, s) for p, s in sorted((hex_tail.find(s[2:]), s) for s in REVERT_SELECTORS if s not in WRAPPER_SELECTORS and s[2:] in hex_tail)]
        if inner:
            sel2 = inner[0][1]
            return f"{label}: {tr(*REVERT_SELECTORS[sel2])}"
    return label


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
    return json.loads(path.read_text(encoding="utf-8-sig"))


@lru_cache
def load_abi(name: str) -> list:
    path = Path(get_settings().abi_dir) / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8-sig"))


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
            tr(
                "Kết nối mạng không khớp cấu hình hệ thống. Vui lòng liên hệ quản trị viên.",
                "Network configuration mismatch. Please contact the platform administrator.",
            )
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
        friendly = friendly_revert(text)
        if not friendly:
            log.warning("unmapped transaction revert during gas estimation: %s", text)
        raise ChainError(
            friendly
            or tr(
                "Giao dịch không thể thực hiện. Vui lòng kiểm tra lại điều kiện giao dịch và thử lại.",
                "Transaction could not be completed. Please review the transaction requirements and try again.",
            )
        ) from exc
    gas = max(int(estimated * 1.3) + 50_000, 1_500_000)
    tx = fn.build_transaction({**base, "gas": gas})

    signed = acct.sign_transaction(tx)
    raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
    tx_hash = w3.eth.send_raw_transaction(raw)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=120, poll_latency=0.25)
    if receipt.status != 1:
        log.warning("mined transaction reverted: %s", tx_hash.hex())
        raise ChainError(
            tr(
                "Giao dịch không thành công trên hệ thống. Vui lòng thử lại sau.",
                "The transaction did not succeed on the network. Please try again.",
            )
        )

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
