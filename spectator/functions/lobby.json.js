/** Pages Function: /lobby.json - table directory for the hosted lobby. */
import { proxyLobby } from "./_proxy.js";

export async function onRequest(context) {
  return proxyLobby(context);
}
