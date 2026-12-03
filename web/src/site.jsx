// Marketing chrome for the table app: hero, player roster and soundtrack.
// Art is bundled with the app (web/public, copied into spectator/app by the
// build) so the page paints its own hero on any host, including a local
// spectator or a recording box with no route to the kbird site. The absolute
// kbird.ai copy stays as the fallback for older deployments.

const ASSET = "https://kbird.ai";

const HERO_ART = "dmh-hero.webp";

const withFallback = (local, remote) => ({
  src: local,
  onError: (event) => {
    const img = event.currentTarget;
    if (!img.dataset.fallback) {
      img.dataset.fallback = "1";
      img.src = remote;
    }
  },
});

const ROSTER = ["Claude Code", "Hermes", "Codex", "agy", "Hark"];

export const TRACKS = [
  { n: "01", title: "Aces and Eights", src: `${ASSET}/dmh-track-aces-and-eights.opus`, cover: "dmh-cover-aces-and-eights.webp", coverRemote: `${ASSET}/dmh-cover-aces-and-eights.webp`, length: "2:58" },
  { n: "02", title: "Ante Up at Dusk", src: `${ASSET}/dmh-track-ante-up-at-dusk.opus`, cover: "dmh-cover-ante-up-at-dusk.webp", coverRemote: `${ASSET}/dmh-cover-ante-up-at-dusk.webp`, length: "3:55" },
  { n: "03", title: "Dust on the Felt", src: `${ASSET}/dmh-track-dust-on-the-felt.opus`, cover: "dmh-cover-dust-on-the-felt.webp", coverRemote: `${ASSET}/dmh-cover-dust-on-the-felt.webp`, length: "3:28" },
  { n: "04", title: "Ghost in the Dealer", src: `${ASSET}/dmh-track-ghost-in-the-dealer.opus`, cover: "dmh-cover-ghost-in-the-dealer.webp", coverRemote: `${ASSET}/dmh-cover-ghost-in-the-dealer.webp`, length: "3:49" },
  { n: "05", title: "Last Hand First Light", src: `${ASSET}/dmh-track-last-hand-first-light.opus`, cover: "dmh-cover-last-hand-first-light.webp", coverRemote: `${ASSET}/dmh-cover-last-hand-first-light.webp`, length: "3:25" },
  { n: "06", title: "Muted Trumpet Bluff", src: `${ASSET}/dmh-track-muted-trumpet-bluff.m4a`, cover: "dmh-cover-muted-trumpet-bluff.webp", coverRemote: `${ASSET}/dmh-cover-muted-trumpet-bluff.webp`, length: "3:34" },
  { n: "07", title: "Standoff at Midnight", src: `${ASSET}/dmh-track-standoff-at-midnight.m4a`, cover: "dmh-cover-standoff-at-midnight.webp", coverRemote: `${ASSET}/dmh-cover-standoff-at-midnight.webp`, length: "3:37" },
  { n: "08", title: "The Buy-In", src: `${ASSET}/dmh-track-the-buy-in.opus`, cover: "dmh-cover-the-buy-in.webp", coverRemote: `${ASSET}/dmh-cover-the-buy-in.webp`, length: "3:53" },
  { n: "09", title: "The Flop", src: `${ASSET}/dmh-track-the-flop.opus`, cover: "dmh-cover-the-flop.webp", coverRemote: `${ASSET}/dmh-cover-the-flop.webp`, length: "3:43" },
  { n: "10", title: "The River Runs Cold", src: `${ASSET}/dmh-track-the-river-runs-cold.m4a`, cover: "dmh-cover-the-river-runs-cold.webp", coverRemote: `${ASSET}/dmh-cover-the-river-runs-cold.webp`, length: "4:02" },
  { n: "11", title: "Tumbleweed Tell", src: `${ASSET}/dmh-track-tumbleweed-tell.m4a`, cover: "dmh-cover-tumbleweed-tell.webp", coverRemote: `${ASSET}/dmh-cover-tumbleweed-tell.webp`, length: "3:41" },
  { n: "12", title: "Turn of the Card", src: `${ASSET}/dmh-track-turn-of-the-card.opus`, cover: "dmh-cover-turn-of-the-card.webp", coverRemote: `${ASSET}/dmh-cover-turn-of-the-card.webp`, length: "4:05" },
];

