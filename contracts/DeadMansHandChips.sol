// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface ITableEscrow {
    function isSeated(address player) external view returns (bool);
}

/// @title Dead Man's Hand chips: play-money testnet token, NO CASH VALUE.
/// @dev Arcade-token model (/.kiro/steering/token-constraints.md): faucet-only
/// issuance, and chips move only through the table escrow's pot settlement.
/// There is no wallet-to-wallet transfer surface and no third-party spender.
contract DeadMansHandChips {
    string public constant name = "Dead Man's Hand Chips";
    string public constant symbol = "DMHC";
    uint8 public constant decimals = 0;

    uint256 public constant ALLOTMENT = 100;
    uint256 public constant REFILL_COOLDOWN = 60;

    address public immutable owner;
    address public escrow;
    bool public paused;
    uint256 public totalSupply;

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    mapping(address => bool) public registered;
    mapping(address => uint256) public lastRefill;
    mapping(address => bool) public frozen;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed holder, address indexed spender, uint256 value);

    modifier onlyOwner() {
        require(msg.sender == owner, "owner only");
        _;
    }

    modifier whenLive() {
        require(!paused, "paused");
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function setEscrow(address escrow_) external onlyOwner {
        require(escrow == address(0), "escrow already set");
        require(escrow_ != address(0), "zero escrow");
        escrow = escrow_;
    }

    function setPaused(bool paused_) external onlyOwner {
        paused = paused_;
    }

    function setFrozen(address account, bool frozen_) external onlyOwner {
        frozen[account] = frozen_;
    }

    // ---- faucet: the only issuance path ----

    function register() external whenLive {
        require(!registered[msg.sender], "already registered");
        require(!frozen[msg.sender], "frozen");
        registered[msg.sender] = true;
        lastRefill[msg.sender] = block.timestamp;
        _mint(msg.sender, ALLOTMENT);
    }

    function refill() external whenLive {
        require(registered[msg.sender], "not registered");
        require(!frozen[msg.sender], "frozen");
        require(balanceOf[msg.sender] == 0, "not busted");
        if (escrow != address(0)) {
            require(!ITableEscrow(escrow).isSeated(msg.sender), "seated");
        }
        require(block.timestamp >= lastRefill[msg.sender] + REFILL_COOLDOWN, "cooldown");
        lastRefill[msg.sender] = block.timestamp;
        _mint(msg.sender, ALLOTMENT);
    }

    // ---- restricted ERC-20 surface ----

    /// Only the table escrow may ever be approved as a spender.
    function approve(address spender, uint256 amount) external whenLive returns (bool) {
        require(escrow != address(0) && spender == escrow, "only the table escrow may spend");
        require(!frozen[msg.sender], "frozen");
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    /// Direct transfers do not exist: chips move only as pot settlement.
    function transfer(address, uint256) external pure returns (bool) {
        revert("chips move only through pot settlement");
    }

    /// Delegated movement exists only as the escrow pulling a buy-in.
    function transferFrom(address from, address to, uint256 amount) external whenLive returns (bool) {
        require(msg.sender == escrow, "escrow only");
        require(to == escrow, "buy-ins only");
        require(!frozen[from], "frozen");
        uint256 allowed = allowance[from][msg.sender];
        require(allowed >= amount, "insufficient allowance");
        allowance[from][msg.sender] = allowed - amount;
        _move(from, to, amount);
        return true;
    }

    /// Pot settlement payout, callable only by the escrow.
    function payOut(address to, uint256 amount) external whenLive {
        require(msg.sender == escrow, "escrow only");
        require(registered[to], "unregistered recipient");
        require(!frozen[to], "frozen");
        _move(msg.sender, to, amount);
    }

    function _mint(address to, uint256 amount) internal {
        totalSupply += amount;
        balanceOf[to] += amount;
        emit Transfer(address(0), to, amount);
    }

    function _move(address from, address to, uint256 amount) internal {
        require(balanceOf[from] >= amount, "insufficient balance");
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        emit Transfer(from, to, amount);
    }
}
