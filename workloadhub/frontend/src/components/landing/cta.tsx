// Landing page — section 11: final call-to-action banner.

export function Cta() {
  return (
    <section className="section" aria-labelledby="cta-title" style={{ paddingTop: 0 }}>
      <div className="lp-container">
        <div className="cta-panel reveal">
          <span className="cta-orbit" aria-hidden="true" />
          <span className="cta-orbit two" aria-hidden="true" />
          <h2 id="cta-title">Ready to run a calmer course business?</h2>
          <p>
            Join 12,400+ creators who plan lessons, guide students, and hit every launch — without the Sunday-night
            scramble.
          </p>
          <div className="cta-actions">
            <a className="btn btn-light" href="/register">
              Start your free trial <span aria-hidden="true">→</span>
            </a>
            <a className="btn btn-outline-light" href="#pricing">
              See pricing
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
