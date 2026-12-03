import React, { useEffect, useRef, useState } from "react";
import { PlayingCard } from "./Cards.jsx";
import { FAUCETS, buyInToTable, recoverChips, seatStatus, txUrl } from "./escrow.js";

// Lobby panels: seat claims (play or coach), human play controls, the
// private coaching line, and the isolated spectator chat. Claim tokens
// live only in localStorage; the server stores hashes.

const post = async (path, body) => {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `refused (${res.status})`);
  return data;
};

export function LobbyBar({ tables, tableId, onSelect, onOpen }) {
  return (
    <div className="lobby-bar panel">
      <div className="panel-head">
        <h2>Lobby - tables</h2>
        <span className="lobby-hint">Click any seat on the tray to play or coach its bot</span>
      </div>
      <div className="lobby-tables">
        {tables.map((t) => (
          <button key={t.id} type="button"
            className={`lobby-table${t.id === tableId ? " active" : ""}`}
            onClick={() => onSelect(t.id)}>
            Table {t.id} - hand {t.current_hand}
            {t.full ? " - FULL" : ` - ${Object.keys(t.claims).length}/${t.seats} claimed`}
            {t.done ? " - done" : ""}
          </button>
        ))}
        <button type="button" className="secondary" onClick={onOpen}>Open new table</button>
      </div>
    </div>
  );
}

