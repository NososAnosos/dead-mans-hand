// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {DeadMansHandChips} from "./DeadMansHandChips.sol";

/// @title Table escrow: envelope-authorized buy-ins in, pot settlement out.
/// @dev The only code path that moves chips between agents is settle(), driven
/// by engine pot awards and callable only by the authorized settler. Payouts
/// must equal the escrowed pot, so settlement is zero-sum by construction.
contract TableEscrow {
    DeadMansHandChips public immutable chips;
    address public immutable owner;
    address public settler;
    bool public paused;

    mapping(bytes32 => bool) public settledHands;
    mapping(bytes32 => address[]) internal seatList;
    mapping(bytes32 => mapping(address => uint256)) public buyIn;
    mapping(bytes32 => uint256) public pot;
    mapping(address => uint256) public tablesSeated;

    event BuyIn(bytes32 indexed table, address indexed player, uint256 amount);
    event Settled(bytes32 indexed hand, bytes32 indexed table);

    modifier onlyOwner() {
        require(msg.sender == owner, "owner only");
        _;
    }

    modifier whenLive() {
        require(!paused, "paused");
        _;
    }

    constructor(DeadMansHandChips chips_, address settler_) {
        require(address(chips_) != address(0), "zero token");
        require(settler_ != address(0), "zero settler");
        chips = chips_;
        owner = msg.sender;
        settler = settler_;
    }

    function setSettler(address settler_) external onlyOwner {
        require(settler_ != address(0), "zero settler");
        settler = settler_;
    }

    function setPaused(bool paused_) external onlyOwner {
        paused = paused_;
    }

    function isSeated(address player) external view returns (bool) {
        return tablesSeated[player] > 0;
    }

    function seats(bytes32 table) external view returns (address[] memory) {
        return seatList[table];
    }

    /// Seat a registered player by pulling their approved buy-in into escrow.
    function seat(bytes32 table, uint256 amount) external whenLive {
        require(amount > 0, "zero buy-in");
        require(buyIn[table][msg.sender] == 0, "already seated");
        chips.transferFrom(msg.sender, address(this), amount);
        buyIn[table][msg.sender] = amount;
        seatList[table].push(msg.sender);
        pot[table] += amount;
        tablesSeated[msg.sender] += 1;
        emit BuyIn(table, msg.sender, amount);
    }

    /// Zero-sum pot settlement driven by engine awards. One receipt per hand.
    function settle(bytes32 hand, bytes32 table, address[] calldata players, uint256[] calldata payouts)
        external
        whenLive
    {
        require(msg.sender == settler, "settler only");
        require(!settledHands[hand], "duplicate hand");
        uint256 total = pot[table];
        require(total > 0, "no open table");
        require(players.length == seatList[table].length && players.length == payouts.length, "seat mismatch");
        uint256 sum;
        for (uint256 i; i < players.length; ++i) {
            require(buyIn[table][players[i]] > 0, "not seated");
            buyIn[table][players[i]] = 0;
            tablesSeated[players[i]] -= 1;
            sum += payouts[i];
        }
        require(sum == total, "payouts must equal the pot");
        settledHands[hand] = true;
        pot[table] = 0;
        delete seatList[table];
        for (uint256 i; i < players.length; ++i) {
            if (payouts[i] > 0) {
                chips.payOut(players[i], payouts[i]);
            }
        }
        emit Settled(hand, table);
    }
}
