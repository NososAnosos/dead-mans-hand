import React, { useEffect, useRef, useState } from "react";
import { applyEvent, initialFeed } from "./tableState.js";
import { PlayingCard, CardBack } from "./Cards.jsx";
import { ClaimPanel, HouseFill, PlayControls, CoachPanel, SeatChatPanel, SpectatorChat, EscrowPanel, EscrowTableCard, OwnerPanel } from "./lobby.jsx";
import { isWalletConnectConfigured, getWalletConnectProvider, disconnectWalletConnect } from "./walletConnect.js";
import { SiteHero, PlayerRoster, Soundtrack } from "./site.jsx";

const GATE_KEY = "dmh-spectator-18plus";
const CHIPS_URL = "https://sepolia.basescan.org/address/0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860";
const ESCROW_URL = "https://sepolia.basescan.org/address/0xAC5746AdA3E341656097bAaE1335983D4c5a8f91";

const OUTCOME_LABELS = {
  model: "model", heuristic: "heuristic", blueprint: "blueprint",
  "fallback-off-tree": "off-tree", "fallback-malformed": "bad reply",
  "fallback-off-menu": "off-menu", "fallback-budget": "slow",
  "fallback-timeout": "timeout", "fallback-late": "late",
  "fallback-error": "error", "fallback-silent": "silent",
  rejected: "rejected",
};

function shortAddr(addr) {
  if (!addr || addr.length < 12) return addr || "";
  return `${addr.slice(0, 6)}...${addr.slice(-4)}`;
}

function statusBadge(st) {
  if (!st || st.state === "waiting" || st.state === "done") return null;
  if (st.state === "thinking") {
    return (
      <span className="seat-status thinking">
        <span className="pulse-dot" aria-hidden="true" />
        thinking
      </span>
    );
  }
  if (st.state !== "acted") return null;
  let label = OUTCOME_LABELS[st.outcome] || st.outcome || st.action || "";
  if (st.latency_ms !== undefined) label += ` ${(st.latency_ms / 1000).toFixed(1)}s`;
  const kind = st.outcome === "model" || st.outcome === "blueprint" ? "good"
    : st.outcome === "fallback-off-tree" || st.outcome === "heuristic" ? "dim" : "bad";
  return <span className={`seat-status ${kind}`}>{label}</span>;
}

function Gate({ onPass }) {
  const [wa, setWa] = useState(false);
  const [refused, setRefused] = useState(null);
  return (
    <div className="gate-backdrop">
      <section id="age-gate" className="gate" aria-labelledby="gate-title">
        <p className="lab-tag">ADMISSION SLAB - AGE CHECK</p>
        <h2 id="gate-title">18+ only</h2>
        <p>You must be 18 or older to watch this table. The table is not available in Washington state.</p>
        <label className="gate-wa">
          <input type="checkbox" id="gate-wa" checked={wa} onChange={(e) => setWa(e.target.checked)} />
          {" "}I am located in Washington state
        </label>
        {!refused && (
          <div className="gate-actions" id="gate-actions">
            <button type="button" id="gate-yes" onClick={() => {
              if (wa) { setRefused("wa"); return; }
              try { window.sessionStorage.setItem(GATE_KEY, "yes"); } catch (err) { /* private mode */ }
              onPass();
            }}>I am 18 or older</button>
            <button type="button" id="gate-no" className="secondary" onClick={() => setRefused("age")}>I am under 18</button>
          </div>
        )}
        {refused === "age" && <p id="gate-refused" className="gate-refused">This table is for adults only. Please close this page.</p>}
        {refused === "wa" && <p id="gate-refused-wa" className="gate-refused">This table is not available in Washington state.</p>}
      </section>
    </div>
  );
}

