/* Dead Man's Hand spectator: renders the public event feed (/feed, server-sent
   events). Read-only: this script only opens an EventSource on the same origin.
   It never posts, holds no seat credentials, and shows hole cards only when a
   settlement event tables them. */
(function () {
  "use strict";

  var GATE_KEY = "dmh-spectator-18plus";
  // Seat index -> position class around the oval (pos-0 bottom center, clockwise).
  var LAYOUTS = {
    2: [0, 3],
    3: [0, 2, 4],
    4: [1, 2, 4, 5],
    5: [0, 1, 2, 4, 5],
    6: [0, 1, 2, 3, 4, 5]
  };
  var TOP_POSITIONS = { 2: true, 3: true, 4: true };
  var SUITS = { s: "♠", h: "♥", d: "♦", c: "♣" };
  var MAX_LOG = 300;

  var source = null;
  var names = null;
  var state = null;
  var observerCards = null;
  var seatStatus = {};
  var seatModels = {};
  var seatQuip = {};
  var seatConfigs = {};
  var isOmniscient = false;
  var inspectedSeat = null;

  function $(id) { return document.getElementById(id); }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function seatLabel(seat) { return "Seat " + (seat + 1); }

  function zeros(n) { var a = []; for (var i = 0; i < n; i++) a.push(0); return a; }
  function falses(n) { var a = []; for (var i = 0; i < n; i++) a.push(false); return a; }
  function sum(list) { return list.reduce(function (a, b) { return a + b; }, 0); }

  // ---- table state, derived only from public events ----

  function freshHand(handId, deal) {
    var n = deal.stacks.length;
    return {
      handId: handId,
      seats: n,
      button: deal.button,
      stacks: deal.stacks.slice(),
      bets: zeros(n),
      committed: zeros(n),
      folded: deal.stacks.map(function (s) { return s === 0; }),
      eliminated: deal.stacks.map(function (s) { return s === 0; }),
      board: [],
      street: "preflop",
      currentBet: 0,
      actor: null,
      note: {},
      settled: null
    };
  }

  function put(seat, amount) {
    amount = Math.max(0, Math.min(amount, state.stacks[seat]));
    state.stacks[seat] -= amount;
    state.bets[seat] += amount;
    state.committed[seat] += amount;
    state.currentBet = Math.max(state.currentBet, state.bets[seat]);
    return amount;
  }

  function describeAction(ev, paid) {
    switch (ev.action) {
      case "fold": return "folds";
      case "check": return "checks";
      case "call": return "calls " + paid;
      case "bet_to": return "bets " + ev.amount;
      case "raise_to": return "raises to " + ev.amount;
      case "all_in": return "all in for " + state.bets[ev.seat];
      default: return ev.action;
    }
  }

  function speakerLabel(seat, explicitName) {
    return explicitName || (names && names[seat]) || seatModels[seat] || seatLabel(seat);
  }

  function addChat(handId, ev) {
    $("chat-panel").hidden = false;
    var list = $("chat");
    var item = el("li", "chat-msg");
    item.appendChild(el("span", "chat-speaker", speakerLabel(ev.seat, ev.name)));
    if (ev.to_seat !== null && ev.to_seat !== undefined) {
      item.appendChild(el("span", "chat-target", " -> " + speakerLabel(ev.to_seat)));
    }
    item.appendChild(el("span", "chat-text", ": " + ev.text));
    list.appendChild(item);
    while (list.children.length > MAX_LOG) list.removeChild(list.firstChild);
    $("chat-panel").scrollTop = $("chat-panel").scrollHeight;
    if (state && state.handId === handId) seatQuip[ev.seat] = ev.text;
  }

  function apply(handId, ev) {
    if (ev.type === "chat") {
      addChat(handId, ev);
      return;
    }
    if (ev.type === "deal") {
      state = freshHand(handId, ev);
      observerCards = null;
      seatStatus = {};
      seatQuip = {};
      $("receipt-badge").hidden = true;
      log("Hand " + handId + ": " + state.seats + " seats, button " + seatLabel(ev.button) +
        (ev.blinds ? ", blinds " + ev.blinds[0] + "/" + ev.blinds[1] : ""), "hand-start");
      setAction(null, "Cards are in the air");
      return;
    }
    if (!state || state.handId !== handId) return; // wait for the next deal
    var text;
    switch (ev.type) {
      case "hole-cards":
        observerCards = ev.cards;
        break;
      case "seat-status":
        if (ev.model) seatModels[ev.seat] = ev.model;
        var prev = seatConfigs[ev.seat] || {};
        ["model", "role", "name", "prompt", "chat", "model_port"].forEach(function (k) {
          if (ev[k] !== undefined) prev[k] = ev[k];
        });
        seatConfigs[ev.seat] = prev;
        if (!ev.hand_id || ev.hand_id === state.handId) seatStatus[ev.seat] = ev;
        break;
      case "blind":
        put(ev.seat, ev.amount);
        text = "posts blind " + ev.amount;
        state.note[ev.seat] = text;
        setAction(ev.seat, seatLabel(ev.seat) + " " + text);
        log(seatLabel(ev.seat) + " " + text);
        break;
      case "action":
        var paid = 0;
        if (ev.action === "fold") state.folded[ev.seat] = true;
        else if (ev.action === "call") paid = put(ev.seat, state.currentBet - state.bets[ev.seat]);
        else if (ev.action === "bet_to" || ev.action === "raise_to") paid = put(ev.seat, ev.amount - state.bets[ev.seat]);
        else if (ev.action === "all_in") paid = put(ev.seat, state.stacks[ev.seat]);
        text = describeAction(ev, paid);
        var fallback = ev.source && ev.source !== "agent";
        if (fallback) text += ev.source === "timeout" ? " (timeout fallback)" : " (invalid-action fallback)";
        state.note[ev.seat] = text;
        setAction(ev.seat, seatLabel(ev.seat) + " " + text);
        log(seatLabel(ev.seat) + " " + text, fallback ? "fallback" : "");
        break;
      case "board":
        state.board = state.board.concat(ev.cards);
        state.street = ev.street;
        state.bets = zeros(state.seats);
        state.currentBet = 0;
        state.note = {};
        setAction(null, cap(ev.street) + ": " + ev.cards.map(cardText).join(" "));
        log(cap(ev.street) + ": " + ev.cards.map(cardText).join(" "));
        break;
      case "settled":
        state.settled = ev;
        state.stacks = ev.stacks.slice();
        state.board = ev.board.slice();
        state.bets = zeros(state.seats);
        state.street = "settled";
        state.note = {};
        var awards = ev.awards || {};
        var winners = Object.keys(awards).map(Number).sort(function (a, b) { return a - b; });
        var shown = Object.keys(ev.hole_cards || {}).length > 0;
        winners.forEach(function (seat) { state.note[seat] = "takes " + awards[seat]; });
        text = winners.map(function (seat) { return seatLabel(seat) + " takes " + awards[seat]; }).join(", ");
        text += shown ? " at showdown" : " uncontested";
        setAction(winners.length === 1 ? winners[0] : null, text);
        log(text, "settle");
        Object.keys(ev.hole_cards || {}).forEach(function (seat) {
          log(seatLabel(Number(seat)) + " shows " + ev.hole_cards[seat].map(cardText).join(" "));
        });
        break;
      case "receipt":
        showReceipt(ev);
        break;
    }
  }

  // The on-chain settlement receipt, matched to this hand by the feed. The
  // payouts in the receipt must equal the settled stacks the table displayed.
  function showReceipt(ev) {
    if (!state || !state.settled) return;
    var displayed = state.stacks;
    var matches = ev.payouts.length === displayed.length &&
      ev.payouts.every(function (p, i) { return p === displayed[i]; });
    var badge = $("receipt-badge");
    badge.hidden = false;
    badge.textContent = "";
    badge.className = "receipt-badge " + (matches ? "match" : "mismatch");
    badge.appendChild(el("span", "", matches
      ? "Chip movements match the escrow receipt"
      : "Receipt does not match the displayed stacks"));
    if (ev.settle_url) {
      var link = el("a", "", "settle tx " + ev.settle_tx.slice(0, 10) + "…");
      link.href = ev.settle_url;
      link.rel = "noopener noreferrer";
      badge.appendChild(link);
    }
    log(matches ? "Escrow receipt matches the table (chain " + ev.chain_id + ")"
                : "Escrow receipt MISMATCH", matches ? "receipt" : "receipt-bad");
  }

  function cap(word) { return word.charAt(0).toUpperCase() + word.slice(1); }

  // Observer side-channel: what each seat's driver is doing right now.
  var OUTCOME_LABELS = {
    "model": "model", "heuristic": "heuristic", "blueprint": "blueprint",
    "fallback-off-tree": "off-tree fallback",
    "fallback-malformed": "bad answer, fallback",
    "fallback-off-menu": "off-menu answer, fallback",
    "fallback-budget": "too slow, fallback",
    "fallback-timeout": "too slow, fallback",
    "fallback-late": "too late, fallback",
    "fallback-error": "model error, fallback",
    "fallback-silent": "no response, fallback",
    "rejected": "rejected action"
  };

  function statusBadge(st) {
    if (!st || st.state === "waiting" || st.state === "done") return null;
    if (st.state === "thinking") return el("span", "seat-status thinking", "thinking…");
    if (st.state !== "acted") return null;
    var label = OUTCOME_LABELS[st.outcome] || st.outcome || st.action || "";
    if (st.latency_ms !== undefined) label += " · " + (st.latency_ms / 1000).toFixed(1) + "s";
    var kind = st.outcome === "model" || st.outcome === "blueprint" ? "good"
      : st.outcome === "fallback-off-tree" || st.outcome === "heuristic" ? "dim" : "bad";
    return el("span", "seat-status " + kind, label);
  }

  function cardText(card) {
    var rank = card.charAt(0) === "T" ? "10" : card.charAt(0);
    return rank + SUITS[card.charAt(1)];
  }

  function setAction(seat, text) {
    state.actor = seat;
    $("current-action").textContent = text;
  }

  // ---- rendering ----

  function cardNode(card, extra) {
    var rank = card.charAt(0);
    var suit = card.charAt(1);
    var node = el("span", "card" + (suit === "h" || suit === "d" ? " red" : "") +
      (rank === "A" || rank === "8" ? " omen" : "") + (extra ? " " + extra : ""));
    node.setAttribute("aria-label", card);
    node.appendChild(el("span", "rank", rank === "T" ? "10" : rank));
    node.appendChild(el("span", "suit", SUITS[suit]));
    return node;
  }

  function render() {
    if (!state) return;
    var n = state.seats;
    var settled = state.settled;
    var revealed = settled ? settled.hole_cards || {} : {};
    var awards = settled ? settled.awards || {} : {};

    $("hand-id").textContent = state.handId;
    $("street").textContent = state.street;
    var felt = $("felt");
    felt.setAttribute("data-seats", String(n));

    var potBox = $("pot-box");
    if (settled) {
      var total = (settled.pots || []).reduce(function (a, p) { return a + p.amount; }, 0);
      $("pot").textContent = String(total);
      potBox.classList.add("awarded");
    } else {
      $("pot").textContent = String(sum(state.committed));
      potBox.classList.remove("awarded");
    }

    var board = $("board");
    board.textContent = "";
    for (var b = 0; b < 5; b++) {
      board.appendChild(b < state.board.length ? cardNode(state.board[b]) : el("span", "card slot"));
    }

    var layout = LAYOUTS[n] || LAYOUTS[6];
    var seats = $("seats");
    seats.textContent = "";
    for (var i = 0; i < n; i++) {
      var pos = layout[i];
      var seat = el("div", "seat pos-" + pos + (TOP_POSITIONS[pos] ? " top" : ""));
      seat.setAttribute("data-seat", String(i));
      if (state.eliminated && state.eliminated[i]) seat.classList.add("eliminated");
      else if (state.folded[i]) seat.classList.add("folded");
      if (state.actor === i) seat.classList.add("acting");
      if (seatStatus[i] && seatStatus[i].state === "thinking") seat.classList.add("thinking");
      if (awards[i] !== undefined) seat.classList.add("winner");

      var cards = el("div", "seat-cards");
      if (observerCards && observerCards[i]) {
        // Observer view: every hand face up; dimmed once folded or mucked.
        var dim = state.folded[i] || (settled && !revealed[i]);
        observerCards[i].forEach(function (c) { cards.appendChild(cardNode(c, dim ? "mucked" : "observer")); });
      } else if (revealed[i]) {
        revealed[i].forEach(function (c) { cards.appendChild(cardNode(c)); });
      } else if (!state.folded[i]) {
        // Face down; after settlement an untabled hand stays mucked.
        cards.appendChild(el("span", "card back" + (settled ? " mucked" : "")));
        cards.appendChild(el("span", "card back" + (settled ? " mucked" : "")));
      }

      var plate = el("div", "seat-plate");
      plate.tabIndex = 0;
      plate.setAttribute("role", "button");
      plate.setAttribute("data-seat", String(i));
      plate.setAttribute("aria-label", "Inspect " + speakerLabel(i));
      plate.appendChild(el("span", "seat-name", seatLabel(i)));
      plate.appendChild(el("span", "seat-role", (names && names[i]) || seatModels[i] || ""));
      if (names && names[i] && seatModels[i] && seatModels[i] !== names[i]) {
        plate.appendChild(el("span", "seat-model", seatModels[i]));
      }
      var allIn = !settled && !state.folded[i] && state.stacks[i] === 0;
      plate.appendChild(el("span", "seat-stack", state.stacks[i] + " chips" + (allIn ? " · all in" : "")));
      if (state.button === i) plate.appendChild(el("span", "dealer", "D"));
      var statusNode = statusBadge(seatStatus[i]);
      if (statusNode) plate.appendChild(statusNode);

      var bet = el("div", "seat-bet", state.bets[i] > 0 ? state.bets[i] : "");
      var noteText = (state.eliminated && state.eliminated[i])
        ? "eliminated"
        : (state.note[i] || (state.folded[i] ? "folded" : ""));
      if (settled && !revealed[i] && !state.folded[i] && awards[i] === undefined) noteText = "mucked";
      var note = el("div", "seat-note", noteText);

      // Bottom seats stack bet, cards, plate, note downward from the felt;
      // top seats reverse it (CSS .top) so the bet still faces the center.
      seat.appendChild(bet);
      seat.appendChild(cards);
      seat.appendChild(plate);
      seat.appendChild(note);
      if (seatQuip[i]) seat.appendChild(el("div", "seat-quip", '"' + seatQuip[i] + '"'));
      seats.appendChild(seat);
    }
    renderRoster(n);
    if (inspectedSeat !== null) renderSeatModal();
  }

  function renderRoster(n) {
    var roster = $("roster");
    if (!roster) return;
    roster.textContent = "";
    for (var i = 0; i < n; i++) {
      var chip = el("button", "roster-chip", seatLabel(i) + " · " + speakerLabel(i));
      chip.type = "button";
      chip.setAttribute("data-seat", String(i));
      if (seatStatus[i] && seatStatus[i].state === "thinking") chip.classList.add("thinking");
      if (inspectedSeat === i) chip.classList.add("active");
      roster.appendChild(chip);
    }
  }

  function statusSummary(st) {
    if (!st || st.state === "waiting") return "Waiting";
    if (st.state === "done") return "Session done";
    if (st.state === "thinking") return "Thinking...";
    if (st.state !== "acted") return "Waiting";
    var label = OUTCOME_LABELS[st.outcome] || st.outcome || st.action || "acted";
    if (st.action) label = st.action + " (" + label + ")";
    if (st.latency_ms !== undefined) label += " · " + (st.latency_ms / 1000).toFixed(1) + "s";
    return label;
  }

  function renderSeatModal() {
    if (inspectedSeat === null) return;
    var i = inspectedSeat;
    var cfg = seatConfigs[i] || {};
    var label = speakerLabel(i, cfg.name);
    $("seat-modal-title").textContent = seatLabel(i) + " · " + label;
    var driver = cfg.model || (names && names[i]) || "Unknown";
    if (cfg.model_port) driver += " (port " + cfg.model_port + ")";
    $("cfg-driver").textContent = driver;
    $("cfg-role").textContent = cfg.role || (names && names[i]) || "-";
    $("cfg-chat").textContent = cfg.chat === true ? "Enabled" : cfg.chat === false ? "Off" : "Unknown";
    $("cfg-status").textContent = statusSummary(seatStatus[i]);
    $("cfg-stack").textContent = state && state.stacks[i] !== undefined ? state.stacks[i] + " chips" : "-";
    $("cfg-prompt").textContent = cfg.prompt || (isOmniscient
      ? "Waiting for seat driver metadata."
      : "Style prompt is only visible in live observer mode.");
    $("cfg-scope").textContent = "Observer view (read-only). In production you can only edit your own seat.";
  }

  function openSeatModal(seat) {
    inspectedSeat = seat;
    renderSeatModal();
    var modal = $("seat-modal");
    if (modal && !modal.open) modal.showModal();
    if (state) renderRoster(state.seats);
  }

  function closeSeatModal() {
    inspectedSeat = null;
    var modal = $("seat-modal");
    if (modal && modal.open) modal.close();
    if (state) renderRoster(state.seats);
  }

  function log(text, className) {
    var list = $("log");
    list.appendChild(el("li", className || "", text));
    while (list.children.length > MAX_LOG) list.removeChild(list.firstChild);
    var panel = list.parentNode;
    panel.scrollTop = panel.scrollHeight;
  }

  function setStatus(text) { $("feed-status").textContent = text; }

  // ---- feed ----

  function connect() {
    if (source) source.close();
    state = null;
    observerCards = null;
    seatStatus = {};
    seatModels = {};
    seatQuip = {};
    seatConfigs = {};
    isOmniscient = false;
    closeSeatModal();
    $("roster").textContent = "";
    $("chat").textContent = "";
    $("chat-panel").hidden = true;
    $("log").textContent = "";
    $("seats").textContent = "";
    $("board").textContent = "";
    $("current-action").textContent = "Waiting for the deal";
    setStatus("Connecting");
    source = new EventSource("feed?attest=18");
    source.addEventListener("meta", function (e) {
      var meta = JSON.parse(e.data);
      names = meta.names || null;
      isOmniscient = Boolean(meta.omniscient);
      var badge = $("feed-mode");
      badge.textContent = meta.mode === "live"
        ? (meta.omniscient ? "Live · observer view" : "Live") : "Replay";
      badge.className = "badge " + (meta.mode === "live" ? "live" : "replay");
      $("feed-source").textContent = meta.source || "";
      $("restart").textContent = meta.mode === "live" ? "Reconnect" : "Restart replay";
      setStatus(meta.mode === "live" ? "Watching" : "Replaying");
    });
    source.addEventListener("hand-event", function (e) {
      var msg = JSON.parse(e.data);
      apply(msg.hand_id, msg.event);
      render();
    });
    source.addEventListener("end", function () {
      source.close();
      source = null;
      setStatus("Session complete");
    });
    source.addEventListener("feed-error", function () {
      source.close();
      source = null;
      setStatus("Feed stopped by the server");
    });
    source.onerror = function () {
      if (!source) return;
      setStatus(source.readyState === EventSource.CLOSED ? "Feed unavailable" : "Reconnecting");
    };
  }

  // ---- 18+ gate: the table and the feed stay closed until it is passed ----

  function openTable() {
    $("age-gate").hidden = true;
    $("table-view").hidden = false;
    connect();
  }

  function storedConsent() {
    try { return window.sessionStorage.getItem(GATE_KEY) === "yes"; } catch (err) { return false; }
  }

  document.addEventListener("DOMContentLoaded", function () {
    $("gate-yes").addEventListener("click", function () {
      if ($("gate-wa").checked) {
        $("gate-actions").hidden = true;
        $("gate-refused-wa").hidden = false;
        return;
      }
      try { window.sessionStorage.setItem(GATE_KEY, "yes"); } catch (err) { /* private mode */ }
      openTable();
    });
    $("gate-no").addEventListener("click", function () {
      $("gate-actions").hidden = true;
      $("gate-refused").hidden = false;
    });
    $("restart").addEventListener("click", connect);
    $("roster").addEventListener("click", function (e) {
      var btn = e.target.closest(".roster-chip");
      if (btn) openSeatModal(Number(btn.getAttribute("data-seat")));
    });
    $("seats").addEventListener("click", function (e) {
      var plate = e.target.closest(".seat-plate");
      if (plate) openSeatModal(Number(plate.getAttribute("data-seat")));
    });
    $("seats").addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      var plate = e.target.closest(".seat-plate");
      if (!plate) return;
      e.preventDefault();
      openSeatModal(Number(plate.getAttribute("data-seat")));
    });
    $("seat-modal-close").addEventListener("click", closeSeatModal);
    $("seat-modal").addEventListener("click", function (e) {
      if (e.target === $("seat-modal")) closeSeatModal();
    });
    $("seat-modal").addEventListener("close", function () {
      inspectedSeat = null;
      if (state) renderRoster(state.seats);
    });
    loadRatings();
    if (storedConsent()) openTable();
  });

  // ---- ratings placeholder: wired to Phase 6 outputs when they exist ----

  function loadRatings() {
    var body = $("ratings-body");
    fetch("ratings.json").then(function (r) { return r.json(); }).then(function (data) {
      body.textContent = "";
      if (data.status === "pending" || !data.entries || !data.entries.length) {
        body.appendChild(el("p", "", data.note || "Ratings publish after the Phase 6 evaluation."));
        return;
      }
      var list = el("ol", "ratings-list");
      data.entries.forEach(function (entry) {
        list.appendChild(el("li", "", entry.name + " · " + entry.rating));
      });
      body.appendChild(list);
    }).catch(function () {
      body.textContent = "Ratings publish after the Phase 6 evaluation.";
    });
  }
})();
