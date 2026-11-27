import React from "react";

// Tactile, self-contained SVG playing cards for Dead Man's Hand.
// No external images or fonts: all suit pips, court emblems, and card-back
// filigree are inline SVG paired with CSS parchment/linen textures.

const SUIT_META = {
  s: { name: "Spades", red: false },
  h: { name: "Hearts", red: true },
  d: { name: "Diamonds", red: true },
  c: { name: "Clubs", red: false },
};

function SuitSvg({ suit, className = "suit-svg" }) {
  switch (suit) {
    case "s":
      return (
        <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
          <path
            fill="currentColor"
            d="M12 2.2C9.2 6.3 4.2 10.1 4.2 14.1c0 2.5 1.9 4.3 4.2 4.3 1.4 0 2.5-.6 3.1-1.5-.1 1.6-.6 3.1-1.9 4.2h4.8c-1.3-1.1-1.8-2.6-1.9-4.2.6.9 1.7 1.5 3.1 1.5 2.3 0 4.2-1.8 4.2-4.3 0-4-5-7.8-7.8-11.9z"
          />
        </svg>
      );
    case "h":
      return (
        <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
          <path
            fill="currentColor"
            d="M12 21.2c-1-.9-8.2-6.7-8.2-12 0-2.9 2.2-5 4.9-5 1.6 0 2.8.8 3.3 1.9.5-1.1 1.7-1.9 3.3-1.9 2.7 0 4.9 2.1 4.9 5 0 5.3-7.2 11.1-8.2 12z"
          />
        </svg>
      );
    case "d":
      return (
        <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
          <path
            fill="currentColor"
            d="M12 2.4c2.1 3.7 4.9 6.8 8.2 9.6-3.3 2.8-6.1 5.9-8.2 9.6-2.1-3.7-4.9-6.8-8.2-9.6 3.3-2.8 6.1-5.9 8.2-9.6z"
          />
        </svg>
      );
    case "c":
      return (
        <svg className={className} viewBox="0 0 24 24" aria-hidden="true">
          <path
            fill="currentColor"
            d="M12 3.2a3.7 3.7 0 0 0-2.6 6.3 3.7 3.7 0 1 0 1.9 6.6c-.2 1.7-.7 3.3-2 4.5h5.4c-1.3-1.2-1.8-2.8-2-4.5a3.7 3.7 0 1 0 1.9-6.6A3.7 3.7 0 0 0 12 3.2z"
          />
        </svg>
      );
    default:
      return null;
  }
}

function CenterEmblem({ rank, suit }) {
  // Ace of Spades: signature Dead Man's Hand filigree spade
  if (rank === "A" && suit === "s") {
    return (
      <svg className="card-emblem ace-spade" viewBox="0 0 48 60" aria-hidden="true">
        <path
          fill="currentColor"
          d="M24 7C17 16.5 7 24.5 7 33.5c0 5.5 4.2 9.2 9.2 9.2 3.2 0 5.5-1.5 6.8-3.6-.3 3.8-1.5 7.4-4.6 10.1h11.2c-3.1-2.7-4.3-6.3-4.6-10.1 1.3 2.1 3.6 3.6 6.8 3.6 5 0 9.2-3.7 9.2-9.2C41 24.5 31 16.5 24 7z"
        />
        <circle cx="24" cy="29.5" r="5.2" fill="var(--card-paper)" />
        <circle cx="22.2" cy="28.8" r="1.15" fill="currentColor" />
        <circle cx="25.8" cy="28.8" r="1.15" fill="currentColor" />
        <path d="M22.5 32.2h3" stroke="currentColor" strokeWidth="1.1" strokeLinecap="round" />
        <path
          d="M24 3v2M24 53v4M13 51h22"
          stroke="currentColor"
          strokeWidth="1.2"
          strokeOpacity="0.45"
        />
      </svg>
    );
  }

  // Court cards: refined heraldic crest frame
  if (rank === "K" || rank === "Q" || rank === "J") {
    return (
      <svg className="card-emblem court-emblem" viewBox="0 0 48 60" aria-hidden="true">
        <rect
          x="5" y="6" width="38" height="48" rx="2"
          fill="none" stroke="currentColor" strokeWidth="1" strokeOpacity="0.32"
        />
        <path
          d="M9 10h4M35 10h4M9 50h4M35 50h4"
          stroke="currentColor" strokeWidth="1" strokeOpacity="0.4"
        />
        {rank === "K" && (
          <path
            fill="currentColor" fillOpacity="0.88"
            d="M13 28l3-10 8 6 8-6 3 10H13zm2 3h18v3H15v-3zm3 5h12l-2 9H20l-2-9z"
          />
        )}
        {rank === "Q" && (
          <path
            fill="currentColor" fillOpacity="0.88"
            d="M14 27l4-9 6 7 6-7 4 9H14zm10-12a2 2 0 1 1 0 4 2 2 0 0 1 0-4zm-8 15h16l-3 12H19l-3-12z"
          />
        )}
        {rank === "J" && (
          <path
            fill="currentColor" fillOpacity="0.88"
            d="M24 14l9 9-9 9-9-9 9-9zm-6 21h12l-2 9H20l-2-9z"
          />
        )}
      </svg>
    );
  }

  // Aces (hearts, diamonds, clubs) & number cards: crisp large center suit
  return <SuitSvg suit={suit} className={`card-emblem${rank === "A" ? " ace-emblem" : ""}`} />;
}

