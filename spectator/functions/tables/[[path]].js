/** Pages Function: /tables/* - hosted lobby tables (claims, actions, chat, SSE feeds). */
import { proxyLobby } from "../_proxy.js";

export async function onRequest(context) {
  return proxyLobby(context);
}
