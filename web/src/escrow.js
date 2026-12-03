// Buying into an escrow table from the browser wallet.
//
// The page never holds a key. The signed-in wallet sends its own transactions
// (register once, approve the escrow, seat at the table) through its EIP-1193
// provider, and the lobby then reads the buy-in back from the chain when the
// seat is claimed. Calldata is encoded by hand: the five calls below are all
// fixed-width, so no contract library goes into the bundle.

export const BASE_SEPOLIA = {
  chainId: "0x14a34", // 84532
  chainName: "Base Sepolia",
  nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 },
  rpcUrls: ["https://sepolia.base.org"],
  blockExplorerUrls: ["https://sepolia.basescan.org"],
};

// Gas is ETH on Base Sepolia. Google's faucet drips Ethereum Sepolia ETH, which
// reaches Base only through the official bridge; Alchemy and QuickNode drip on
// Base Sepolia directly. All three are free and none is required to watch.
export const FAUCETS = {
  sepolia: "https://cloud.google.com/application/web3/faucet/ethereum/sepolia",
  bridge: "https://bridge.base.org/deposit",
  baseSepolia: "https://www.alchemy.com/faucets/base-sepolia",
  quicknode: "https://faucet.quicknode.com/base/sepolia",
};

// Enough Base Sepolia ETH for many buy-ins; below this a wallet usually cannot
// estimate gas for register(), approve() and seat().
export const MIN_GAS_WEI = 10n ** 13n; // 0.00001 ETH

export const SELECTORS = {
  register: "0x1aa3a008", // register()
  approve: "0x095ea7b3", // approve(address,uint256)
  seat: "0xa602cdcc", // seat(bytes32,uint256)
  balanceOf: "0x70a08231", // balanceOf(address)
  registered: "0xb2dd5c07", // registered(address)
  buyIn: "0xfa392659", // buyIn(bytes32,address)
  claimAfterTimeout: "0x22399f5d", // claimAfterTimeout(bytes32)
  timeoutRemaining: "0x4163669b", // timeoutRemaining(bytes32)
};

const hexWord = (value) => value.toString(16).padStart(64, "0");

export function encodeAddress(address) {
  const clean = String(address).toLowerCase().replace(/^0x/, "");
  if (!/^[0-9a-f]{40}$/.test(clean)) throw new Error("not an address");
  return clean.padStart(64, "0");
}

export function encodeBytes32(value) {
  const clean = String(value).toLowerCase().replace(/^0x/, "");
  if (!/^[0-9a-f]{64}$/.test(clean)) throw new Error("not a 32-byte id");
  return clean;
}

export function encodeUint(value) {
  const n = BigInt(value);
  if (n < 0n) throw new Error("negative amount");
  return hexWord(n);
}

export const calldata = {
  register: () => SELECTORS.register,
  approve: (spender, amount) => SELECTORS.approve + encodeAddress(spender) + encodeUint(amount),
  seat: (table, amount) => SELECTORS.seat + encodeBytes32(table) + encodeUint(amount),
  balanceOf: (who) => SELECTORS.balanceOf + encodeAddress(who),
  registered: (who) => SELECTORS.registered + encodeAddress(who),
  buyIn: (table, who) => SELECTORS.buyIn + encodeBytes32(table) + encodeAddress(who),
  claimAfterTimeout: (table) => SELECTORS.claimAfterTimeout + encodeBytes32(table),
  timeoutRemaining: (table) => SELECTORS.timeoutRemaining + encodeBytes32(table),
};

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function ensureBaseSepolia(provider) {
  const current = await provider.request({ method: "eth_chainId" });
  if (String(current).toLowerCase() === BASE_SEPOLIA.chainId) return;
  try {
    await provider.request({ method: "wallet_switchEthereumChain", params: [{ chainId: BASE_SEPOLIA.chainId }] });
  } catch (err) {
    // 4902: the wallet has never heard of the chain. Offer to add it.
    if (err && (err.code === 4902 || /unrecognized|unknown chain|not added/i.test(String(err.message)))) {
      await provider.request({ method: "wallet_addEthereumChain", params: [BASE_SEPOLIA] });
    } else {
      throw new Error("Switch your wallet to Base Sepolia (chain 84532) and try again.");
    }
  }
}

export async function readUint(provider, to, data) {
  const out = await provider.request({ method: "eth_call", params: [{ to, data }, "latest"] });
  return BigInt(out && out !== "0x" ? out : "0x0");
}

/** Base Sepolia ETH this wallet can spend on gas. */
export async function readGas(provider, account) {
  const out = await provider.request({ method: "eth_getBalance", params: [account, "latest"] });
  return BigInt(out && out !== "0x" ? out : "0x0");
}

