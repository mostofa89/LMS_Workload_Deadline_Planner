import Link from "next/link";

const CARDS = [
  ["All in one place", "Six courses, one calendar. Nothing hides in a forgotten tab."],
  ["Clash alarm", "Three quizzes on one Thursday? Better to find out today."],
  ["Bite-size plan", "That big report, cut into pieces small enough to start tonight."],
];

export function Logo() {
  return (
    <Link href="/" className="logo" aria-label="DeadlineX home">
      <span className="logo-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="9.5" r="5" stroke="currentColor" strokeWidth="2.6" />
          <rect x="10.7" y="13" width="2.6" height="8" rx="1.3" fill="currentColor" />
        </svg>
      </span>
      <span>
        Deadline<span className="logo-x">X</span>
      </span>
    </Link>
  );
}

export function BrandPanel() {
  return (
    <aside className="brand" aria-label="About DeadlineX">
      <Logo />
      <div>
        <div className="hero">
          <h2>Every due date, in plain sight.</h2>
          <p>
            One glance shows what&apos;s due, what clashes and where your week has
            room. Sign in and start with what can&apos;t wait.
          </p>
        </div>
        <div className="reel">
          <div className="reel-track">
            {/* The list is repeated so the loop has no gap. */}
            {[0, 1, 2, 3].map((copy) =>
              CARDS.map(([title, text]) => (
                <figure key={copy + title} className="feature" aria-hidden={copy > 0}>
                  <blockquote>{text}</blockquote>
                  <figcaption>
                    {title}
                    <small>DeadlineX</small>
                  </figcaption>
                </figure>
              ))
            )}
          </div>
        </div>
      </div>
      <p className="legal">© 2026 DeadlineX. All rights reserved.</p>
    </aside>
  );
}
