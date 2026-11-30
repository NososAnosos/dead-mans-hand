/** Pages Function: /healthz - hosted lobby health probe. */
import { proxyLobby } from "./_proxy.js";

export async function onRequest(context) {
  return proxyLobby(context);
}
