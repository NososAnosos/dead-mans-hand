"""Create and pre-fund dedicated Base Sepolia (84532) wallets for each bot persona.

Each bot wallet gets test ETH for gas from the house wallet, then claims its
free chip allotment by calling the faucet (register()) with its own key.

Keys are written ONLY to .bot-wallets.env (mode 0600, gitignored; the script
refuses otherwise). Existing bot keys are never replaced. Public addresses,
BaseScan links, and tx hashes are saved to deployments/base-sepolia-bots.json.
"""

from __future__ import annotations

import argparse
import json
from decimal import Decimal
from pathlib import Path

from eth_account import Account
from web3 import Web3

from scripts import DEFAULT_ENV, fail
from scripts.run_hydrogen_table import PERSONAS

ROOT = Path(__file__).resolve().parent.parent
BOT_SECRETS_FILE = ROOT / ".bot-wallets.env"
BOTS_PUBLIC_FILE = ROOT / "deployments" / "base-sepolia-bots.json"

BOT_HEADER = """# Base Sepolia (84532) bot persona wallets. TESTNET ONLY.
# Mode 0600, gitignored. Never commit, print, or share these keys.
"""


def _slug(name: str) -> str:
    return name.split("(")[0].strip().upper().replace(" ", "_")


def read_bot_wallets(path: Path = BOT_SECRETS_FILE) -> list[tuple[str, str, str]]:
    from escrow.live import load_env

    path = Path(path)
    if not path.exists():
        return []
    env = load_env(path)
    rows: list[tuple[str, str, str]] = []
    for i, (persona_name, _) in enumerate(PERSONAS, start=1):
        prefix = f"DMH_BOT_{i:02d}"
        if f"{prefix}_ADDRESS" not in env:
            continue
        address = Web3.to_checksum_address(env[f"{prefix}_ADDRESS"])
        key = env.get(f"{prefix}_PRIVATE_KEY", "")
        derived = Account.from_key(key).address
        if derived != address:
            raise ValueError(f"bot {i:02d} key in {path.name} does not control its address")
        rows.append((persona_name, address, key))
    return rows


def _render_bots(rows: list[tuple[str, str, str]]) -> str:
    lines = [BOT_HEADER]
    for i, (name, address, key) in enumerate(rows, start=1):
        lines.append(
            f"# Seat {i}: {name} ({_slug(name)})\n"
            f"DMH_BOT_{i:02d}_NAME={name}\n"
            f"DMH_BOT_{i:02d}_ADDRESS={address}\n"
            f"DMH_BOT_{i:02d}_PRIVATE_KEY={key}\n"
        )
    return "\n".join(lines)


def ensure_bot_wallets(
    chain,
    house: str,
    chips,
    *,
    gas_wei: int,
    secrets_path: Path = BOT_SECRETS_FILE,
    public_path: Path = BOTS_PUBLIC_FILE,
    reserve_wei: int = Web3.to_wei(0.002, "ether"),
) -> list[dict]:
    from escrow.live import MAX_GAS_TOPUP_WEI, _json_write, _now, assert_gitignored, write_private

    if not 0 < gas_wei <= MAX_GAS_TOPUP_WEI:
        raise ValueError("per-bot gas must be above 0 and at most 0.01 ETH")
    secrets_path = Path(secrets_path)
    assert_gitignored(secrets_path)

    existing = {name: (addr, key) for name, addr, key in read_bot_wallets(secrets_path)}
    bots: list[tuple[str, str, str]] = []
    changed = False
    for persona_name, _ in PERSONAS:
        if persona_name in existing:
            addr, key = existing[persona_name]
            bots.append((persona_name, addr, key))
        else:
            account = Account.create()
            bots.append((persona_name, account.address, Web3.to_hex(account.key)))
            changed = True
    if changed:
        write_private(secrets_path, _render_bots(bots))
        chain.log(f"wrote {len(bots)} bot wallets to {secrets_path.name} (mode 0600, gitignored); keys withheld")

    for _, _, key in bots:
        chain.add_signer(key)

    topups = {
        address: gas_wei - chain.balance(address)
        for _, address, _ in bots
        if chain.balance(address) < gas_wei // 2
    }
    needed = sum(topups.values()) + reserve_wei
    house_balance = chain.balance(house)
    if house_balance < needed:
        raise RuntimeError(
            f"house wallet holds {Web3.from_wei(house_balance, 'ether')} ETH, needs "
            f"{Web3.from_wei(needed, 'ether')} ETH for bot gas plus reserve"
        )

    previous = {}
    if Path(public_path).exists():
        previous = {row["address"]: row for row in json.loads(Path(public_path).read_text()).get("bots", [])}

    rows: list[dict] = []
    for seat, (name, address, _) in enumerate(bots):
        txs = list(previous.get(address, {}).get("txs", []))
        if address in topups:
            record = chain.send_gas(f"gas: house -> {name}", sender=house, to=address, wei=topups[address])
            txs.append({"step": "gas", "tx": record.hash, "url": record.url, "chips_contract": chips.address})
        if not chips.functions.registered(address).call():
            record = chain.transact(f"faucet: {name} register()", chips, "register", sender=address)
            txs.append({
                "step": "faucet-register",
                "tx": record.hash,
                "url": record.url,
                "chips_contract": chips.address,
            })
        rows.append({
            "seat": seat,
            "name": name,
            "address": address,
            "url": chain.address_url(address),
            "eth": str(Web3.from_wei(chain.balance(address), "ether")),
            "chips": int(chips.functions.balanceOf(address).call()),
            "txs": txs,
        })
        chain.log(f"seat {seat + 1} {name:16s} {address}  eth={rows[-1]['eth']}  chips={rows[-1]['chips']}")

    _json_write(Path(public_path), {
        "schema": "dmh.bot-wallets/1",
        "chain_id": chain.expected_chain_id,
        "updated_at": _now(),
        "chips_contract": chips.address,
        "secrets_file": secrets_path.name,
        "note": "Public Base Sepolia addresses for each bot persona. Keys live only in the gitignored 0600 secrets file.",
        "bots": rows,
    })
    return rows


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.live import DEPLOYMENT_FILE, connect_house, load_deployment

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--gas-eth", type=Decimal, default=Decimal("0.002"),
                        help="target test-ETH gas balance per bot (default 0.002, max 0.01)")
    args = parser.parse_args(argv)
    try:
        chain, house = connect_house(args.env)
        chips, _, _ = load_deployment(chain, args.deployment)
        print(
            f"Base Sepolia (chain {chain.assert_chain()}) | house {house} | "
            f"{Web3.from_wei(chain.balance(house), 'ether')} ETH | chips {chips.address}"
        )
        rows = ensure_bot_wallets(
            chain,
            house,
            chips,
            gas_wei=Web3.to_wei(args.gas_eth, "ether"),
            secrets_path=BOT_SECRETS_FILE,
            public_path=BOTS_PUBLIC_FILE,
        )
    except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")
    print("")
    for row in rows:
        print(f"BOT seat={row['seat'] + 1} {row['name']:16s} {row['address']} chips={row['chips']} {row['url']}")
    print(f"keys: {BOT_SECRETS_FILE.name} (0600, gitignored) | addresses: {BOTS_PUBLIC_FILE}")


if __name__ == "__main__":
    main()
