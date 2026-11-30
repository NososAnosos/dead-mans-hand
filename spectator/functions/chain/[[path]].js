/** Pages Function: /chain/* - Base Sepolia status routes (disabled unless the operator enables the bridge). */
import { proxyLobby } from "../_proxy.js";

export async function onRequest(context) {
  return proxyLobby(context);
}
