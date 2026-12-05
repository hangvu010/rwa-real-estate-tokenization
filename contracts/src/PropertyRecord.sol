// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title PropertyRecord — sổ vận hành của một bất động sản, chỉ đổi được bằng biểu quyết
/// @notice Mỗi tài sản một bản, `governance` = TimelockController của tài sản đó. Chỉ một đề xuất
/// đã được người giữ token thông qua và chờ hết thời gian khóa mới ghi được vào đây:
/// trạng thái (đang khai thác / rao bán / sửa chữa lớn / đã bán), đơn vị quản lý vận hành,
/// và nhật ký quyết định (mã băm biên bản / hợp đồng, ví dụ sha256 của file PDF trên IPFS).
contract PropertyRecord {
    enum Status {
        Active, // đang khai thác, cho thuê
        ForSale, // đã quyết định rao bán
        UnderRenovation, // đang sửa chữa lớn
        Sold // đã bán xong, chờ tất toán cho người giữ token
    }

    address public immutable asset;
    address public immutable governance;

    Status public status;
    address public manager;
    string public managerName;
    uint256 public decisionCount;

    event StatusChanged(Status previous, Status current, string note);
    event ManagerChanged(address indexed previous, address indexed current, string name, string note);
    event DecisionRecorded(uint256 indexed id, bytes32 indexed documentHash, string note);

    error NotGovernance(address caller);
    error ManagerZero();

    constructor(address asset_, address governance_) {
        require(asset_ != address(0) && governance_ != address(0), "zero");
        asset = asset_;
        governance = governance_;
    }

    modifier onlyGovernance() {
        if (msg.sender != governance) revert NotGovernance(msg.sender);
        _;
    }

    function setStatus(Status newStatus, string calldata note) external onlyGovernance {
        emit StatusChanged(status, newStatus, note);
        status = newStatus;
    }

    function setManager(address newManager, string calldata name, string calldata note) external onlyGovernance {
        if (newManager == address(0)) revert ManagerZero();
        emit ManagerChanged(manager, newManager, name, note);
        manager = newManager;
        managerName = name;
    }

    function recordDecision(bytes32 documentHash, string calldata note) external onlyGovernance returns (uint256 id) {
        id = ++decisionCount;
        emit DecisionRecorded(id, documentHash, note);
    }
}
