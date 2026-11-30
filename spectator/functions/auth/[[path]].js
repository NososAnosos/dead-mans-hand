/** Pages Function: /auth/* - hosted lobby sign-in (SIWE nonce/verify, demo sessions). */
import { proxyLobby } from "../_proxy.js";

export async function onRequest(context) {
  return proxyLobby(context);
}