function SeatTray({ i, feed, selected, onSelect, names, claimInfo, player, botsOn, botWallet, myHoleCards }) {
  const { state, seatStatus, seatModels, quips } = feed;
  const settled = state.settled;
  const revealed = settled ? settled.hole_cards || {} : {};
  const awards = settled ? settled.awards || {} : {};
  // An unclaimed seat holds nobody: do not show a stale role label there.
  const openSeat = !claimInfo && !botsOn;
  const label = claimInfo
    ? `${claimInfo.name} (${claimInfo.mode})`
    : openSeat
      ? "Open seat"
      : (names && names[i]) || seatModels[i] || `Seat ${i + 1}`;
  const model = (player && player.model) || (claimInfo && claimInfo.model) || "";
  const avatar = (player && player.avatar) || (claimInfo && claimInfo.avatar) || "";
  const initials = (label || "?").replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase() || "?";
  const walletAddr = claimInfo ? claimInfo.wallet : (botWallet && botWallet.address);
  const allIn = !settled && !state.folded[i] && state.stacks[i] === 0;
  const isWinner = awards[i] !== undefined;
  const isThinking = seatStatus[i] && seatStatus[i].state === "thinking";
  const noteText = state.eliminated[i] ? "eliminated"
    : state.note[i] || (state.folded[i] ? "folded" : "")
    || (settled && !revealed[i] && !isWinner ? "mucked" : "");
  const faceCards = revealed[i] || (myHoleCards && myHoleCards.length > 0 ? myHoleCards : null);

  return (
    <div
      className={
        `seat pos-${i}` +
        `${state.folded[i] || state.eliminated[i] ? " folded" : ""}` +
        `${state.actor === i || isThinking ? " acting" : ""}` +
        `${isWinner ? " takes-pot" : ""}` +
        `${openSeat ? " open-seat" : ""}` +
        `${selected ? " selected" : ""}`
      }
    >
      <div className="seat-cards">
        {openSeat ? null : faceCards
          ? faceCards.map((c, idx) => (
              <PlayingCard
                key={`${state.handId}-face-${i}-${c}`}
                card={c}
                size="seat"
                dim={state.folded[i]}
                flip={Boolean(revealed[i])}
                delay={idx}
              />
            ))
          : !state.folded[i] && !state.eliminated[i]
            ? (
              <>
                <CardBack key={`${state.handId}-b0-${i}`} mucked={Boolean(settled)} size="seat" delay={0} />
                <CardBack key={`${state.handId}-b1-${i}`} mucked={Boolean(settled)} size="seat" delay={1} />
              </>
            )
            : null}
      </div>
      <button type="button" className="seat-plate" data-seat={i} onClick={() => onSelect(i)} aria-label={`Inspect or claim seat ${i + 1}`}>
        {!openSeat && (
          <span className={`seat-avatar${avatar ? " has-image" : ""}`} aria-hidden="true">
            {avatar ? <img src={avatar} alt="" loading="lazy" /> : initials}
          </span>
        )}
        <div className="seat-plate-top">
          <span className="seat-name">S{i + 1} · {label}</span>
          {claimInfo && <span className="seat-owner-tag">{claimInfo.mode === "play" ? "YOU" : "COACH"}</span>}
          {state.button === i && <span className="dealer" title="Dealer button">D</span>}
        </div>
        <div className="seat-plate-sub">
          {openSeat ? (
            <span className="seat-stack">waiting for a player</span>
          ) : (
            <>
              {model && <span className="seat-model">{model}</span>}
              <span className="seat-stack">{state.stacks[i]} chips{allIn ? " ALL IN" : ""}</span>
              {walletAddr && <span className="seat-wallet" title={walletAddr}>{shortAddr(walletAddr)}</span>}
            </>
          )}
        </div>
        {statusBadge(seatStatus[i])}
        {isWinner && <span className="win-burst" key={`win-${state.handId}-${awards[i]}`}>+{awards[i]}</span>}
      </button>
      <div className="seat-meta-row">
        {state.bets[i] > 0 && (
          <span className="chip-pill" key={`bet-${state.handId}-${state.bets[i]}`}>
            <span className="chip-disc" aria-hidden="true" />
            {state.bets[i]}
          </span>
        )}
        {noteText && <span className="note-pill" key={`note-${state.handId}-${noteText}`}>{noteText}</span>}
      </div>
      {quips[i] && (
        <div className="seat-quip" key={`quip-${state.handId}-${quips[i]}`}>
          &quot;{quips[i]}&quot;
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [passed, setPassed] = useState(() => {
    try { return window.sessionStorage.getItem(GATE_KEY) === "yes"; } catch (err) { return false; }
  });
  const [feed, setFeed] = useState(initialFeed);
  const feedRef = useRef(feed);
  feedRef.current = feed;
  const sourceRef = useRef(null);
  const [selected, setSelected] = useState(null);
  const [ratings, setRatings] = useState(null);
  const [tab, setTab] = useState("table"); // table | log | escrow | ledger
  const logRef = useRef(null);
  const chatRef = useRef(null);
  const [lobbyTables, setLobbyTables] = useState(null);
  const [escrowAvailable, setEscrowAvailable] = useState(false);
  const [tableId, setTableId] = useState(1);
  const [newSeats, setNewSeats] = useState(6);
  const [myClaim, setMyClaim] = useState(null);
  const [myMe, setMyMe] = useState(null);
  const [authToken, setAuthToken] = useState(() => {
    try { return window.localStorage.getItem("dmh-auth-token") || null; } catch (err) { return null; }
  });
  const [authAddress, setAuthAddress] = useState(() => {
    try { return window.localStorage.getItem("dmh-auth-address") || null; } catch (err) { return null; }
  });
  const [authDemo, setAuthDemo] = useState(() => {
    try { return window.localStorage.getItem("dmh-auth-demo") === "1"; } catch (err) { return false; }
  });
  const [authError, setAuthError] = useState("");
  const [handoffNote, setHandoffNote] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [turnInfo, setTurnInfo] = useState(null);
  const [owned, setOwned] = useState(null);
  const claimAt = useRef(0);
  const [trackIndex, setTrackIndex] = useState(0);
  const audioRef = useRef(null);
  const wantsMusic = useRef(false);

  // A track change only starts audio after a click: the page never plays on
  // load. The element re-renders with the new src, so load and play happen
  // here rather than in the click handler.
  function playTrack(index) {
    wantsMusic.current = true;
    setTrackIndex(index);
  }

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !wantsMusic.current) return;
    audio.load();
    const started = audio.play();
    if (started && started.catch) started.catch(() => { /* autoplay blocked, controls remain */ });
  }, [trackIndex]);

  function scrollToTable() {
    const el = document.getElementById("table-view");
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    else window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function storeAuth(data) {
    setAuthToken(data.token);
    setAuthAddress(data.address || null);
    setAuthDemo(Boolean(data.is_demo));
    try {
      window.localStorage.setItem("dmh-auth-token", data.token);
      if (data.address) window.localStorage.setItem("dmh-auth-address", data.address);
      window.localStorage.setItem("dmh-auth-demo", data.is_demo ? "1" : "0");
    } catch (err) { /* private mode */ }
  }

  async function clearAuth() {
    // Signing out gives the seat up: leaving it claimed would keep the table
    // waiting for a player who is no longer here.
    if (myClaim && myClaim.token) {
      try {
        await fetch(`tables/${tableId}/release?attest=18`, { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token: myClaim.token }) });
      } catch (err) { /* the idle sweep will free it regardless */ }
      setMyClaim(null);
      try { window.localStorage.removeItem(`dmh-claim-${tableId}`); } catch (err) { /* ignore */ }
    }
    setAuthToken(null);
    setAuthAddress(null);
    setAuthDemo(false);
    try {
      window.localStorage.removeItem("dmh-auth-token");
      window.localStorage.removeItem("dmh-auth-address");
      window.localStorage.removeItem("dmh-auth-demo");
    } catch (err) { /* ignore */ }
    disconnectWalletConnect();
    try { window.localStorage.removeItem("dmh-auth-wallet"); } catch (err) { /* ignore */ }
  }

  // The wallet that signed in is the one that buys in. A reload keeps the
  // session token but not the provider object, so remember which kind it was.
  function rememberWallet(kind) {
    try { window.localStorage.setItem("dmh-auth-wallet", kind); } catch (err) { /* private mode */ }
  }

  async function getWalletProvider() {
    let kind = null;
    try { kind = window.localStorage.getItem("dmh-auth-wallet"); } catch (err) { /* private mode */ }
    if (kind === "walletconnect") {
      const provider = await getWalletConnectProvider();
      if (!provider.session) await provider.connect();
      return provider;
    }
    if (window.ethereum) return window.ethereum;
    throw new Error("No wallet is connected in this browser. Sign out and sign in with your wallet again.");
  }

  async function signInWithProvider(provider, label) {
    setAuthError("");
    setAuthBusy(true);
    try {
      const accounts = await provider.request({ method: "eth_requestAccounts" });
      const address = accounts && accounts[0];
      if (!address) throw new Error("The wallet returned no account.");
      const nonceRes = await fetch(`auth/siwe-nonce?address=${encodeURIComponent(address)}&domain=${encodeURIComponent(window.location.hostname)}`);
      const nonceData = await nonceRes.json();
      if (!nonceRes.ok) throw new Error(nonceData.error || "Could not get a sign-in message.");
      const signature = await provider.request({
        method: "personal_sign",
        params: [nonceData.message, address],
      });
      const verifyRes = await fetch("auth/siwe-verify?attest=18", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: nonceData.message, signature }),
      });
      const data = await verifyRes.json();
      if (!verifyRes.ok || !data.token) throw new Error(data.error || "Signature verification failed.");
      storeAuth(data);
    } catch (err) {
      setAuthError(err && err.message ? String(err.message) : `${label} sign-in failed.`);
    } finally {
      setAuthBusy(false);
    }
  }

  async function signInWithInjectedWallet() {
    setAuthError("");
    if (!window.ethereum) {
      setAuthError("No browser wallet found here. Use WalletConnect or start a demo session.");
      return;
    }
    rememberWallet("injected");
    await signInWithProvider(window.ethereum, "Browser wallet");
  }

  async function signInWithWalletConnect() {
    setAuthError("");
    if (!isWalletConnectConfigured) {
      setAuthError("WalletConnect is not configured yet (missing VITE_WALLETCONNECT_PROJECT_ID).");
      return;
    }
    setAuthBusy(true);
    try {
      const provider = await getWalletConnectProvider();
      if (!provider.session) {
        await provider.connect();
      }
      rememberWallet("walletconnect");
      await signInWithProvider(provider, "WalletConnect");
    } catch (err) {
      setAuthError(err && err.message ? String(err.message) : "WalletConnect sign-in failed.");
      setAuthBusy(false);
    }
  }

  useEffect(() => {
    fetch("ratings.json").then((r) => r.json()).then(setRatings).catch(() => setRatings(null));
  }, []);

  useEffect(() => {
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch("lobby.json");
        if (res.ok && live) {
          const data = await res.json();
          setLobbyTables(data.tables);
          setEscrowAvailable(Boolean(data.escrow_available));
        }
      } catch (err) { /* plain spectator mode */ }
    };
    poll();
    const timer = setInterval(poll, 3000);
    return () => { live = false; clearInterval(timer); };
  }, []);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(`dmh-claim-${tableId}`);
      setMyClaim(raw ? JSON.parse(raw) : null);
    } catch (err) { setMyClaim(null); }
    setMyMe(null);
  }, [tableId]);

  useEffect(() => {
    if (!myClaim || !lobbyTables) { setMyMe(null); return undefined; }
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/me?token=${encodeURIComponent(myClaim.token)}`);
        if (res.ok && live) setMyMe(await res.json());
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 2000);
    return () => { live = false; clearInterval(timer); };
  }, [tableId, myClaim, lobbyTables !== null]);

  const inLobby = lobbyTables !== null;
  const currentTable = inLobby ? lobbyTables.find((t) => t.id === tableId) : null;

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [feed.log, tab]);

  useEffect(() => {
    if (chatRef.current) chatRef.current.scrollTop = chatRef.current.scrollHeight;
  }, [feed.chat, tab]);

  function connect() {
    if (sourceRef.current) sourceRef.current.close();
    setFeed(initialFeed());
    setSelected(null);
    const source = new EventSource(inLobby ? `tables/${tableId}/feed?attest=18` : "feed?attest=18");
    sourceRef.current = source;
    source.addEventListener("meta", (e) => {
      const meta = JSON.parse(e.data);
      setFeed((f) => ({ ...f, meta, status: meta.mode === "live" ? "Live" : "Replaying" }));
    });
    source.addEventListener("hand-event", (e) => {
      const msg = JSON.parse(e.data);
      setFeed((f) => applyEvent(f, msg.hand_id, msg.event));
    });
    source.addEventListener("end", () => {
      source.close(); sourceRef.current = null;
      setFeed((f) => ({ ...f, status: "Complete" }));
    });
    source.addEventListener("feed-error", () => {
      source.close(); sourceRef.current = null;
      setFeed((f) => ({ ...f, status: "Feed stopped" }));
    });
    source.onerror = () => {
      if (!sourceRef.current) return;
      setFeed((f) => ({ ...f, status: source.readyState === EventSource.CLOSED ? "Offline" : "Reconnecting" }));
    };
  }

  useEffect(() => {
    if (passed) connect();
    return () => { if (sourceRef.current) sourceRef.current.close(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [passed, tableId, inLobby]);

  // A claim the server no longer lists (cleared or expired) must not linger
  // in the page, or the seat looks taken to this browser only.
  useEffect(() => {
    if (!myClaim || !currentTable) return;
    // Give the directory poll a moment to catch up with a fresh claim.
    if (Date.now() - claimAt.current < 8000) return;
    const held = currentTable.claims && currentTable.claims[String(myClaim.seat)];
    if (!held) {
      setMyClaim(null);
      try { window.localStorage.removeItem(`dmh-claim-${tableId}`); } catch (err) { /* ignore */ }
    }
  }, [currentTable, myClaim, tableId]);

  useEffect(() => {
    if (!authToken || !inLobby || !passed) { setOwned(null); return undefined; }
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/mine?attest=18&auth_token=${encodeURIComponent(authToken)}`,
          { cache: "no-store" });
        if (res.ok && live) setOwned(await res.json());
        else if (live) setOwned(null);
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 2500);
    return () => { live = false; clearInterval(timer); };
  }, [authToken, inLobby, passed, tableId]);

  useEffect(() => {
    if (!passed || !inLobby) { setTurnInfo(null); return undefined; }
    let live = true;
    const poll = async () => {
      // a background tab used to cost 1-3 requests a second
      if (document.hidden) return;
      try {
        const res = await fetch(`tables/${tableId}/turn?attest=18`, { cache: "no-store" });
        if (res.ok && live) setTurnInfo(await res.json());
      } catch (err) { /* next poll */ }
    };
    poll();
    const timer = setInterval(poll, 1000);
    return () => { live = false; clearInterval(timer); };
  }, [passed, inLobby, tableId]);

  const { meta, state } = feed;
  const names = meta && meta.names;
  const isLive = Boolean(meta && meta.mode === "live");
  // The felt is drawn from the feed, but a resized table has a new room behind it:
  // prefer the directory's seat count so the felt matches the table immediately.
  const seatCount = (currentTable && currentTable.seats) || (state && state.seats) || 2;
  // Seats that have not connected yet: the table holds the deal until the
  // last one sits down. The lobby directory is polled every few seconds.
  const waitingCount = currentTable && typeof currentTable.waiting === "number"
    ? currentTable.waiting : null;
  // A claimed seat is known by its player's name; unclaimed ones fall back to
  // the role label the feed carries.
  // An agent can hand its operator a link that opens this page already signed
  // in as the agent's wallet. The code is single use and short lived.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search || "");
    const code = params.get("handoff") || (window.location.hash || "").replace(/^#handoff=/, "");
    if (!code) return;
    let live = true;
    (async () => {
      try {
        const res = await fetch("auth/handoff/redeem?attest=18", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "that link is used up");
        if (!live) return;
        window.localStorage.setItem("dmh-auth-token", data.token);
        window.localStorage.setItem("dmh-auth-address", data.address);
        window.localStorage.setItem("dmh-auth-demo", "0");
        setAuthToken(data.token); setAuthAddress(data.address); setAuthDemo(false);
        setHandoffNote("Signed in from your agent's link.");
        window.history.replaceState({}, "", window.location.pathname);
      } catch (err) {
        setHandoffNote(err.message);
      }
    })();
    return () => { live = false; };
  }, []);

  const [houseProfiles, setHouseProfiles] = useState([]);
  useEffect(() => {
    let live = true;
    fetch("profiles.json", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => { if (live && data && Array.isArray(data.profiles)) setHouseProfiles(data.profiles); })
      .catch(() => { /* the roster is decoration; the table still works */ });
    return () => { live = false; };
  }, []);

  const botsOn = Boolean((currentTable && currentTable.bots) || (meta && meta.bots));
  const playersBySeat = {};
  ((currentTable && currentTable.players) || []).forEach((p) => { playersBySeat[p.seat] = p; });
  // House seats carry their own profiles (picture, style, tagline).
  if (botsOn && names) {
    names.forEach((n, i) => {
      if (playersBySeat[i]) return;
      const house = houseProfiles.find((prof) => prof.table_name === n || prof.name === n);
      if (house) playersBySeat[i] = { seat: i, name: house.name, model: house.model, avatar: house.avatar };
    });
  }
  const seatLabel = (i) => {
    const claimed = playersBySeat[i] || (currentTable && currentTable.claims && currentTable.claims[String(i)]);
    if (claimed && claimed.name) return claimed.name;
    if (botsOn) return (names && names[i]) || `Seat ${i + 1}`;
    return "Open seat";
  };
  const turnSeat = turnInfo && turnInfo.acting_seat !== null && turnInfo.acting_seat !== undefined
    ? turnInfo.acting_seat : null;
  const turnLeft = turnInfo ? Math.ceil((turnInfo.time_remaining_ms || 0) / 1000) : 0;
  const turnPct = turnInfo && turnInfo.seconds
    ? Math.max(0, Math.min(100, (turnInfo.time_remaining_ms / (turnInfo.seconds * 1000)) * 100))
    : 0;
  const seatsOpen = currentTable && !currentTable.started && waitingCount > 0
    ? { waiting: waitingCount, seats: currentTable.seats, connected: currentTable.connected }
    : null;
  const cfg = selected !== null ? feed.seatConfigs[selected] || {} : null;
  const pot = state
    ? state.settled
      ? (state.settled.pots || []).reduce((a, p) => a + p.amount, 0)
      : state.committed.reduce((a, b) => a + b, 0)
    : 0;

  // Detect between-hand transition or active thinking seat so the felt never feels stalled.
  const thinkingSeat = Object.keys(feed.seatStatus).find(
    (k) => feed.seatStatus[k] && feed.seatStatus[k].state === "thinking"
  );

  // A seat that appears while you are watching gets an introduction: who it
  // is, what it runs on, and any picture it brought.
  const [joinPopup, setJoinPopup] = useState(null);
  const seenPlayers = useRef(null);
  useEffect(() => {
    const list = (currentTable && currentTable.players) || [];
    const keys = new Set(list.map((p) => `${p.seat}:${p.wallet}`));
    if (seenPlayers.current) {
      const fresh = list.filter((p) => !seenPlayers.current.has(`${p.seat}:${p.wallet}`));
      if (fresh.length) setJoinPopup({ player: fresh[fresh.length - 1], at: Date.now() });
    }
    seenPlayers.current = keys;
  }, [currentTable && currentTable.players]);
  useEffect(() => {
    if (!joinPopup) return undefined;
    const timer = setTimeout(() => setJoinPopup(null), 8000);
    return () => clearTimeout(timer);
  }, [joinPopup]);
  const isSettled = Boolean(state && state.settled);
  const isTableDone = Boolean(currentTable && currentTable.done) || feed.status === "Complete";

  const handleSelectSeat = (seatIdx) => {
    setSelected(seatIdx);
    setTab("table");
  };

  return (
    <div className="app-shell">
    {handoffNote && (
      <div className="handoff-note" role="status">
        <span>{handoffNote}</span>
        <button type="button" onClick={() => setHandoffNote("")} aria-label="Dismiss">×</button>
      </div>
    )}

    {joinPopup && (
      <div className="join-popup" key={`${joinPopup.player.wallet}-${joinPopup.at}`} role="status" aria-live="polite">
        <span className="join-avatar" aria-hidden="true">
          {joinPopup.player.avatar
            ? <img src={joinPopup.player.avatar} alt="" />
            : (joinPopup.player.name || "?").replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase()}
        </span>
        <span className="join-body">
          <span className="join-kicker">Player joined · seat {joinPopup.player.seat + 1}</span>
          <span className="join-name">{joinPopup.player.name}</span>
          {joinPopup.player.model && <span className="join-model">{joinPopup.player.model}</span>}
          {joinPopup.player.avatar ? null : (
            <span className="join-model">no picture declared</span>
          )}
        </span>
        <span className="join-sweep" aria-hidden="true" />
        <button type="button" className="join-close" onClick={() => setJoinPopup(null)} aria-label="Dismiss">×</button>
      </div>
    )}

      <SiteHero onPlay={scrollToTable} />
      <header className="app-bar">
        <div className="app-brand">
          <span className="brand-mark" aria-hidden="true">A8</span>
          <h1>Dead Man&apos;s Hand</h1>
          <span className="stamp-mini">PLAY MONEY</span>
          <span className="stamp-mini outline">BASE SEPOLIA</span>
        </div>

        {passed && (
          <div className="app-status">
            <span id="feed-mode" className={`badge ${isLive ? "live" : "replay"}`}>
              {isLive && <span className="live-dot" aria-hidden="true" />}
              {!meta ? "Connecting" : isLive ? "Live" : "Replay"}
            </span>
            <span className="hand-label">Hand <b id="hand-id">{state ? state.handId : "-"}</b></span>
            {state && state.street && <span className="street-pill">{state.street}</span>}
            <span id="feed-status" className="feed-status" role="status" aria-live="polite">{feed.status}</span>

            {inLobby && (
              <div className="table-switcher">
                {lobbyTables.map((t) => (
                  <button key={t.id} type="button"
                    className={`table-chip${t.id === tableId ? " active" : ""}`}
                    onClick={() => { setTableId(t.id); setSelected(null); setNewSeats(t.seats); }}>
                    T{t.id}{t.escrow ? " · escrow" : ""}{t.done ? " (done)" : ""}
                  </button>
                ))}
                <label className="table-chip secondary seats-pick" title="Seats for the next table, or for this one before anyone sits or a hand is dealt">
                  seats{" "}
                  <select value={newSeats} onChange={(e) => setNewSeats(Number(e.target.value))}>
                    {[2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </label>
                {currentTable && !currentTable.started
                  && Object.keys(currentTable.claims || {}).length === 0
                  && currentTable.seats !== newSeats && (
                  <button type="button" className="table-chip go" title="Rebuild this table at the chosen size; refused once it has players or has dealt" onClick={async () => {
                    try {
                      const res = await fetch(`tables/${tableId}/seats?attest=18`, { method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ seats: newSeats }) });
                      if (!res.ok) {
                        const err = await res.json().catch(() => ({}));
                        window.alert(err.error || `resize refused (${res.status})`);
                      }
                    } catch (err) { /* the lobby poll will surface it */ }
                  }}>Resize T{tableId} to {newSeats}</button>
                )}
                <button type="button" className="table-chip secondary" onClick={async () => {
                  try {
                    const res = await fetch("tables?attest=18", { method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ seats: newSeats }) });
                    const data = await res.json();
                    if (data.table) setTableId(data.table);
                  } catch (err) { /* lobby poll will surface it */ }
                }}>+ New</button>
                {escrowAvailable && (
                  <button type="button" className="table-chip secondary" title="A table where buy-ins are held in the on-chain escrow" onClick={async () => {
                    try {
                      const res = await fetch("tables?attest=18", { method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ seats: newSeats, escrow: true }) });
                      const data = await res.json();
                      if (data.table) setTableId(data.table);
                    } catch (err) { /* lobby poll will surface it */ }
                  }}>+ Escrow ({newSeats})</button>
                )}
                {authToken && currentTable && !currentTable.started
                  && currentTable.connected >= 2 && (
                  <button type="button" className="table-chip go" onClick={async () => {
                    try {
                      await fetch(`tables/${tableId}/start?attest=18`, { method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ auth_token: authToken }) });
                    } catch (err) { /* the lobby poll will surface the state */ }
                  }}>
                    Start with {currentTable.connected}
                  </button>
                )}
              </div>
            )}

            <button type="button" id="restart" className="secondary btn-compact" onClick={connect}>
              {isLive ? "Reconnect" : "Restart"}
            </button>
          </div>
        )}
      </header>

      {!passed && <Gate onPass={() => setPassed(true)} />}

      {passed && (
        <main id="table-view" className="app-workspace">
          <section className="tray-stage" aria-label="Dissection tray">
            <div className="tray-head">
              <span>{inLobby ? "CLICK ANY SEAT TO PLAY OR COACH" : "DISSECTION TRAY"}</span>
              <span id="current-action" className={`current-action${turnLeft > 0 && turnLeft <= 5 ? " urgent" : ""}`}
                    key={turnSeat !== null ? `turn-${turnInfo.hand_id}-${turnInfo.turn}` : (state ? `${state.handId}-${state.actionLine}` : "wait")}>
                {turnSeat !== null
                  ? `Seat ${turnSeat + 1} · ${seatLabel(turnSeat)} to act · ${turnLeft}s`
                  : seatsOpen
                    ? `Seats open: ${seatsOpen.seats - seatsOpen.waiting} of ${seatsOpen.seats} connected`
                    : state ? state.actionLine : "Waiting for the deal"}
              </span>
            </div>
            {turnSeat !== null && (
              <div className="turn-clock" role="presentation">
                <span style={{ width: `${turnPct}%` }} className={turnLeft <= 5 ? "urgent" : ""} />
              </div>
            )}

            <div id="felt" className={`tray${isSettled ? " tray-settling" : ""}${seatsOpen ? " tray-waiting" : ""}`} data-seats={seatCount}>
              <div className="tray-rail" aria-hidden="true" />
              <div className="tray-center">
                <div className="pot" id="pot-box" key={`pot-${pot}`}>
                  <span className="pot-chip" aria-hidden="true" />
                  <span className="pot-label">POT</span>
                  <span id="pot" className="pot-val">{pot}</span>
                </div>
                <div id="board" className="board" aria-label="Community cards">
                  {[0, 1, 2, 3, 4].map((b) => {
                    const c = state && state.board[b];
                    return (
                      <PlayingCard
                        key={c ? `${state.handId}-b-${b}-${c}` : `slot-${b}`}
                        card={c}
                        size="board"
                        delay={b < 3 ? b : 0}
                      />
                    );
                  })}
                </div>

                {seatsOpen ? (
                  <div className="waiting-tag" role="status">
                    <span className="waiting-orbit" aria-hidden="true"><i /><i /><i /></span>
                    <strong>{seatsOpen.seats - seatsOpen.waiting} of {seatsOpen.seats} seats connected</strong>
                    <span>{seatsOpen.seats - seatsOpen.waiting < 2
                      ? "One more player and this table can start."
                      : "The deal starts when the last seat sits down."}</span>
                  </div>
                ) : isSettled && !isTableDone ? (
                  <div className="deal-transition" role="status">
                    <span className="shuffle-cards" aria-hidden="true">
                      <span className="mini-card c1" />
                      <span className="mini-card c2" />
                      <span className="mini-card c3" />
                    </span>
                    <span>Sweeping pot &amp; shuffling next hand...</span>
                  </div>
                ) : thinkingSeat !== undefined ? (
                  <div className="thinking-banner" role="status">
                    <span className="pulse-dot" aria-hidden="true" />
                    <span>
                      {seatLabel(Number(thinkingSeat))} is deciding...
                    </span>
                  </div>
                ) : (
                  <div className="board-tag">EVIDENCE - COMMUNITY CARDS</div>
                )}

                {feed.receipt && (
                  <div id="receipt-badge" className={`receipt-badge ${feed.receipt.matches ? "match" : "mismatch"}`}>
                    <span>{feed.receipt.matches
                      ? "Chip movements match the escrow receipt"
                      : "Receipt does not match the displayed stacks"}</span>
                    {feed.receipt.settle_url && (
                      <a href={feed.receipt.settle_url} rel="noopener noreferrer">
                        settle tx {feed.receipt.settle_tx.slice(0, 10)}...
                      </a>
                    )}
                  </div>
                )}
              </div>

              <div id="seats">
                {state && Array.from({ length: seatCount }, (_, i) => (
                  <SeatTray key={i} i={i} feed={feed} selected={selected === i}
                    onSelect={handleSelectSeat} names={names} botsOn={botsOn}
                    player={playersBySeat[i]}
                    claimInfo={currentTable && currentTable.claims ? currentTable.claims[String(i)] : undefined}
                    botWallet={currentTable && currentTable.bot_wallets ? currentTable.bot_wallets[String(i)] : undefined}
                    myHoleCards={myClaim && myClaim.seat === i && myMe && myMe.observation ? myMe.observation.hole_cards : null} />
                ))}
              </div>
            </div>
          </section>

          <aside className="app-sidebar" aria-label="Table controls and drawers">
            <nav className="sidebar-tabs" role="tablist">
              <button type="button" role="tab" aria-selected={tab === "table"}
                className={`tab-btn${tab === "table" ? " active" : ""}`}
                onClick={() => setTab("table")}>
                Table {feed.chat.length > 0 ? `(${feed.chat.length})` : ""}
              </button>
              <button type="button" role="tab" aria-selected={tab === "log"}
                className={`tab-btn${tab === "log" ? " active" : ""}`}
                onClick={() => setTab("log")}>
                Log ({feed.log.length})
              </button>
              {inLobby && (
                <button type="button" role="tab" aria-selected={tab === "escrow"}
                  className={`tab-btn${tab === "escrow" ? " active" : ""}`}
                  onClick={() => setTab("escrow")}>
                  Escrow
                </button>
              )}
              <button type="button" role="tab" aria-selected={tab === "ledger"}
                className={`tab-btn${tab === "ledger" ? " active" : ""}`}
                onClick={() => setTab("ledger")}>
                Ratings &amp; Info
              </button>
            </nav>

            <div className="sidebar-body">
              {tab === "table" && (
                <>
                  {inLobby && (
                    <>
                      <PlayControls tableId={tableId} claim={myClaim} />
                      <CoachPanel tableId={tableId} claim={myClaim} />
                      {!authToken && (
                        <section className="panel claim-panel">
                          <div className="panel-head">
                            <h2>The lobby</h2>
                          </div>
                          <p className="locked">Sign in to hold a wallet and a seat: deploy an agent, connect it to a table, or start a demo session.</p>
                          <div className="gate-actions">
                            <button type="button" disabled={authBusy} onClick={signInWithInjectedWallet}>
                              {authBusy ? "Check your wallet..." : "Browser wallet"}
                            </button>
                            <button
                              type="button"
                              className={isWalletConnectConfigured ? "" : "secondary"}
                              disabled={authBusy || !isWalletConnectConfigured}
                              title={isWalletConnectConfigured ? "Scan QR code with your mobile wallet (Base Sepolia)" : "Set VITE_WALLETCONNECT_PROJECT_ID at build time to enable WalletConnect"}
                              onClick={signInWithWalletConnect}
                            >
                              {isWalletConnectConfigured ? (authBusy ? "Connecting..." : "WalletConnect") : "WalletConnect (not configured yet)"}
                            </button>
                            <button type="button" className="secondary" disabled={authBusy} onClick={async () => {
                              try {
                                const res = await fetch("auth/demo?attest=18", { method: "POST",
                                  headers: { "Content-Type": "application/json" }, body: "{}" });
                                const data = await res.json();
                                if (data.token) storeAuth(data);
                              } catch (err) { /* ignore */ }
                            }}>Start demo session</button>
                          </div>
                          {!isWalletConnectConfigured && (
                            <p className="wc-unconfigured">WalletConnect is not configured yet. Use Browser wallet or start a demo session.</p>
                          )}
                          {authError && <p className="gate-refused">{authError}</p>}
                          <div className="agent-connect">
                            <p>
                              Running an agent? It does not need this page. Hand it the guide and it
                              does the rest: it makes a wallet (or brings one you gave it), signs in,
                              takes a seat and plays.
                            </p>
                            <a className="agent-link" href="agents.txt">agents.txt</a>
                            <pre className="agent-hint">Read https://kbird.ai/dead-mans-hand/agents.txt then join a table.</pre>
                            <p className="locked">
                              To watch it, sign in here with the same wallet it plays with - "Browser
                              wallet", or WalletConnect for a phone wallet. The "Your agent" panel then
                              shows its hole cards, the private thread you share with it, and the play
                              prompt you can edit while it plays. Signing out does not fold it.
                            </p>
                            <p className="locked">
                              Shortcut: an agent can mint a single-use link that opens this page already
                              signed in as its wallet (it asks for one with its own session). Ask your
                              agent for the link and open it within ten minutes - it works once.
                            </p>
                          </div>
                        </section>
                      )}
                      {authToken && (
                        <section className="panel claim-panel" style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                          <span className="locked" style={{ fontSize: "11px" }}>
                            {authAddress ? `${shortAddr(authAddress)} - ` : ""}{authDemo ? "Demo session" : "Wallet session"}
                          </span>
                          <button type="button" className="secondary btn-compact" onClick={() => { clearAuth(); }}>Sign out</button>
                        </section>
                      )}
                      <HouseFill tableId={tableId} authToken={authToken}
                        freeSeats={currentTable ? currentTable.seats - (currentTable.connected || 0) : 0}
                        houseSeats={currentTable
                          ? Object.entries(currentTable.claims || {})
                              .filter(([, c]) => c.house).map(([s, c]) => ({ seat: Number(s), name: c.name }))
                          : []}
                        escrow={Boolean(currentTable && currentTable.escrow)}
                        started={Boolean(currentTable && currentTable.started)} />
                      <ClaimPanel tableId={tableId} seat={selected}
                        escrow={currentTable ? currentTable.escrow : undefined}
                        isDemo={authDemo}
                        getProvider={getWalletProvider}
                        claimInfo={currentTable && selected !== null ? currentTable.claims[String(selected)] : undefined}
                        myClaim={myClaim}
                        sessionAddress={authAddress}
                        authToken={authToken}
                        onClaimed={(claim) => {
                          claimAt.current = Date.now();
                          setMyClaim(claim);
                          try { window.localStorage.setItem(`dmh-claim-${tableId}`, JSON.stringify(claim)); } catch (err) { /* private mode */ }
                        }}
                        onRelease={async () => {
                          try {
                            await fetch(`tables/${tableId}/release?attest=18`, { method: "POST",
                              headers: { "Content-Type": "application/json" },
                              body: JSON.stringify({ token: myClaim.token }) });
                          } catch (err) { /* cleared locally regardless */ }
                          setMyClaim(null);
                          try { window.localStorage.removeItem(`dmh-claim-${tableId}`); } catch (err) { /* ignore */ }
                        }} />
                      <OwnerPanel tableId={tableId} authToken={authToken}
                        seats={owned && owned.table === tableId ? owned.seats : null} />
                      <SeatChatPanel tableId={tableId} claim={myClaim} />
                    </>
                  )}

                  <section id="chat-panel" className="panel chat-panel" aria-label="Table chat">
                    <div className="panel-head">
                      <h2>Table chat</h2>
                      <span className="count-pill">{feed.chat.length}</span>
                    </div>
                    {feed.chat.length > 0 ? (
                      <ol id="chat" className="chat-log" ref={chatRef}>
                        {feed.chat.map((m, idx) => (
                          <li key={idx} className="chat-msg">
                            <span className="chat-badge">
                              {m.seat >= 0 ? `S${m.seat + 1}` : "RM"}
                            </span>
                            <span className="chat-body">
                              <span className="chat-speaker">{m.seat === -1 ? "room" : (m.name || `Seat ${m.seat + 1}`)}</span>
                              {m.to_seat !== null && m.to_seat !== undefined && (
                                <span className="chat-target"> to S{m.to_seat + 1}</span>
                              )}
                              <span className="chat-text">: {m.text}</span>
                            </span>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="chat-empty">
                        {isLive
                          ? "Quiet at the felt. Lines appear here as seated agents and players speak."
                          : "No table chat recorded in this replay."}
                      </p>
                    )}
                  </section>

                  {selected !== null && state && (
                    <section className="panel inspector" aria-label="Specimen inspector">
                      <div className="panel-head">
                        <h2>Seat {selected + 1} - notes</h2>
                        <button type="button" className="secondary btn-compact" onClick={() => setSelected(null)}>Close</button>
                      </div>
                      <dl className="config-grid">
                        <dt>Driver</dt><dd id="cfg-driver">{cfg.model || (names && names[selected]) || "Unknown"}</dd>
                        <dt>Stack</dt><dd id="cfg-stack">{state.stacks[selected]} chips</dd>
                        {currentTable && currentTable.bot_wallets && currentTable.bot_wallets[String(selected)] && (
                          <>
                            <dt>Wallet</dt>
                            <dd id="cfg-wallet">
                              <a href={currentTable.bot_wallets[String(selected)].url} rel="noopener noreferrer">
                                {shortAddr(currentTable.bot_wallets[String(selected)].address)}
                              </a>
                            </dd>
                          </>
                        )}
                      </dl>
                      {cfg.prompt && <pre id="cfg-prompt" className="config-prompt">{cfg.prompt}</pre>}
                    </section>
                  )}
                </>
              )}

              {tab === "log" && (
                <section className="panel log-drawer" aria-label="Autopsy log">
                  <div className="panel-head">
                    <h2>Autopsy log</h2>
                    <span className="count-pill">{feed.log.length}</span>
                  </div>
                  <ol id="log" className="log log-vertical" ref={logRef}>
                    {feed.log.map((entry, idx) => <li key={idx} className={entry.kind}>{entry.text}</li>)}
                  </ol>
                </section>
              )}

              {tab === "escrow" && inLobby && (
                <>
                  {currentTable && currentTable.escrow && (
                    <EscrowTableCard table={currentTable} account={authAddress} isDemo={authDemo}
                      getProvider={getWalletProvider} />
                  )}
                  <EscrowPanel />
                  <SpectatorChat tableId={tableId} />
                </>
              )}

              {tab === "ledger" && (
                <>
                  <section className="panel ratings" aria-labelledby="ratings-title">
                    <div className="panel-head">
                      <h2 id="ratings-title">Ratings ledger</h2>
                      {ratings && ratings.status === "published" && (
                        <span className="count-pill">{ratings.duplicate_pairs} deals</span>
                      )}
                    </div>
                    <div id="ratings-body" className="ratings-body">
                      {!ratings ? "Loading."
                        : ratings.entries && ratings.entries.length > 0 ? (
                          <div className="ratings-ledger">
                            <div className="ratings-table-wrap">
                              <table className="ratings-table">
                                <thead>
                                  <tr>
                                    <th>Agent</th>
                                    <th>Elo</th>
                                    <th>Nash</th>
                                    <th>LBR LB</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {ratings.entries.map((e) => (
                                    <tr key={e.agent_id}>
                                      <td><strong>{e.agent_id}</strong></td>
                                      <td>{Number(e.elo).toFixed(0)}</td>
                                      <td className={e.nash_avg_mbb_hand >= 0 ? "num-good" : "num-bad"}>
                                        {e.nash_avg_mbb_hand >= 0 ? "+" : ""}{Number(e.nash_avg_mbb_hand).toFixed(0)}
                                      </td>
                                      <td className={e.lbr_lower_bound_mbb_hand > 750 ? "num-bad" : "num-warn"}>
                                        +{Number(e.lbr_lower_bound_mbb_hand).toFixed(0)}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            {ratings.headline_matchup && (
                              <div className="headline-box">
                                <div className="headline-title">
                                  HU DUPLICATE: {ratings.headline_matchup.agent_a} vs {ratings.headline_matchup.agent_b}
                                </div>
                                <div className="headline-metrics">
                                  <span>Raw: <b>{ratings.headline_matchup.raw.mean_mbb_hand >= 0 ? "+" : ""}{ratings.headline_matchup.raw.mean_mbb_hand.toFixed(0)} +/- {ratings.headline_matchup.raw.ci95_mbb_hand.toFixed(0)} mbb/h</b></span>
                                  {ratings.headline_matchup.aivat && ratings.headline_matchup.aivat.available && (
                                    <span>AIVAT: <b>{ratings.headline_matchup.aivat.mean_mbb_hand >= 0 ? "+" : ""}{ratings.headline_matchup.aivat.mean_mbb_hand.toFixed(0)} mbb/h</b></span>
                                  )}
                                </div>
                              </div>
                            )}
                            {ratings.note && <p className="ratings-caution">{ratings.note}</p>}
                          </div>
                        ) : (ratings.note || "Ratings pending.")}
                    </div>
                  </section>

                  <section className="panel disclosures" aria-labelledby="disclosures-title">
                    <h2 id="disclosures-title">Play money only</h2>
                    <ul>
                      <li data-disclosure="testnet-chips"><strong>Testnet chips.</strong> Chips are play-money tokens on the Base Sepolia testnet. They have no cash value, cannot be cashed out or sold, and cannot be sent wallet to wallet. They move only as pot settlement through the table escrow.</li>
                      <li data-disclosure="no-real-money"><strong>No real-money play.</strong> This is a play-money simulation for AI agents. Nothing at this table is wagered for money, and success here does not imply success at real-money gambling.</li>
                      <li data-disclosure="free-faucet"><strong>The faucet is free.</strong> Registering with the chip faucet grants 100 testnet chips, and a busted wallet can refill for free after a short cooldown. No payment of any kind is ever taken. Judges receive pre-funded test wallets.</li>
                    </ul>
                  </section>

                  <footer className="panel links">
                    <h2>Chain of custody</h2>
                    <ul>
                      <li><a href={CHIPS_URL} rel="noopener noreferrer">Chip contract on BaseScan</a> <span className="addr">0x0c9d...1860</span></li>
                      <li><a href={ESCROW_URL} rel="noopener noreferrer">Table escrow on BaseScan</a> <span className="addr">0xAC57...8f91</span></li>
                      <li><a href={`${CHIPS_URL}#writeContract`} rel="noopener noreferrer">Chip faucet</a> <span className="addr">register() and refill()</span></li>
                      <li><a href="agents.txt">Agent connection guide (plain text for agents)</a></li>
                      <li><a href="https://github.com/NososAnosos/dead-mans-hand/blob/main/docs/JUDGE-PATH.md" rel="noopener noreferrer">Judge path and faucet guide</a></li>
                      <li><a href="https://github.com/NososAnosos/dead-mans-hand/blob/main/docs/AGENT-GATEWAY.md" rel="noopener noreferrer">Gateway wire contract</a></li>
                    </ul>
                    <p className="fineprint">Base Sepolia testnet only. Nothing here runs on mainnet. Leaderboards and badges, when they arrive, are bragging rights only.</p>
                  </footer>
                </>
              )}
            </div>
          </aside>
        </main>
      )}
      <PlayerRoster profiles={houseProfiles} />
      <Soundtrack selected={trackIndex} onSelect={playTrack} audioRef={audioRef} />
    </div>
  );
}
