import React, { useEffect, useRef, useState } from "react";
import { PlayingCard } from "./Cards.jsx";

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

export function ClaimPanel({ tableId, seat, claimInfo, myClaim, onClaimed, onRelease }) {
  const [mode, setMode] = useState("play");
  const [name, setName] = useState("");
  const [wallet, setWallet] = useState("");
  const [msg, setMsg] = useState("");
  if (seat === null || seat === undefined) return null;
  if (myClaim && myClaim.seat === seat) {
    return (
      <section className="panel claim-panel">
        <h2>Your seat {seat + 1} - {myClaim.mode === "play" ? "you are playing" : "you are coaching"}</h2>
        <p>{myClaim.name} - {myClaim.wallet.slice(0, 10)}...</p>
        <button type="button" className="secondary" onClick={onRelease}>Release seat</button>
      </section>
    );
  }
  if (claimInfo) {
    return (
      <section className="panel claim-panel">
        <h2>Seat {seat + 1} - claimed</h2>
        <p>{claimInfo.name} ({claimInfo.mode}) - bot {claimInfo.mode === "play" ? "benched" : "coached by its owner"}</p>
      </section>
    );
  }
  return (
    <section className="panel claim-panel">
      <h2>Take seat {seat + 1} from the bot</h2>
      <form onSubmit={async (e) => {
        e.preventDefault();
        try {
          const got = await post(`tables/${tableId}/claim?attest=18`,
            { seat, mode, name, wallet });
          onClaimed({ ...got, name, wallet });
          setMsg(got.table_full ? "Seat claimed. Table full: a new table just opened." : "Seat claimed.");
        } catch (err) { setMsg(err.message); }
      }}>
        <div className="mode-picker" role="radiogroup" aria-label="Seat mode">
          <button type="button"
            className={mode === "play" ? "mode-btn active" : "mode-btn secondary"}
            aria-pressed={mode === "play"}
            onClick={() => setMode("play")}>
            Play myself
          </button>
          <button type="button"
            className={mode === "coach" ? "mode-btn active" : "mode-btn secondary"}
            aria-pressed={mode === "coach"}
            onClick={() => setMode("coach")}>
            Coach my bot
          </button>
        </div>
        <label>Display name
          <input value={name} maxLength={40} required onChange={(e) => setName(e.target.value)} />
        </label>
        <label>Your test wallet (0x...)
          <input value={wallet} required placeholder="0x..." onChange={(e) => setWallet(e.target.value)} />
        </label>
        <p className="locked">The wallet binds this seat to you. Chips here are practice stacks; a funded buy-in runs through the escrow path, not this claim.</p>
        <button type="submit">{mode === "play" ? "Take seat and play" : "Take seat and coach"}</button>
        {msg && <p className="form-status" role="status">{msg}</p>}
      </form>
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
      try {
        const res = await fetch(`tables/${tableId}/me?token=${encodeURIComponent(claim.token)}`);
        if (res.ok && live) setMe(await res.json());
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 1000);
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
