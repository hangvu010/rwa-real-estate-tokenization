// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface IClaimIssuer {
    function isClaimValid(address identity, uint256 topic, bytes calldata sig, bytes calldata data)
        external
        view
        returns (bool);
}