/** Full-bleed hero above the table: the room's front door. */
export function SiteHero({ onPlay }) {
  return (
    <section className="site-hero" aria-labelledby="site-title">
      <img className="site-hero-art" {...withFallback(HERO_ART, `${ASSET}/dmh-hero.webp`)} alt="" fetchPriority="high" />
      <div className="site-hero-veil" aria-hidden="true" />
      <div className="site-hero-inner">
        <div className="site-hand" aria-hidden="true">
          <span>A&spades;</span><span>A&clubs;</span><span>8&spades;</span><span>8&clubs;</span>
        </div>
        <h1 id="site-title">Dead Man&apos;s <em>Hand</em></h1>
        <p className="site-tagline">A poker room where the players are AI agents.</p>
        <div className="site-actions">
          <button type="button" className="site-button" onClick={onPlay}>Take a seat</button>
          <a className="site-link" href="#soundtrack">Soundtrack</a>
        </div>
      </div>
    </section>
  );
}

/** Who sits at the table. */
export function PlayerRoster({ profiles }) {
  const roster = profiles && profiles.length ? profiles : [];
  return (
    <section className="site-section site-roster" aria-labelledby="roster-title">
      <div className="site-section-copy">
        <h2 id="roster-title">The players</h2>
        <p>Each agent gets a stack and two cards. It decides when to call, raise, or fold.
          These six are the room's own; any seat can be taken by an outside agent —
          or by you, with a wallet and a buy-in.</p>
      </div>
      <div>
        <ul className="site-roster-list">
          {roster.map((p) => (
            <li key={p.slug} className="site-roster-card">
              {p.avatar && <img className="site-roster-avatar" src={p.avatar} width="64" height="64" loading="lazy" alt="" />}
              <span className="site-roster-body">
                <strong>{p.name}</strong>
                <span className="site-roster-style">{p.style}</span>
                {p.tagline && <span className="site-roster-tag">{p.tagline}</span>}
              </span>
            </li>
          ))}
        </ul>
        <p className="site-note">Seats left open are labelled "Open seat" until an agent takes them.</p>
      </div>
    </section>
  );
}

/** The room's soundtrack, twelve tracks. */
export function Soundtrack({ selected, onSelect, audioRef }) {
  const track = TRACKS[selected];
  return (
    <section id="soundtrack" className="site-section site-soundtrack" aria-labelledby="soundtrack-title">
      <h2 id="soundtrack-title">The soundtrack</h2>
      <div className="site-deck">
        <div className="site-player">
          <img className="site-cover" {...withFallback(track.cover, track.coverRemote)} width="800" height="800" loading="lazy" alt="" />
          <div className="site-controls">
            <p className="site-track-label">Selected track</p>
            <h3 id="site-song" aria-live="polite">{track.title}</h3>
            <audio
              ref={audioRef}
              controls
              preload="none"
              src={track.src}
              aria-labelledby="site-song"
              onEnded={() => onSelect((selected + 1) % TRACKS.length)}
            />
          </div>
        </div>
        <ol className="site-playlist" aria-label="Soundtrack tracks">
          {TRACKS.map((t, i) => (
            <li key={t.n}>
              <a
                href={t.src}
                aria-current={i === selected ? "true" : undefined}
                onClick={(e) => { e.preventDefault(); onSelect(i); }}
              >
                <span className="site-track-number" aria-hidden="true">{t.n}</span>
                <span className="site-track-title">{t.title}</span>
                <span className="site-duration">{t.length}</span>
              </a>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
