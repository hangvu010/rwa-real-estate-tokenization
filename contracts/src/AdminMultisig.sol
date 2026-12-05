// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EIP712} from "@openzeppelin/contracts/utils/cryptography/EIP712.sol";
import {ECDSA} from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";

/// @title AdminMultisig — ví đa chữ ký M-of-N giữ quyền quản trị của cả hệ thống
/// @notice Thay một ví admin đơn lẻ (mất khóa / bị lộ khóa = mất hệ thống) bằng một hội đồng N
/// người, cần M chữ ký cho mỗi lệnh. Sau khi bàn giao:
/// - multisig là PROPOSER/CANCELLER của AdminTimelock (TimelockController giữ DEFAULT_ADMIN_ROLE):
///   đổi vai trò, cấu hình factory, gỡ tạm dừng... đều phải qua multisig rồi chờ thời gian khóa;
/// - multisig giữ PAUSER_ROLE trên từng AssetToken: tạm dừng khẩn cấp chỉ cần M chữ ký, không chờ.
/// Hai cách xác nhận: gửi giao dịch confirm(), hoặc ký EIP-712 ngoài chuỗi để ai đó (backend) nộp
/// hộ bằng confirmBySig() — chủ sở hữu không cần giữ ETH trả gas.
/// Chống phát lại: chữ ký gắn với (txId, to, value, keccak(data)) và domain EIP-712 (chainId +
/// địa chỉ hợp đồng); mỗi (txId, owner) xác nhận một lần; mỗi giao dịch thực thi một lần.
/// Đổi chủ sở hữu / ngưỡng chỉ làm được qua chính multisig (onlySelf).
contract AdminMultisig is EIP712, ReentrancyGuard {
    struct Transaction {
        address to;
        uint256 value;
        bytes data;
        bool executed;
        address proposer;
        string description;
    }

    struct Call {
        address to;
        uint256 value;
        bytes data;
    }

    bytes32 public constant CONFIRM_TYPEHASH =
        keccak256("Confirm(uint256 txId,address to,uint256 value,bytes32 dataHash)");
    uint256 public constant MAX_OWNERS = 20;

    address[] private _owners;
    mapping(address => bool) public isOwner;
    uint256 public threshold;

    Transaction[] private _transactions;
    mapping(uint256 => mapping(address => bool)) public isConfirmed;

    event Submitted(
        uint256 indexed txId,
        address indexed proposer,
        address indexed to,
        uint256 value,
        bytes data,
        string description
    );
    event Confirmed(uint256 indexed txId, address indexed owner);
    event Revoked(uint256 indexed txId, address indexed owner);
    event Executed(uint256 indexed txId, address indexed executor);
    event OwnerAdded(address indexed owner);
    event OwnerRemoved(address indexed owner);
    event ThresholdChanged(uint256 threshold);
    event Deposit(address indexed from, uint256 value);

    error NotOwner(address account);
    error OnlySelf();
    error UnknownTransaction(uint256 txId);
    error AlreadyExecuted(uint256 txId);
    error AlreadyConfirmed(uint256 txId, address owner);
    error NotConfirmed(uint256 txId, address owner);
    error BelowThreshold(uint256 txId, uint256 confirmations, uint256 threshold);
    error InvalidOwner(address owner);
    error InvalidThreshold(uint256 threshold, uint256 owners);
    error InvalidSignature();
    error CallFailed(uint256 txId, bytes reason);
    error BatchCallFailed(uint256 index, bytes reason);

    constructor(address[] memory owners_, uint256 threshold_) EIP712("AdminMultisig", "1") {
        if (owners_.length == 0 || owners_.length > MAX_OWNERS) revert InvalidThreshold(threshold_, owners_.length);
        for (uint256 i = 0; i < owners_.length; i++) {
            _addOwner(owners_[i]);
        }
        _setThreshold(threshold_);
    }

    receive() external payable {
        emit Deposit(msg.sender, msg.value);
    }

    modifier onlyOwner() {
        if (!isOwner[msg.sender]) revert NotOwner(msg.sender);
        _;
    }

    modifier onlySelf() {
        if (msg.sender != address(this)) revert OnlySelf();
        _;
    }

    modifier exists(uint256 txId) {
        if (txId >= _transactions.length) revert UnknownTransaction(txId);
        _;
    }

    modifier notExecuted(uint256 txId) {
        if (_transactions[txId].executed) revert AlreadyExecuted(txId);
        _;
    }

    // ------------------------------------------------------------------ flow

    /// @notice Chủ sở hữu đề xuất một lệnh; người đề xuất tự động xác nhận luôn.
    function submit(address to, uint256 value, bytes calldata data, string calldata description)
        external
        onlyOwner
        returns (uint256 txId)
    {
        require(to != address(0), "to=0");
        txId = _transactions.length;
        _transactions.push(
            Transaction({
                to: to, value: value, data: data, executed: false, proposer: msg.sender, description: description
            })
        );
        emit Submitted(txId, msg.sender, to, value, data, description);
        _confirm(txId, msg.sender);
    }

    function confirm(uint256 txId) external onlyOwner exists(txId) notExecuted(txId) {
        _confirm(txId, msg.sender);
    }

    /// @notice Nộp hộ xác nhận của `owner` bằng chữ ký EIP-712 (ai nộp cũng được).
    function confirmBySig(uint256 txId, address owner, bytes calldata signature)
        external
        exists(txId)
        notExecuted(txId)
    {
        if (!isOwner[owner]) revert NotOwner(owner);
        address signer = ECDSA.recover(confirmDigest(txId), signature);
        if (signer != owner) revert InvalidSignature();
        _confirm(txId, owner);
    }

    function revoke(uint256 txId) external onlyOwner exists(txId) notExecuted(txId) {
        if (!isConfirmed[txId][msg.sender]) revert NotConfirmed(txId, msg.sender);
        isConfirmed[txId][msg.sender] = false;
        emit Revoked(txId, msg.sender);
    }

    /// @notice Thực thi khi đủ ngưỡng (đếm lại theo danh sách chủ sở hữu hiện tại).
    /// Chỉ chủ sở hữu được gọi, để thời điểm thực thi cũng nằm trong tay hội đồng.
    function execute(uint256 txId) external onlyOwner exists(txId) notExecuted(txId) nonReentrant {
        uint256 count = confirmations(txId);
        if (count < threshold) revert BelowThreshold(txId, count, threshold);
        Transaction storage t = _transactions[txId];
        t.executed = true; // trước external call: chống thực thi lại / reentrancy
        (bool ok, bytes memory ret) = t.to.call{value: t.value}(t.data);
        if (!ok) revert CallFailed(txId, ret);
        emit Executed(txId, msg.sender);
    }

    function _confirm(uint256 txId, address owner) internal {
        if (isConfirmed[txId][owner]) revert AlreadyConfirmed(txId, owner);
        isConfirmed[txId][owner] = true;
        emit Confirmed(txId, owner);
    }

    // ------------------------------------------------------------------ views

    function confirmDigest(uint256 txId) public view exists(txId) returns (bytes32) {
        Transaction storage t = _transactions[txId];
        return _hashTypedDataV4(keccak256(abi.encode(CONFIRM_TYPEHASH, txId, t.to, t.value, keccak256(t.data))));
    }

    function confirmations(uint256 txId) public view returns (uint256 count) {
        for (uint256 i = 0; i < _owners.length; i++) {
            if (isConfirmed[txId][_owners[i]]) count++;
        }
    }

    function getOwners() external view returns (address[] memory) {
        return _owners;
    }

    function transactionCount() external view returns (uint256) {
        return _transactions.length;
    }

    /// @notice Một lệnh kèm số xác nhận hiện tại (UI / backend đọc).
    function getTransaction(uint256 txId)
        external
        view
        exists(txId)
        returns (Transaction memory txn, uint256 confirmationCount)
    {
        return (_transactions[txId], confirmations(txId));
    }

    function domainSeparator() external view returns (bytes32) {
        return _domainSeparatorV4();
    }

    // ------------------------------------------------------------------ self-administration

    /// @notice Several calls in one multisig transaction, all or nothing (e.g. revoke a leaked
    /// issuer key on the factory, PrimarySale and every asset at once). Only via submit/execute.
    function batch(Call[] calldata calls) external onlySelf {
        for (uint256 i = 0; i < calls.length; i++) {
            (bool ok, bytes memory ret) = calls[i].to.call{value: calls[i].value}(calls[i].data);
            if (!ok) revert BatchCallFailed(i, ret);
        }
    }

    function addOwner(address owner) external onlySelf {
        if (_owners.length >= MAX_OWNERS) revert InvalidThreshold(threshold, _owners.length + 1);
        _addOwner(owner);
    }

    function removeOwner(address owner) external onlySelf {
        if (!isOwner[owner]) revert InvalidOwner(owner);
        if (_owners.length - 1 < threshold) revert InvalidThreshold(threshold, _owners.length - 1);
        isOwner[owner] = false;
        for (uint256 i = 0; i < _owners.length; i++) {
            if (_owners[i] == owner) {
                _owners[i] = _owners[_owners.length - 1];
                _owners.pop();
                break;
            }
        }
        emit OwnerRemoved(owner);
    }

    function changeThreshold(uint256 threshold_) external onlySelf {
        _setThreshold(threshold_);
    }

    function _addOwner(address owner) internal {
        if (owner == address(0) || owner == address(this) || isOwner[owner]) revert InvalidOwner(owner);
        isOwner[owner] = true;
        _owners.push(owner);
        emit OwnerAdded(owner);
    }

    function _setThreshold(uint256 threshold_) internal {
        if (threshold_ == 0 || threshold_ > _owners.length) revert InvalidThreshold(threshold_, _owners.length);
        threshold = threshold_;
        emit ThresholdChanged(threshold_);
    }
}
