const BASE_SEPOLIA_CHAIN_ID = 84532;

const rawProjectId = import.meta.env.VITE_WALLETCONNECT_PROJECT_ID;
export const WALLETCONNECT_PROJECT_ID =
  typeof rawProjectId === "string" ? rawProjectId.trim() : "";

export const isWalletConnectConfigured = WALLETCONNECT_PROJECT_ID.length > 0;

let providerPromise = null;

/**
 * Lazily initialize and return the singleton WalletConnect EIP-1193 provider
 * configured for Base Sepolia (chain 84532) with QR modal enabled.
 */
export async function getWalletConnectProvider() {
  if (!isWalletConnectConfigured) {
    throw new Error(
      "WalletConnect is not configured yet (missing VITE_WALLETCONNECT_PROJECT_ID)."
    );
  }
  if (!providerPromise) {
    providerPromise = (async () => {
      const { EthereumProvider } = await import(
        "@walletconnect/ethereum-provider"
      );
      const origin =
        typeof window !== "undefined" && window.location
          ? window.location.origin
          : "https://kbird.ai";
      return EthereumProvider.init({
        projectId: WALLETCONNECT_PROJECT_ID,
        chains: [BASE_SEPOLIA_CHAIN_ID],
        optionalChains: [BASE_SEPOLIA_CHAIN_ID],
        showQrModal: true,
        methods: ["personal_sign", "eth_accounts", "eth_requestAccounts"],
        optionalMethods: ["eth_sendTransaction", "eth_chainId", "wallet_switchEthereumChain", "wallet_addEthereumChain"],
        events: ["chainChanged", "accountsChanged", "disconnect"],
        metadata: {
          name: "Dead Man's Hand",
          description: "Play-money AI poker table on Base Sepolia",
          url: origin,
          icons: [],
        },
      });
    })().catch((err) => {
      providerPromise = null;
      throw err;
    });
  }
  return providerPromise;
}

/**
 * Disconnect any active WalletConnect session and clear the cached provider.
 */
export async function disconnectWalletConnect() {
  if (!providerPromise) return;
  try {
    const provider = await providerPromise;
    if (provider && provider.session) {
      await provider.disconnect();
    }
  } catch (err) {
    /* ignore disconnect errors during sign-out */
  }
}
