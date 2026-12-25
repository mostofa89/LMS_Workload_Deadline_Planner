// Landing page — section 12: site footer.

import { Brand } from "./brand";
import { NAV_LINKS } from "./nav-links";

const COLUMNS = [
  { id: "foot-product", title: "Product", links: NAV_LINKS },
  {
    id: "foot-company",
    title: "Company",
    links: [
      { href: "#top", label: "About" },
      { href: "#top", label: "Careers" },
      { href: "#top", label: "Blog" },
      { href: "#top", label: "Press kit" },
    ],
  },
  {
    id: "foot-resources",
    title: "Resources",
    links: [
      { href: "#faq", label: "Help center" },
      { href: "#stories", label: "Community" },
      { href: "#how", label: "Learning-cycle guide" },
      { href: "/login", label: "Status" },
    ],
  },
];

const SOCIALS = ["X / Twitter", "LinkedIn", "YouTube", "Newsletter"];

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="lp-container">
        <div className="foot-grid">
          <div className="foot-brand">
            <Brand />
            <p className="foot-blurb">
              The calm LMS workspace for online course creators. Plan lessons, guide students, and launch on time —
              Discover, Learn, Practice, Apply, Reflect, Grow.
            </p>
          </div>
          {COLUMNS.map((col) => (
            <nav key={col.id} className="foot-col" aria-labelledby={col.id}>
              <h2 className="foot-h" id={col.id}>
                {col.title}
              </h2>
              <ul>
                {col.links.map((l) => (
                  <li key={l.label}>
                    <a href={l.href}>{l.label}</a>
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>
        <div className="foot-bottom">
          <p>© 2026 WorkloadHub. All rights reserved.</p>
          <ul className="socials" aria-label="Social links">
            {SOCIALS.map((s) => (
              <li key={s}>
                <a href="#top">{s}</a>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </footer>
  );
}