export function PlayingCard({ card, dim = false, size = "board", delay = 0, flip = false }) {
  if (!card) {
    return (
      <span className={`card slot card-${size}`} aria-hidden="true">
        <span className="slot-mark">+</span>
      </span>
    );
  }
  const rankRaw = card.charAt(0);
  const rank = rankRaw === "T" ? "10" : rankRaw;
  const suit = card.charAt(1);
  const meta = SUIT_META[suit] || SUIT_META.s;
  const isDmh = (rankRaw === "A" || rankRaw === "8") && (suit === "s" || suit === "c");
  const isCourt = rankRaw === "K" || rankRaw === "Q" || rankRaw === "J" || rankRaw === "A";
  const delayClass = delay > 0 ? ` deal-d${Math.min(delay, 4)}` : "";

  return (
    <span
      className={
        `card face card-${size}` +
        `${meta.red ? " red" : " black"}` +
        `${dim ? " mucked" : ""}` +
        `${isDmh ? " dmh-card" : ""}` +
        `${isCourt ? " court-card" : ""}` +
        `${flip ? " card-flip" : " card-deal"}` +
        delayClass
      }
      aria-label={`${rank} of ${meta.name}`}
    >
      <span className="card-grain" aria-hidden="true" />
      <span className="card-frame" aria-hidden="true" />
      <span className="card-corner top-left">
        <span className="rank">{rank}</span>
        <SuitSvg suit={suit} className="corner-suit" />
      </span>
      <span className="card-center">
        <CenterEmblem rank={rankRaw} suit={suit} />
      </span>
      <span className="card-corner bottom-right" aria-hidden="true">
        <span className="rank">{rank}</span>
        <SuitSvg suit={suit} className="corner-suit" />
      </span>
    </span>
  );
}

export function CardBack({ mucked = false, size = "seat", delay = 0 }) {
  const delayClass = delay > 0 ? ` deal-d${Math.min(delay, 4)}` : "";
  return (
    <span
      className={`card back card-${size}${mucked ? " mucked" : ""} card-deal${delayClass}`}
      aria-hidden="true"
    >
      <svg className="back-art" viewBox="0 0 60 84" preserveAspectRatio="none">
        <rect x="3" y="3" width="54" height="78" rx="3" fill="none" stroke="currentColor" strokeWidth="1.2" strokeOpacity="0.65" />
        <rect x="6.5" y="6.5" width="47" height="71" rx="2" fill="none" stroke="currentColor" strokeWidth="0.7" strokeOpacity="0.4" />
        <path
          d="M7 18L30 7l23 11M7 66l23 11 23-11M7 42l23-18 23 18-23 18z"
          fill="none" stroke="currentColor" strokeWidth="0.8" strokeOpacity="0.35"
        />
        <circle cx="30" cy="42" r="11" fill="var(--card-back-medallion)" stroke="currentColor" strokeWidth="1" strokeOpacity="0.75" />
      </svg>
      <span className="back-mark">A8</span>
    </span>
  );
}
