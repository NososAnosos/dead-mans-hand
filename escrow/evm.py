"""Compile the chip token and table escrow, and deploy them on a local EVM.

The signing transport for Base Sepolia (and its offline twin) is escrow/chain.py.
"""

from functools import cache
from pathlib import Path

from solcx import compile_standard, install_solc
from web3 import Web3
from web3.providers.eth_tester import EthereumTesterProvider

CONTRACTS = Path(__file__).parent.parent / "contracts"
SOLC_VERSION = "0.8.28"
EXIT_DELAY = 600  # seconds a table sits idle before a seat may exit on its own


@cache
def compiled():
    install_solc(SOLC_VERSION)
    sources = {path.name: {"content": path.read_text()} for path in CONTRACTS.glob("*.sol")}
    out = compile_standard(
        {
            "language": "Solidity",
            "sources": sources,
            "settings": {
                "optimizer": {"enabled": True, "runs": 200},
                "evmVersion": "cancun",
                "outputSelection": {"*": {"*": ["abi", "evm.bytecode"]}},
            },
        },
        solc_version=SOLC_VERSION,
    )
    for entry in out.get("errors", []):
        if entry["severity"] == "error":
            raise RuntimeError(entry["formattedMessage"])
    return {
        contract: (data["abi"], data["evm"]["bytecode"]["object"])
        for file_contracts in out["contracts"].values()
        for contract, data in file_contracts.items()
    }


def constructor_data(contract, *args):
    """Creation bytecode plus ABI-encoded constructor arguments, as 0x hex."""
    from eth_abi import encode

    abi, bytecode = compiled()[contract]
    ctor = next((entry for entry in abi if entry["type"] == "constructor"), None)
    types = [item["type"] for item in ctor["inputs"]] if ctor else []
    return "0x" + bytecode.removeprefix("0x") + encode(types, list(args)).hex()


def deploy(w3, contract, *args, sender=None):
    abi, bytecode = compiled()[contract]
    factory = w3.eth.contract(abi=abi, bytecode=bytecode)
    tx = factory.constructor(*args).transact({"from": sender or w3.eth.accounts[0]})
    address = w3.eth.wait_for_transaction_receipt(tx).contractAddress
    return w3.eth.contract(address=address, abi=abi)


def local_chain():
    w3 = Web3(EthereumTesterProvider())
    chips = deploy(w3, "DeadMansHandChips")
    escrow = deploy(w3, "TableEscrow", chips.address, w3.eth.accounts[0], EXIT_DELAY)
    chips.functions.setEscrow(escrow.address).transact({"from": w3.eth.accounts[0]})
    return w3, chips, escrow
