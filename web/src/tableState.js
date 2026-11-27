// Table state derived only from public feed events. Same projection the
// old vanilla page used: call and all-in amounts are computed from street
// totals, hole cards appear only when settlement tables them, and the
// observer hole-cards event is kept apart until X-ray is switched on.

export const SUITS = { s: "\u2660", h: "\u2665", d: "\u2666", c: "\u2663" };

export function cardText(card) {
  const rank = card.charAt(0) === "T" ? "10" : card.charAt(0);
  return rank + SUITS[card.charAt(1)];
}

const zeros = (n) => Array.from({ length: n }, () => 0);

function freshHand(handId, deal) {
  const n = deal.stacks.length;
  return {
    handId,
    seats: n,
    button: deal.button,
    stacks: deal.stacks.slice(),
    bets: zeros(n),
    committed: zeros(n),
    folded: deal.stacks.map((s) => s === 0),
    eliminated: deal.stacks.map((s) => s === 0),
    board: [],
    street: "preflop",
    currentBet: 0,
    actor: null,
    note: {},
    settled: null,
    actionLine: "Specimen seated. Cards are in the air.",
  };
}

function put(state, seat, amount) {
  const paid = Math.max(0, Math.min(amount, state.stacks[seat]));
  state.stacks[seat] -= paid;
  state.bets[seat] += paid;
  state.committed[seat] += paid;
  state.currentBet = Math.max(state.currentBet, state.bets[seat]);
  return paid;
}

function describeAction(state, ev, paid) {
  switch (ev.action) {
    case "fold": return "folds";
    case "check": return "checks";
    case "call": return `calls ${paid}`;
    case "bet_to": return `bets ${ev.amount}`;
    case "raise_to": return `raises to ${ev.amount}`;
    case "all_in": return `all in for ${state.bets[ev.seat]}`;
    default: return ev.action;
  }
}

export function initialFeed() {
  return {
    meta: null,
    state: null,
    observerCards: null,
    seatStatus: {},
    seatModels: {},
    seatConfigs: {},
    quips: {},
    log: [],
    chat: [],
    receipt: null,
    status: "Connecting",
  };
}

function pushLog(feed, text, kind = "") {
  feed.log = [...feed.log.slice(-299), { text, kind }];
}

// Applies one feed event; mutates a draft copy owned by the caller.
export function applyEvent(feed, handId, ev) {
  const next = { ...feed };
  if (ev.type === "chat") {
    next.chat = [...feed.chat.slice(-299), { handId, ...ev }];
    if (feed.state && feed.state.handId === handId && ev.seat >= 0) {
      next.quips = { ...feed.quips, [ev.seat]: ev.text };
    }
    return next;
  }
  if (ev.type === "deal") {
    const state = freshHand(handId, ev);
    next.state = state;
    next.observerCards = null;
    next.seatStatus = {};
    next.quips = {};
    next.receipt = null;
    pushLog(next, `Hand ${handId}: ${state.seats} specimens, button seat ${ev.button + 1}` +
      (ev.blinds ? `, blinds ${ev.blinds[0]}/${ev.blinds[1]}` : ""), "hand-start");
    return next;
  }
  if (!feed.state || feed.state.handId !== handId) return next;
  const state = { ...feed.state, note: { ...feed.state.note } };
  next.state = state;
  let text;
  switch (ev.type) {
    case "hole-cards":
      next.observerCards = ev.cards;
      break;
    case "seat-status": {
      if (ev.model) next.seatModels = { ...feed.seatModels, [ev.seat]: ev.model };
      const prev = { ...(feed.seatConfigs[ev.seat] || {}) };
      for (const k of ["model", "role", "name", "prompt", "chat", "model_port"]) {
        if (ev[k] !== undefined) prev[k] = ev[k];
      }
      next.seatConfigs = { ...feed.seatConfigs, [ev.seat]: prev };
      if (!ev.hand_id || ev.hand_id === state.handId) {
        next.seatStatus = { ...feed.seatStatus, [ev.seat]: ev };
      }
      break;
    }
    case "blind": {
      const s = { ...state, stacks: state.stacks.slice(), bets: state.bets.slice(), committed: state.committed.slice() };
      put(s, ev.seat, ev.amount);
      s.note[ev.seat] = `posts blind ${ev.amount}`;
      s.actor = ev.seat;
      s.actionLine = `Seat ${ev.seat + 1} posts blind ${ev.amount}`;
      next.state = s;
      pushLog(next, `Seat ${ev.seat + 1} posts blind ${ev.amount}`);
      break;
    }
    case "action": {
      const s = { ...state, stacks: state.stacks.slice(), bets: state.bets.slice(),
                  committed: state.committed.slice(), folded: state.folded.slice() };
      let paid = 0;
      if (ev.action === "fold") s.folded[ev.seat] = true;
      else if (ev.action === "call") paid = put(s, ev.seat, s.currentBet - s.bets[ev.seat]);
      else if (ev.action === "bet_to" || ev.action === "raise_to") paid = put(s, ev.seat, ev.amount - s.bets[ev.seat]);
      else if (ev.action === "all_in") paid = put(s, ev.seat, s.stacks[ev.seat]);
      text = describeAction(s, ev, paid);
      const fallback = ev.source && ev.source !== "agent";
      if (fallback) text += ev.source === "timeout" ? " (timeout fallback)" : " (invalid-action fallback)";
      s.note[ev.seat] = text;
      s.actor = ev.seat;
      s.actionLine = `Seat ${ev.seat + 1} ${text}`;
      next.state = s;
      pushLog(next, `Seat ${ev.seat + 1} ${text}`, fallback ? "fallback" : "");
      break;
    }
    case "board": {
      const s = { ...state, board: state.board.concat(ev.cards), street: ev.street,
                  bets: zeros(state.seats), currentBet: 0, note: {}, actor: null };
      s.actionLine = `${ev.street}: ${ev.cards.map(cardText).join(" ")}`;
      next.state = s;
      pushLog(next, `${ev.street}: ${ev.cards.map(cardText).join(" ")}`);
      break;
    }
    case "settled": {
      const s = { ...state, settled: ev, stacks: ev.stacks.slice(), board: ev.board.slice(),
                  bets: zeros(state.seats), street: "settled", note: {} };
      const awards = ev.awards || {};
      const winners = Object.keys(awards).map(Number).sort((a, b) => a - b);
      const shown = Object.keys(ev.hole_cards || {}).length > 0;
      winners.forEach((seat) => { s.note[seat] = `takes ${awards[seat]}`; });
      text = winners.map((seat) => `Seat ${seat + 1} takes ${awards[seat]}`).join(", ");
      text += shown ? " at showdown" : " uncontested";
      s.actor = winners.length === 1 ? winners[0] : null;
      s.actionLine = text;
      next.state = s;
      pushLog(next, text, "settle");
      Object.keys(ev.hole_cards || {}).forEach((seat) => {
        pushLog(next, `Seat ${Number(seat) + 1} shows ${ev.hole_cards[seat].map(cardText).join(" ")}`);
      });
      break;
    }
    case "receipt": {
      if (state.settled) {
        const displayed = state.stacks;
        const matches = ev.payouts.length === displayed.length &&
          ev.payouts.every((p, i) => p === displayed[i]);
        next.receipt = { ...ev, matches };
        pushLog(next, matches ? `Escrow receipt matches the table (chain ${ev.chain_id})`
                              : "Escrow receipt MISMATCH", matches ? "receipt" : "receipt-bad");
      }
      break;
    }
    default:
      break;
  }
  return next;
}
