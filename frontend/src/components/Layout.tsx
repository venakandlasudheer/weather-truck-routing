/** Page chrome: top bar, hero and footer. Purely presentational. */

export function TopBar() {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <span className="logo">
          <svg width="26" height="12" viewBox="0 0 26 12" aria-hidden="true">
            <circle cx="5" cy="6" r="4" fill="#F0617E" />
            <circle cx="13" cy="6" r="4" fill="#5CC8B8" />
            <circle cx="21" cy="6" r="4" fill="#2F8F83" />
          </svg>
          spotter
        </span>
        <span className="console">
          <i aria-hidden="true" />
          Route safety console
        </span>
      </div>
    </header>
  );
}

export function Hero() {
  return (
    <section className="hero">
      <div className="hero-copy">
        <p className="eyebrow">Weather-aware truck routing</p>
        <h1>
          Find the safer way
          <span>to your destination.</span>
        </h1>
        <p className="hero-lede">
          Compare three truck routes using forecast weather, your load weight, and the estimated arrival time at every checkpoint.
        </p>
      </div>
      <div className="hero-art" aria-hidden="true">
        <svg viewBox="0 0 360 260" className="orbits">
          <ellipse cx="180" cy="130" rx="150" ry="78" transform="rotate(-18 180 130)" />
          <ellipse cx="180" cy="130" rx="110" ry="112" transform="rotate(24 180 130)" />
        </svg>
        <span className="truck">🚛</span>
        <span className="live-chip">
          Live risk model <i />
        </span>
      </div>
    </section>
  );
}

export function PageFooter() {
  return (
    <footer className="page-footer">
      <span>Weather-aware truck routing</span>
      <span>Decision support only. Verify conditions before dispatch.</span>
    </footer>
  );
}