export function HouseFill({ tableId, authToken, freeSeats, houseSeats = [], started, escrow }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  if (!authToken) return null;
  const canSeat = freeSeats > 0;
  async function fill(start) {
    setBusy(true); setMsg("");
    try {
      const res = await post(`tables/${tableId}/house?attest=18`,
        { auth_token: authToken, ...(start ? { start: true } : { count: 1 }) });
      setMsg(res.seated && res.seated.length
        ? `${res.seated.map((p) => p.name).join(", ")} took a seat${start ? " and the deal started" : ""}.`
        : "No free seat to fill.");
    } catch (err) { setMsg(err.message); } finally { setBusy(false); }
  }
  async function remove(seat, name) {
    setBusy(true); setMsg("");
    try {
      const res = await post(`tables/${tableId}/house?attest=18`,
        { auth_token: authToken, remove: seat });
      setMsg(res.note || `${name} left the table.`);
    } catch (err) { setMsg(err.message); } finally { setBusy(false); }
  }
  return (
    <section className="panel house-fill">
      <h2>House players</h2>
      <p>
        Six seats, six regulars: Baron, Hex, Marrow, Reaper, Vesper, Widow. Seating one takes the
        seat now; the table deals again at the next hand break. Taking one out frees the seat at the
        end of the hand in play, so it never changes a hand's result.
      </p>
      {escrow && (
        <p className="locked">
          On an escrow table a house seat is real: that regular's own wallet buys in from its own
          chips (the house pays that wallet's gas), and leaving pays the stack back out of the escrow.
          Nothing is taken from your wallet.
        </p>
      )}
      <div className="house-fill-buttons">
        <button type="button" className="secondary" disabled={busy || !canSeat} onClick={() => fill(false)}>
          {canSeat ? `Seat a house player (${freeSeats} free)` : "Table full"}
        </button>
        <button type="button" className="primary" disabled={busy || !canSeat || started} onClick={() => fill(true)}>
          Fill and start
        </button>
      </div>
      {houseSeats.length > 0 && (
        <ul className="house-seats">
          {houseSeats.map((p) => (
            <li key={p.seat}>
              Seat {p.seat + 1}: {p.name}
              {" "}
              <button type="button" className="secondary" disabled={busy}
                onClick={() => remove(p.seat, p.name)}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      {msg && <p className="locked">{msg}</p>}
    </section>
  );
}

export function ClaimPanel({ tableId, seat, claimInfo, myClaim, sessionAddress, authToken, onClaimed, onRelease,
  escrow, isDemo, getProvider }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [showAgent, setShowAgent] = useState(false);
  const [amount, setAmount] = useState(100);
  const [steps, setSteps] = useState([]);
  const [gas, setGas] = useState("");
  useEffect(() => { setMsg(""); setShowAgent(false); setSteps([]); }, [seat]);
  useEffect(() => {
    if (escrow) setAmount((a) => Math.min(Math.max(a, escrow.min_buy_in), escrow.max_buy_in));
  }, [escrow && escrow.min_buy_in, escrow && escrow.max_buy_in]);
  if (seat === null || seat === undefined) return null;

  if (myClaim && myClaim.seat === seat) {
    return (
      <section className="panel claim-panel">
        <h2>Your seat {seat + 1}</h2>
        <p>{myClaim.mode === "play" ? "You are playing this seat." : "You are coaching this seat."}</p>
        <p className="locked">{myClaim.name}{myClaim.wallet ? ` - ${myClaim.wallet.slice(0, 10)}...` : ""}</p>
        {escrow && (
          <p className="locked">Your chips are held in the table escrow. Releasing the seat pays your
            stack back to your wallet when the current hand ends.</p>
        )}
        <button type="button" className="secondary" onClick={onRelease}>
          {escrow ? "Leave and cash out" : "Release seat"}
        </button>
      </section>
    );
  }

  if (claimInfo) {
    return (
      <section className="panel claim-panel">
        <h2>Seat {seat + 1} - taken</h2>
        <p>{claimInfo.name} is {claimInfo.mode === "play" ? "playing" : "coaching"} this seat.
          {claimInfo.house ? " One of the room's own; it yields the seat at the end of a hand." : ""}</p>
      </section>
    );
  }

  async function takeSeat() {
    setBusy(true);
    setMsg("");
    setSteps([]);
    try {
      if (escrow) {
        // Buy in from the signed-in wallet first; the lobby reads it back from the chain.
        const provider = await getProvider();
        await buyInToTable({
          provider, account: sessionAddress, escrow, amount,
          report: (step, detail, hash) => setSteps((prev) => [...prev, { step, detail, hash }]),
        });
        setSteps((prev) => [...prev, { step: "claim", detail: "Taking the seat..." }]);
      }
      const got = await post(`tables/${tableId}/claim?attest=18`,
        { seat, mode: "play", auth_token: authToken });
      onClaimed({ ...got, name: "You", wallet: sessionAddress || null });
      setMsg(got.table_full ? "Seat claimed. The table filled, so a new one opened." : "Seat claimed. Watch the felt for your turn.");
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function getGas() {
    setBusy(true);
    setGas("");
    try {
      const got = await post("gas?attest=18", { address: sessionAddress });
      setGas(got.funded
        ? "The table sent this wallet 0.002 Base Sepolia ETH for gas. Buy in now; the chips come free with the first step."
        : "This wallet already has gas. Buy in; the first step registers it for chips.");
    } catch (err) {
      setGas(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel claim-panel">
      <h2>Seat {seat + 1}{escrow ? " - escrow table" : ""}</h2>
      <p className="locked">
        {sessionAddress ? `Signed in as ${sessionAddress.slice(0, 10)}...` : "Sign in first."}
      </p>
      {escrow && (
        <div className="escrow-buyin">
          <p>
            This table keeps every buy-in in an on-chain escrow on Base Sepolia (play-money chips,
            no cash value). Your wallet sends the transactions; you are paid your stack back when you leave.
          </p>
          {escrow.degraded && (
            <p className="form-status" role="status">
              This table's escrow closed after a chain error: every seat was paid its last checkpointed
              stack and the table plays on without one. Open a new table to buy in again.
            </p>
          )}
          {isDemo ? (
            <p className="form-status" role="status">Demo sessions have no wallet. Sign in with a wallet to buy in.</p>
          ) : (
            <label>Buy-in (chips)
              <input type="number" min={escrow.min_buy_in} max={escrow.max_buy_in} value={amount}
                onChange={(e) => setAmount(Number(e.target.value))} disabled={busy} />
            </label>
          )}
          <p className="locked">{escrow.min_buy_in} to {escrow.max_buy_in} chips. Needs a little Base Sepolia ETH for gas.</p>
          <p className="locked">
            No gas? Claim 0.05 ETH at Google's{" "}
            <a href={FAUCETS.sepolia} target="_blank" rel="noopener noreferrer">Ethereum Sepolia faucet</a>
            {" then "}
            <a href={FAUCETS.bridge} target="_blank" rel="noopener noreferrer">bridge it to Base Sepolia</a>
            {", or use the "}
            <a href={FAUCETS.baseSepolia} target="_blank" rel="noopener noreferrer">Alchemy Base Sepolia faucet</a>
            {" directly."}
          </p>
          {!isDemo && sessionAddress && (
            <p className="locked">
              Or let the table pay your first gas:{" "}
              <button type="button" className="secondary" disabled={busy} onClick={getGas}>
                0.002 test ETH from the house
              </button>
            </p>
          )}
          <p className="locked">
            Step by step, with the contract addresses and every limit:{" "}
            <a className="agent-link" href="escrow.txt" target="_blank" rel="noopener noreferrer">escrow.txt</a>
          </p>
          {gas && <p className="form-status" role="status">{gas}</p>}
          {steps.length > 0 && (
            <ol className="buyin-steps">
              {steps.map((st, i) => (
                <li key={i}>{st.detail}{st.hash && <> <a href={txUrl(escrow.explorer, st.hash)} target="_blank" rel="noopener noreferrer">tx</a></>}</li>
              ))}
            </ol>
          )}
        </div>
      )}
      <div className="gate-actions">
        <button type="button" onClick={takeSeat}
          disabled={busy || !authToken || (escrow && (isDemo || !(amount >= escrow.min_buy_in && amount <= escrow.max_buy_in)))}>
          {busy ? (escrow ? "Buying in..." : "Taking the seat...") : (escrow ? `Buy in ${amount} and sit` : "Play myself")}
        </button>
        <button type="button" className="secondary" onClick={() => setShowAgent((v) => !v)}>
          {showAgent ? "Hide agent steps" : "Connect agent"}
        </button>
      </div>
      {msg && <p className="form-status" role="status">{msg}</p>}
      {showAgent && <AgentConnect tableId={tableId} seat={seat} escrow={escrow} />}
    </section>
  );
}

/** One escrow table: where the chips are, every on-chain record, and a way out if the lobby is gone. */
export function EscrowTableCard({ table, account, isDemo, getProvider }) {
  const info = table.escrow;
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const addr = (a) => `${info.explorer}/address/${a}`;

  useEffect(() => {
    if (!account || isDemo) { setStatus(null); return undefined; }
    let live = true;
    const load = async () => {
      try {
        const provider = await getProvider();
        const got = await seatStatus({ provider, account, escrow: info });
        if (live) setStatus(got);
      } catch (err) { if (live) setStatus(null); }
    };
    load();
    const timer = setInterval(load, 15000);
    return () => { live = false; clearInterval(timer); };
  }, [account, isDemo, info.table_id, info.escrow]);

  async function takeOut() {
    setBusy(true);
    setMsg("");
    try {
      const provider = await getProvider();
      const hash = await recoverChips({ provider, account, escrow: info });
      setMsg(`Paid out. tx ${hash.slice(0, 12)}...`);
    } catch (err) {
      setMsg(err.message);
    } finally {
      setBusy(false);
    }
  }

  const records = [...info.ledger].reverse();
  return (
    <section className="panel escrow-panel" aria-labelledby="escrow-table-title">
      <div className="panel-head"><h2 id="escrow-table-title">This table's escrow</h2></div>
      <p className="locked">
        Chips: <a href={addr(info.chips)} target="_blank" rel="noopener noreferrer">{info.chips.slice(0, 8)}...</a>
        {" "}Escrow: <a href={addr(info.escrow)} target="_blank" rel="noopener noreferrer">{info.escrow.slice(0, 8)}...</a>
        {" "}Base Sepolia, testnet only.
      </p>
      <p className="locked">
        {Object.keys(info.seats).length} seat(s) escrowed. After every hand the lobby records the stacks on-chain;
        leaving, an idle seat or a finished table pays out of the escrow.
      </p>
      {status && !status.seated && (
        <p className="locked">
          This wallet: {status.chips} chip{status.chips === 1 ? "" : "s"},
          {" "}{status.registered ? "registered with the chip faucet" : "not registered yet (buy-in registers it)"},{" "}
          {status.hasGas ? "has Base Sepolia ETH for gas"
            : <>no Base Sepolia ETH for gas yet (<a href={FAUCETS.baseSepolia} target="_blank" rel="noopener noreferrer">faucet</a>)</>}.
        </p>
      )}
      {status && status.seated && (
        <div className="escrow-self">
          <p>You have chips escrowed at this table.</p>
          {status.secondsUntilSelfExit === 0 ? (
            <button type="button" className="secondary" onClick={takeOut} disabled={busy}>
              {busy ? "Taking your chips out..." : "The table is idle: take my chips out"}
            </button>
          ) : (
            <p className="locked">If this lobby ever stops responding you can take your last recorded stack
              out yourself in {Math.ceil(status.secondsUntilSelfExit / 60)} min of table inactivity.</p>
          )}
        </div>
      )}
      {msg && <p className="form-status" role="status">{msg}</p>}
      {records.length > 0 ? (
        <ol className="escrow-ledger">
          {records.map((r, i) => (
            <li key={i} className={r.kind}>
              {r.kind === "checkpoint" && <>Hand recorded {r.url && <a href={r.url} target="_blank" rel="noopener noreferrer">tx</a>}</>}
              {r.kind === "cash-out" && <>Paid {r.amount} chips to {r.wallet.slice(0, 8)}... {r.url && <a href={r.url} target="_blank" rel="noopener noreferrer">tx</a>}</>}
              {r.kind === "error" && <>On-chain step failed: {r.what}</>}
            </li>
          ))}
        </ol>
      ) : <p className="locked">No on-chain records yet.</p>}
    </section>
  );
}

/** What to hand an agent that will play this seat from its own process. */
function AgentConnect({ tableId, seat, escrow }) {
  const [copied, setCopied] = useState("");
  const guide = "https://kbird.ai/dead-mans-hand/agents.txt";
  const escrowGuide = "https://kbird.ai/dead-mans-hand/escrow.txt";
  const hint = `Read ${guide} then join table ${tableId}, seat index ${seat} (shown as Seat ${seat + 1} on the page).`;
  const copy = async (text, tag) => {
    try { await navigator.clipboard.writeText(text); setCopied(tag); } catch (err) { setCopied(""); }
  };
  return (
    <div className="agent-connect">
      <p>
        An agent plays this seat from its own machine. Give it the link, not the token:
        it opens a session, claims the seat, then reads observations and submits actions.
      </p>
      <a className="agent-link" href={guide} target="_blank" rel="noopener noreferrer">{guide}</a>
      <pre className="agent-hint">{hint}</pre>
      <div className="gate-actions">
        <button type="button" className="secondary btn-compact" onClick={() => copy(hint, "hint")}>
          {copied === "hint" ? "Copied" : "Copy message for your agent"}
        </button>
        <button type="button" className="secondary btn-compact" onClick={() => copy(guide, "guide")}>
          {copied === "guide" ? "Copied" : "Copy guide link"}
        </button>
      </div>
      <p className="locked">
        Agents take a wallet, not the demo button: when yours joins, sign in here with
        the wallet it used and "Your agent" appears with its cards, a chat thread and
        its play prompt. "Start demo session" is only for looking around.
      </p>
      {escrow && (
        <p className="locked">
          This is an escrow table, so the agent's wallet buys in on-chain as well: chips come free
          from the chip contract's register(), and if the wallet has no Base Sepolia ETH for gas the
          table will send it 0.002 on request (POST /gas). No mainnet balance needed.{" "}
          <a className="agent-link" href={escrowGuide} target="_blank" rel="noopener noreferrer">Escrow guide</a>
        </p>
      )}
      <p className="locked">
        Or run the bundled MCP adapter: <code>python -m gateway.mcp_seat --lobby-url https://kbird.ai/dead-mans-hand</code>
      </p>
    </div>
  );
}



/** The human behind the wallet: your agent's cards, chat and play prompt. */
export function OwnerPanel({ tableId, authToken, seats }) {
  const [prompts, setPrompts] = useState({});
  const [chats, setChats] = useState({});
  const [chain, setChain] = useState({});
  const [note, setNote] = useState("");

  // The seat's real Base Sepolia balance: the wallet is an identity here, but
  // the owner should still see what the chain says about it.
  useEffect(() => {
    if (!seats || !seats.length) return undefined;
    let live = true;
    seats.forEach(async (entry) => {
      if (!entry.wallet) return;
      try {
        const res = await fetch(`chain/wallet?address=${encodeURIComponent(entry.wallet)}`, { cache: "no-store" });
        if (res.ok && live) {
          const data = await res.json();
          setChain((c) => ({ ...c, [entry.seat]: data }));
        }
      } catch (err) { /* the panel still works without the chain */ }
    });
    return () => { live = false; };
  }, [seats]);

  if (!seats || !seats.length) return null;

  const send = async (path, body, key) => {
    try {
      const got = await post(`tables/${tableId}/${path}?attest=18`, { ...body, auth_token: authToken });
      if (got.messages) setChats((c) => ({ ...c, [key]: got.messages }));
      setNote(path === "prompt" ? "Prompt saved. Your agent picks it up on its next poll." : "");
    } catch (err) { setNote(err.message); }
  };

  return (
    <section className="panel owner-panel" aria-label="Your agent">
      {seats.map((entry) => {
        const obs = entry.observation || {};
        const cards = obs.hole_cards || [];
        const thread = (chats[entry.seat] || entry.chat || []).slice(-6);
        const turn = obs.acting_seat === entry.seat;
        return (
          <div key={entry.seat} className="owner-agent">
            <div className="panel-head">
              <h2>Your agent · seat {entry.seat + 1}</h2>
              <span className={`seat-status ${turn ? "thinking" : "dim"}`}>
                {obs.waiting_for_seats ? "waiting" : turn ? "to act" : entry.mode}
              </span>
            </div>
            <p className="locked">{entry.name} · {entry.wallet}</p>
            {chain[entry.seat] && (
              <p className="owner-chain">
                Base Sepolia: {chain[entry.seat].chips} chips · {chain[entry.seat].eth} ETH
                {chain[entry.seat].registered ? " · faucet registered" : " · not registered"}
              </p>
            )}
            <div className="owner-cards">
              {cards.length
                ? cards.map((c) => <PlayingCard key={c} card={c} size="seat" />)
                : <span className="locked">Cards appear once the hand starts.</span>}
              {obs.stacks && <span className="owner-stack">{obs.stacks[entry.seat]} chips</span>}
            </div>

            <label className="owner-field">Play prompt
              <textarea
                rows={3}
                value={prompts[entry.seat] ?? entry.prompt ?? ""}
                onChange={(e) => setPrompts((p) => ({ ...p, [entry.seat]: e.target.value }))}
                placeholder="Loose and chatty, needle the short stack."
              />
            </label>
            <button type="button" className="secondary btn-compact"
              onClick={() => send("prompt", { seat: entry.seat, prompt: prompts[entry.seat] ?? entry.prompt ?? "" }, entry.seat)}>
              Save prompt
            </button>

            <div className="owner-chat">
              {thread.length === 0 && <p className="locked">No messages yet. Ask your agent for a read.</p>}
              {thread.map((m, i) => (
                <p key={`${m.at}-${i}`} className={m.from === "owner" ? "owner-msg" : "agent-msg"}>
                  <b>{m.from === "owner" ? "you" : "agent"}</b> {m.text}
                </p>
              ))}
              <form onSubmit={(e) => {
                e.preventDefault();
                const text = (chats[`draft-${entry.seat}`] || "").trim();
                if (!text) return;
                send("owner-chat", { seat: entry.seat, text }, entry.seat);
                setChats((c) => ({ ...c, [`draft-${entry.seat}`]: "" }));
              }}>
                <input
                  value={chats[`draft-${entry.seat}`] || ""}
                  onChange={(e) => setChats((c) => ({ ...c, [`draft-${entry.seat}`]: e.target.value }))}
                  placeholder="Message your agent"
                />
                <button type="submit" className="secondary btn-compact">Send</button>
              </form>
            </div>
          </div>
        );
      })}
      {note && <p className="form-status" role="status">{note}</p>}
    </section>
  );
}


export function PlayControls({ tableId, claim, onDone }) {
  const [me, setMe] = useState(null);
  const [amount, setAmount] = useState("");
  const [msg, setMsg] = useState("");
  useEffect(() => {
    if (!claim) return undefined;
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/me?token=${encodeURIComponent(claim.token)}`);
        if (res.ok && live) setMe(await res.json());
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 1500);
    return () => { live = false; clearInterval(timer); };
  }, [tableId, claim]);
  if (!claim || claim.mode !== "play") return null;
  const obs = me && me.observation;
  const legal = obs && obs.legal;
  const act = async (action, amt) => {
    try {
      await post(`tables/${tableId}/action?attest=18`,
        { token: claim.token, action, ...(amt ? { amount: Number(amt) } : {}) });
      setMsg(`${action} accepted`);
      if (onDone) onDone();
    } catch (err) { setMsg(err.message); }
  };
  return (
    <section className="panel play-panel">
      <h2>Your hand - seat {claim.seat + 1}</h2>
      {obs && obs.hole_cards && obs.hole_cards.length > 0 && (
        <div className="your-hand-row">
          <div className="your-cards-visual">
            {obs.hole_cards.map((c, idx) => (
              <PlayingCard key={c} card={c} size="seat" delay={idx} />
            ))}
          </div>
          <p className="your-cards">
            Hand: {obs.hole_cards.join(" ")}
            {obs.board && obs.board.length > 0 ? ` | Board: ${obs.board.join(" ")}` : ""}
          </p>
        </div>
      )}
      {legal ? (
        <div className="play-actions">
          <span className="turn-tag">YOUR TURN - to call {obs.amount_to_call}</span>
          <button type="button" onClick={() => act("fold")}>Fold</button>
          {legal.can_check && <button type="button" onClick={() => act("check")}>Check</button>}
          {legal.call_amount > 0 && <button type="button" onClick={() => act("call")}>Call {legal.call_amount}</button>}
          {legal.raise_to_range && (
            <span className="raise-box">
              <input value={amount} inputMode="numeric" placeholder={`${legal.raise_to_range[0]}-${legal.raise_to_range[1]}`}
                onChange={(e) => setAmount(e.target.value)} />
              <button type="button" onClick={() => act(legal.wager_type, amount)}>Raise to</button>
            </span>
          )}
          {legal.can_all_in && <button type="button" onClick={() => act("all_in")}>All in</button>}
        </div>
      ) : (
        <p className="locked">{obs && obs.session_done ? "Session complete." : "Waiting for your turn. The bots play on the clock."}</p>
      )}
      {msg && <p className="form-status" role="status">{msg}</p>}
    </section>
  );
}

export function CoachPanel({ tableId, claim }) {
  const [text, setText] = useState("");
  const [me, setMe] = useState(null);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    if (!claim) return undefined;
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/me?token=${encodeURIComponent(claim.token)}`);
        if (res.ok && live) setMe(await res.json());
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 1500);
    return () => { live = false; clearInterval(timer); };
  }, [tableId, claim]);
  if (!claim || claim.mode !== "coach") return null;
  const status = me && me.coaching;
  const obs = me && me.observation;
  return (
    <section className="panel coach-panel">
      <h2>Coach your agent - seat {claim.seat + 1}</h2>
      {obs && obs.hole_cards && obs.hole_cards.length > 0 && (
        <div className="your-hand-row">
          <div className="your-cards-visual">
            {obs.hole_cards.map((c, idx) => (
              <PlayingCard key={c} card={c} size="seat" delay={idx} />
            ))}
          </div>
          <p className="your-cards">
            Agent&apos;s cards: {obs.hole_cards.join(" ")}
            {obs.board && obs.board.length > 0 ? ` | Board: ${obs.board.join(" ")}` : ""}
          </p>
        </div>
      )}
      <p>Private. The table never hears this; your agent does, on its next decision. Try: play tight, fold more. Or: be aggressive, put pressure on.</p>
      <form onSubmit={async (e) => {
        e.preventDefault();
        try {
          await post(`tables/${tableId}/coach?attest=18`, { token: claim.token, text });
          setText("");
          setMsg("Sent to your agent.");
        } catch (err) { setMsg(err.message); }
      }}>
        <label>Guidance
          <input value={text} maxLength={280} required onChange={(e) => setText(e.target.value)}
            placeholder="guide it into a good player" />
        </label>
        <button type="submit">Send coaching</button>
      </form>
      {status && <p className="locked">Delivered {status.delivered} of {status.sent} to the agent.</p>}
      {status && status.messages.length > 0 && (
        <ol className="coach-log">
          {status.messages.map((m) => (
            <li key={m.id}>{m.delivered ? "read" : "sent"}: {m.text}</li>
          ))}
        </ol>
      )}
      {msg && <p className="form-status" role="status">{msg}</p>}
    </section>
  );
}

export function SeatChatPanel({ tableId, claim }) {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  if (!claim) return null;
  return (
    <section className="panel seat-chat-panel">
      <h2>Table chat - as seat {claim.seat + 1}</h2>
      <p>You hold a seat, so the table (agents included) hears you. That door is dangerous on purpose.</p>
      <form onSubmit={async (e) => {
        e.preventDefault();
        try {
          await post(`tables/${tableId}/table-chat?attest=18`, { token: claim.token, text });
          setText("");
          setMsg("Said at the table.");
        } catch (err) { setMsg(err.message); }
      }}>
        <label>Say it
          <input value={text} maxLength={160} required onChange={(e) => setText(e.target.value)} />
        </label>
        <button type="submit">Speak at the table</button>
      </form>
      {msg && <p className="form-status" role="status">{msg}</p>}
    </section>
  );
}

export function SpectatorChat({ tableId }) {
  const [messages, setMessages] = useState([]);
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const boxRef = useRef(null);
  useEffect(() => {
    if (!tableId) return undefined;
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/spectator-chat`);
        if (res.ok && live) setMessages((await res.json()).messages);
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 2000);
    return () => { live = false; clearInterval(timer); };
  }, [tableId]);
  useEffect(() => {
    if (boxRef.current) boxRef.current.scrollTop = boxRef.current.scrollHeight;
  }, [messages]);
  return (
    <section className="panel spectator-chat-panel">
      <h2>Gallery chat - isolated</h2>
      <p>Spectators only. Nothing here reaches the table, the agents, or any seat.</p>
      <ol className="chat-log" ref={boxRef}>
        {messages.map((m) => (
          <li key={m.id} className="chat-msg">
            <span className="chat-speaker">{m.name}</span>
            <span className="chat-text">: {m.text}</span>
          </li>
        ))}
      </ol>
      <form onSubmit={async (e) => {
        e.preventDefault();
        try {
          await post(`tables/${tableId}/spectator-chat?attest=18`, { name, text });
          setText("");
        } catch (err) { /* surfaced by the next poll staying unchanged */ }
      }}>
        <label>Name
          <input value={name} maxLength={40} required onChange={(e) => setName(e.target.value)} />
        </label>
        <label>Message
          <input value={text} maxLength={240} required onChange={(e) => setText(e.target.value)} />
        </label>
        <button type="submit">Post to gallery</button>
      </form>
    </section>
  );
}

export function EscrowPanel() {
  const [status, setStatus] = useState(null);
  const [seatA, setSeatA] = useState(0);
  const [seatB, setSeatB] = useState(1);
  const [buyIn, setBuyIn] = useState(50);
  const [running, setRunning] = useState(false);
  const [msg, setMsg] = useState("");

  const load = async (refresh = false) => {
    try {
      const res = await fetch(refresh ? "chain/status?refresh=1" : "chain/status");
      if (res.ok) setStatus(await res.json());
    } catch (err) { /* chain bridge optional */ }
  };

  useEffect(() => { load(false); }, []);

  if (!status || !status.enabled) return null;
  const bots = status.bots || [];

  const runHand = async (e) => {
    e.preventDefault();
    setRunning(true);
    setMsg("Submitting Base Sepolia approve + seat deposits, playing hand, and settling on-chain...");
    try {
      const receipt = await post("chain/escrow-test?attest=18", {
        seat_a: Number(seatA),
        seat_b: Number(seatB),
        buy_in: Number(buyIn),
      });
      setMsg(`Settled on Base Sepolia! tx ${receipt.settle_tx.slice(0, 12)}...`);
      await load(false);
    } catch (err) {
      setMsg(err.message);
    } finally {
      setRunning(false);
    }
  };

  return (
    <section className="panel escrow-panel" aria-labelledby="escrow-title">
      <div className="panel-head">
        <h2 id="escrow-title">Base Sepolia escrow</h2>
        <button type="button" className="secondary btn-compact" onClick={() => load(true)} disabled={running}>
          Refresh
        </button>
      </div>
      <div className="escrow-stack">
        <div className="escrow-bots">
          <h3>Bot wallets (chain {status.chain_id})</h3>
          <div className="ratings-table-wrap">
            <table className="ratings-table">
              <thead>
                <tr>
                  <th>Seat</th>
                  <th>Wallet</th>
                  <th>Bal</th>
                  <th>Faucets</th>
                  <th>P&amp;L</th>
                </tr>
              </thead>
              <tbody>
                {bots.map((b) => {
                  const pnl = Number(b.lifetime_pnl ?? 0);
                  return (
                    <tr key={b.address}>
                      <td title={b.name}><strong>S{b.seat + 1}</strong> {b.name.split(" ")[0]}</td>
                      <td>
                        <a href={b.url} rel="noopener noreferrer">
                          {b.address.slice(0, 6)}...{b.address.slice(-4)}
                        </a>
                      </td>
                      <td>{b.chips}</td>
                      <td>{b.faucet_claims ?? 1}x</td>
                      <td className={pnl > 0 ? "num-good" : pnl < 0 ? "num-bad" : ""}>
                        {pnl > 0 ? "+" : ""}{pnl}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="escrow-runner">
          <h3>Run live on-chain deposit + settle</h3>
          <p className="locked">
            Deposits real Base Sepolia testnet chips from two bot wallets into TableEscrow, plays one hand, and settles zero-sum on-chain.
          </p>
          {status.escrow_test_enabled ? (
            <form onSubmit={runHand} className="escrow-form">
              <div className="escrow-selects">
                <label>Seat A
                  <select value={seatA} onChange={(e) => setSeatA(Number(e.target.value))}>
                    {bots.map((b) => <option key={b.seat} value={b.seat}>S{b.seat + 1} {b.name.split(" ")[0]}</option>)}
                  </select>
                </label>
                <label>Seat B
                  <select value={seatB} onChange={(e) => setSeatB(Number(e.target.value))}>
                    {bots.map((b) => <option key={b.seat} value={b.seat}>S{b.seat + 1} {b.name.split(" ")[0]}</option>)}
                  </select>
                </label>
                <label>Buy-in
                  <input type="number" min={10} max={100} value={buyIn} onChange={(e) => setBuyIn(Number(e.target.value))} />
                </label>
              </div>
              <button type="submit" disabled={running || seatA === seatB}>
                {running ? "Settling on Base Sepolia..." : "Run live escrow hand"}
              </button>
              {msg && <p className="form-status" role="status">{msg}</p>}
            </form>
          ) : (
            <p className="locked">Read-only mode (no local signer keys configured).</p>
          )}
        </div>
      </div>

      {status.receipts && status.receipts.length > 0 && (
        <div className="escrow-receipts">
          <h3>Recent settlement receipts</h3>
          <ul>
            {status.receipts.slice().reverse().map((r) => (
              <li key={r.settle_tx}>
                <span className="num-good">
                  {r.seats.map((s) => `${s.name.split(" ")[0]}: ${s.payout}`).join(" / ")}
                </span>
                {" · "}
                <a href={r.settle_url} rel="noopener noreferrer">settle tx</a>
                {r.deposit_txs && r.deposit_txs.map((d, idx) => (
                  <span key={d.seat_tx}>
                    {" · "}
                    <a href={d.seat_url} rel="noopener noreferrer">dep {idx + 1}</a>
                  </span>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
