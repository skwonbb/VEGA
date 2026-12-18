// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IGroth16Verifier {
    function verifyProof(
        uint[2] calldata _pA,
        uint[2][2] calldata _pB,
        uint[2] calldata _pC,
        uint[3] calldata _pubSignals
    ) external view returns (bool);
}

/// @notice VEGA audit log. Stores user-signed rule commitments and per-request
/// proof records. Ed25519 signatures (sigma_U, rho) are kept as opaque bytes and
/// verified off-chain by the auditor. Public signals: [rc, vc, nonce_t].
contract VEGAAudit {
    IGroth16Verifier public immutable verifier;

    struct RuleCommitment {
        bytes32 pkU;          // Ed25519 public key (32 bytes)
        bytes   sigmaU;       // Ed25519 signature over (rc || pkU || taskId)
        string  taskId;
        uint256 committedAt;
        bool    exists;
    }

    mapping(bytes32 => RuleCommitment) public rules;

    // keccak256(rc, gateway, nonce_t) -> used
    mapping(bytes32 => bool) public usedNonce;

    uint256 public totalRulesCommitted;
    uint256 public totalProofsSubmitted;
    uint256 public totalProofsRejected;

    event RuleCommitted(
        bytes32 indexed rc,
        bytes32 indexed pkU,
        string  taskId,
        bytes   sigmaU,
        uint256 timestamp
    );

    event ProofSubmitted(
        bytes32 indexed rc,
        bytes32 vc,
        bytes32 nonce,
        address indexed gateway,
        bytes   rho,            // agent receipt over (rc || vc || nonce_t)
        uint256 timestamp
    );

    event ProofRejected(
        address indexed gateway,
        string reason,
        uint256 timestamp
    );

    constructor(address _verifier) {
        verifier = IGroth16Verifier(_verifier);
    }

    /// @notice Registers a user-signed rule commitment.
    function commitRule(
        bytes32 rc,
        bytes32 pkU,
        string calldata taskId,
        bytes calldata sigmaU
    ) external {
        require(!rules[rc].exists, "VEGA: rule already committed");
        require(sigmaU.length == 64, "VEGA: sigmaU must be 64 bytes (Ed25519)");

        rules[rc] = RuleCommitment({
            pkU: pkU,
            sigmaU: sigmaU,
            taskId: taskId,
            committedAt: block.timestamp,
            exists: true
        });

        totalRulesCommitted++;

        emit RuleCommitted(rc, pkU, taskId, sigmaU, block.timestamp);
    }

    /// @notice Verifies a Groth16 proof and logs it with the agent receipt rho.
    function submitProof(
        uint[2] calldata _pA,
        uint[2][2] calldata _pB,
        uint[2] calldata _pC,
        uint[3] calldata _pubSignals,
        bytes calldata rho
    ) external {
        bytes32 rc    = bytes32(_pubSignals[0]);
        bytes32 vc    = bytes32(_pubSignals[1]);
        bytes32 nonce = bytes32(_pubSignals[2]);

        require(rules[rc].exists, "VEGA: unknown rule commitment");

        bytes32 nonceKey = keccak256(abi.encodePacked(rc, msg.sender, nonce));
        require(!usedNonce[nonceKey], "VEGA: nonce already used");
        usedNonce[nonceKey] = true;

        require(rho.length == 64, "VEGA: rho must be 64 bytes (Ed25519)");

        bool valid = verifier.verifyProof(_pA, _pB, _pC, _pubSignals);
        if (!valid) {
            totalProofsRejected++;
            emit ProofRejected(msg.sender, "Invalid proof", block.timestamp);
            revert("VEGA: Invalid proof");
        }

        totalProofsSubmitted++;

        emit ProofSubmitted(
            rc,
            vc,
            nonce,
            msg.sender,
            rho,
            block.timestamp
        );
    }

    function isRuleCommitted(bytes32 rc) external view returns (bool) {
        return rules[rc].exists;
    }

    function getRule(bytes32 rc)
        external
        view
        returns (
            bytes32 pkU,
            string memory taskId,
            bytes memory sigmaU,
            uint256 committedAt
        )
    {
        RuleCommitment storage r = rules[rc];
        require(r.exists, "VEGA: unknown rule commitment");
        return (r.pkU, r.taskId, r.sigmaU, r.committedAt);
    }
}
