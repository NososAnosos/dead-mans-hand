// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {DeadMansHandChips} from "./DeadMansHandChips.sol";

/// @title Table escrow: buy-ins in, per-hand checkpoints, per-seat exits out.
/// @dev Chips enter only through seat() and leave only as a payout to a seated
/// player. Table totals are conserved on-chain:
///   - checkpoint() rewrites stacks of the listed players but must keep their
///     combined stack unchanged (zero-sum by construction);
///   - cashOut() pays one player their checkpointed stack and removes the seat
///     while the other seats keep playing;
///   - claimAfterTimeout() lets a player take their checkpointed stack out
///     themselves once the table has been idle for exitDelay seconds, so a
///     missing settler can never trap a deposit;
///   - settle() closes a whole table in one call (kept for single-hand tables).
/// The settler is a trusted testnet operator: it reports engine outcomes but
/// cannot create chips, because every path preserves the escrowed total.
contract TableEscrow {
    uint256 public constant MAX_SEATS = 9;
    uint256 public constant MIN_EXIT_DELAY = 60;

    DeadMansHandChips public immutable chips;
    address public immutable owner;
    uint256 public immutable exitDelay;
    address public settler;
    bool public paused;

    /// Hands (checkpoints, cash-outs and closing settlements) already applied.
    mapping(bytes32 => bool) public settledHands;
    mapping(bytes32 => address[]) internal seatList;
    /// Deposit of an open seat; zero once the seat has left.
    mapping(bytes32 => mapping(address => uint256)) public buyIn;
    /// Last checkpointed stack of an open seat (equals buyIn until a checkpoint).
    mapping(bytes32 => mapping(address => uint256)) public stackOf;
    mapping(bytes32 => uint256) public pot;
    /// Last table activity by the settler (or the first seat on an empty table).
    mapping(bytes32 => uint256) public lastActivity;
    mapping(address => uint256) public tablesSeated;

    event BuyIn(bytes32 indexed table, address indexed player, uint256 amount);
    event Checkpoint(bytes32 indexed hand, bytes32 indexed table);
    event CashOut(bytes32 indexed table, address indexed player, uint256 amount, bool byTimeout);
    event Settled(bytes32 indexed hand, bytes32 indexed table);

    modifier onlyOwner() {
        require(msg.sender == owner, "owner only");
        _;
    }

    modifier onlySettler() {
        require(msg.sender == settler, "settler only");
        _;
    }

    modifier whenLive() {
        require(!paused, "paused");
        _;
    }

    constructor(DeadMansHandChips chips_, address settler_, uint256 exitDelay_) {
        require(address(chips_) != address(0), "zero token");
        require(settler_ != address(0), "zero settler");
        require(exitDelay_ >= MIN_EXIT_DELAY, "exit delay too short");
        chips = chips_;
        owner = msg.sender;
        settler = settler_;
        exitDelay = exitDelay_;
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

    function isAtTable(bytes32 table, address player) public view returns (bool) {
        return buyIn[table][player] > 0;
    }

    /// Seconds until a seat may exit on its own; zero once the table is idle long enough.
    function timeoutRemaining(bytes32 table) external view returns (uint256) {
        uint256 unlock = lastActivity[table] + exitDelay;
        return block.timestamp >= unlock ? 0 : unlock - block.timestamp;
    }

    /// Seat a registered player by pulling their approved buy-in into escrow.
    function seat(bytes32 table, uint256 amount) external whenLive {
        require(amount > 0, "zero buy-in");
        require(buyIn[table][msg.sender] == 0, "already seated");
        require(seatList[table].length < MAX_SEATS, "table full");
        chips.transferFrom(msg.sender, address(this), amount);
        buyIn[table][msg.sender] = amount;
        stackOf[table][msg.sender] = amount;
        if (seatList[table].length == 0) {
            // Only the first seat starts the idle clock, so a late stranger cannot
            // keep resetting it and block the others' timeout exit.
            lastActivity[table] = block.timestamp;
        }
        seatList[table].push(msg.sender);
        pot[table] += amount;
        tablesSeated[msg.sender] += 1;
        emit BuyIn(table, msg.sender, amount);
    }

    /// Record the stacks after a hand. The listed players must be seated and
    /// their combined stack must not change. Seats not listed are untouched, so
    /// a player who joins mid-hand is simply included in the next checkpoint.
    function checkpoint(bytes32 hand, bytes32 table, address[] calldata players, uint256[] calldata stacks)
        external
        onlySettler
        whenLive
    {
        require(!settledHands[hand], "duplicate hand");
        uint256 count = players.length;
        require(count > 0 && count <= MAX_SEATS && count == stacks.length, "seat mismatch");
        uint256 before;
        uint256 afterSum;
        for (uint256 i; i < count; ++i) {
            require(buyIn[table][players[i]] > 0, "not seated");
            for (uint256 j; j < i; ++j) {
                require(players[j] != players[i], "duplicate seat");
            }
            before += stackOf[table][players[i]];
            afterSum += stacks[i];
        }
        require(before == afterSum, "checkpoint must conserve chips");
        settledHands[hand] = true;
        for (uint256 i; i < count; ++i) {
            stackOf[table][players[i]] = stacks[i];
        }
        lastActivity[table] = block.timestamp;
        emit Checkpoint(hand, table);
    }

    /// Pay one seated player their checkpointed stack and free the seat. The
    /// exit id is a one-time receipt so a retried transaction cannot repeat it.
    function cashOut(bytes32 exitId, bytes32 table, address player) external onlySettler whenLive {
        require(!settledHands[exitId], "duplicate exit");
        require(buyIn[table][player] > 0, "not seated");
        settledHands[exitId] = true;
        lastActivity[table] = block.timestamp;
        _exit(table, player, false);
    }

    /// Escape hatch: a seated player takes their checkpointed stack out once the
    /// table has seen no settler activity for exitDelay seconds.
    function claimAfterTimeout(bytes32 table) external {
        require(buyIn[table][msg.sender] > 0, "not seated");
        require(block.timestamp >= lastActivity[table] + exitDelay, "table is still active");
        _exit(table, msg.sender, true);
    }

    /// Close a whole table in one call: payouts for every seat, equal to the pot.
    function settle(bytes32 hand, bytes32 table, address[] calldata players, uint256[] calldata payouts)
        external
        onlySettler
        whenLive
    {
        require(!settledHands[hand], "duplicate hand");
        uint256 total = pot[table];
        require(total > 0, "no open table");
        require(players.length == seatList[table].length && players.length == payouts.length, "seat mismatch");
        uint256 sum;
        for (uint256 i; i < players.length; ++i) {
            require(buyIn[table][players[i]] > 0, "not seated");
            buyIn[table][players[i]] = 0;
            stackOf[table][players[i]] = 0;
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

    function _exit(bytes32 table, address player, bool byTimeout) internal {
        uint256 amount = stackOf[table][player];
        buyIn[table][player] = 0;
        stackOf[table][player] = 0;
        pot[table] -= amount;
        tablesSeated[player] -= 1;
        address[] storage list = seatList[table];
        for (uint256 i; i < list.length; ++i) {
            if (list[i] == player) {
                list[i] = list[list.length - 1];
                list.pop();
                break;
            }
        }
        emit CashOut(table, player, amount, byTimeout);
        if (amount > 0) {
            chips.payOut(player, amount);
        }
    }
}