export async function sendAndWait(provider, from, to, data, { timeoutMs = 150000 } = {}) {
  let hash;
  try {
    hash = await provider.request({ method: "eth_sendTransaction", params: [{ from, to, data }] });
  } catch (err) {
    const text = String((err && err.message) || err);
    if (/insufficient funds|gas required exceeds/i.test(text)) {
      throw new Error("This wallet has no Base Sepolia ETH for gas. Get some from a Base Sepolia faucet, then try again.");
    }
    if (err && err.code === 4001) throw new Error("You rejected the transaction.");
    throw new Error(text.length > 180 ? text.slice(0, 180) + "..." : text);
  }
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const receipt = await provider.request({ method: "eth_getTransactionReceipt", params: [hash] });
    if (receipt) {
      if (receipt.status === "0x1" || receipt.status === 1) return hash;
      throw new Error("The transaction reverted on-chain.");
    }
    await sleep(2000);
  }
  throw new Error("The transaction is taking too long. Check the explorer, then try again.");
}

export const txUrl = (explorer, hash) => `${(explorer || BASE_SEPOLIA.blockExplorerUrls[0]).replace(/\/$/, "")}/tx/${hash}`;

/**
 * Register for chips if needed, approve the escrow, and seat at the table.
 * `report(step, detail)` is called as each stage starts or finishes.
 * Returns the chips now escrowed for this wallet at the table.
 */
export async function buyInToTable({ provider, account, escrow, amount, report }) {
  const say = report || (() => {});
  await ensureBaseSepolia(provider);

  if (escrow.degraded) {
    throw new Error("This table's escrow closed after a chain error; open a new table to buy in.");
  }

  // A wallet with no Base Sepolia ETH cannot send register/approve/seat, and the
  // wallet's own error ("insufficient funds for gas") does not say which chain or
  // where to get it. Say it here, with the faucets, before anything is signed.
  const gas = await readGas(provider, account);
  if (gas < MIN_GAS_WEI) {
    throw new Error(
      "This wallet has no Base Sepolia ETH for gas, so it cannot buy in. Get free Base Sepolia " +
      "ETH from Alchemy (https://www.alchemy.com/faucets/base-sepolia) or QuickNode " +
      "(https://faucet.quicknode.com/base/sepolia); Google's Sepolia faucet only issues Ethereum " +
      "Sepolia ETH, which reaches Base through https://bridge.base.org/deposit.");
  }

  // The lobby enforces these on claim, so refuse here before a wallet pays gas
  // for a buy-in the table would not seat.
  const low = Number(escrow.min_buy_in ?? 0);
  const high = Number(escrow.max_buy_in ?? Number.MAX_SAFE_INTEGER);
  if (!(Number(amount) >= low && Number(amount) <= high)) {
    throw new Error(`This table takes ${low} to ${high} chips; ${amount} is outside that range.`);
  }

  const already = await readUint(provider, escrow.escrow, calldata.buyIn(escrow.table_id, account));
  if (already > 0n) {
    say("already", `You already have ${already} chips escrowed at this table.`);
    return Number(already);
  }

  const isRegistered = await readUint(provider, escrow.chips, calldata.registered(account));
  if (isRegistered === 0n) {
    say("register", "Claiming your free chips (wallet will ask to confirm)...");
    const hash = await sendAndWait(provider, account, escrow.chips, calldata.register());
    say("registered", "Chips claimed.", hash);
  }

  const balance = await readUint(provider, escrow.chips, calldata.balanceOf(account));
  if (balance < BigInt(amount)) {
    throw new Error(`Your wallet holds ${balance} chips and the buy-in is ${amount}. Choose a smaller buy-in.`);
  }

  say("approve", "Step 1 of 2: let the table escrow take your buy-in (confirm in your wallet)...");
  const approveHash = await sendAndWait(provider, account, escrow.chips, calldata.approve(escrow.escrow, amount));
  say("approved", "Approved.", approveHash);

  say("seat", "Step 2 of 2: put the chips into the table escrow (confirm in your wallet)...");
  const seatHash = await sendAndWait(provider, account, escrow.escrow, calldata.seat(escrow.table_id, amount));
  say("seated", `${amount} chips are in escrow.`, seatHash);
  return Number(amount);
}

/** Take your last recorded stack back out yourself, once the table has been idle long enough. */
export async function recoverChips({ provider, account, escrow }) {
  await ensureBaseSepolia(provider);
  return sendAndWait(provider, account, escrow.escrow, calldata.claimAfterTimeout(escrow.table_id));
}

/** Where this wallet stands at a table, straight from the chain. */
export async function seatStatus({ provider, account, escrow }) {
  const [escrowed, remaining, gas, chipBalance, isRegistered] = await Promise.all([
    readUint(provider, escrow.escrow, calldata.buyIn(escrow.table_id, account)),
    readUint(provider, escrow.escrow, calldata.timeoutRemaining(escrow.table_id)),
    readGas(provider, account),
    readUint(provider, escrow.chips, calldata.balanceOf(account)),
    readUint(provider, escrow.chips, calldata.registered(account)),
  ]);
  return {
    seated: escrowed > 0n,
    secondsUntilSelfExit: Number(remaining),
    // Everything a buy-in needs, so "why can't I buy in" is answerable on the page.
    gasWei: gas,
    hasGas: gas >= MIN_GAS_WEI,
    chips: Number(chipBalance),
    registered: isRegistered === 1n,
  };
}
