"use client";

// Landing page — section 1: sticky navbar with the mobile menu.
// Session-aware: when this browser is already signed in, the primary button becomes "Open dashboard" and points
// at the role's home screen (the session comes from AuthProvider, which restores it on every page).

import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import { useAuth } from "@/contexts/auth-context";
import { roleDefinition } from "@/lib/constants";
import { Brand } from "./brand";
import { NAV_LINKS } from "./nav-links";
import { ThemeToggle } from "./theme-toggle";
import { useScrolledPast } from "@/lib/use-scrolled-past";

export function Navbar() {
  const { user } = useAuth();
  const authHref = user ? roleDefinition(user.role).homeRoute : "/login";
  const authLabel = user ? "Open dashboard" : "Sign in";

  const scrolled = useScrolledPast(10);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuBtnRef = useRef<HTMLButtonElement>(null);

  // Header border once the page scrolls.

  const setMenu = useCallback((open: boolean, refocus = false) => {
    setMenuOpen(open);
    document.body.classList.toggle("landing-menu-open", open);
    if (open) {
      window.setTimeout(() => menuRef.current?.querySelector("a")?.focus(), 30);
    } else if (refocus) {
      menuBtnRef.current?.focus();
    }
  }, []);

  // Escape closes the menu; widening past the mobile breakpoint closes it too.
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "Esc") setMenu(false, true);
    };
    const onResize = () => {
      if (window.innerWidth > 860) setMenu(false);
    };
    document.addEventListener("keydown", onKey);
    window.addEventListener("resize", onResize, { passive: true });
    return () => {
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onResize);
    };
  }, [menuOpen, setMenu]);

  // Never leave the page scroll-locked after navigating away.
  useEffect(() => () => document.body.classList.remove("landing-menu-open"), []);

  const closeMenu = () => setMenu(false);

  return (
    <header className={`site-header${scrolled ? " scrolled" : ""}`}>
      <div className="lp-container header-inner">
        <Brand />
        <nav className="nav" aria-label="Primary">
          <ul>
            {NAV_LINKS.map((l) => (
              <li key={l.href}>
                <a href={l.href}>{l.label}</a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="header-actions">
          <ThemeToggle />
          {!user && (
            <a className="signin" href="/login">
              Sign in
            </a>
          )}
          <a className="btn btn-primary btn-sm header-cta" href={user ? authHref : "/register"}>
            {user ? "Open dashboard" : "Get started"} <ArrowRight className="btn-arrow" aria-hidden="true" />
          </a>
          <button
            ref={menuBtnRef}
            className="menu-btn"
            type="button"
            aria-expanded={menuOpen}
            aria-controls="mobileMenu"
            aria-label={menuOpen ? "Close menu" : "Open menu"}
            onClick={() => setMenu(!menuOpen)}
          >
            <span aria-hidden="true" />
            <span aria-hidden="true" />
            <span aria-hidden="true" />
          </button>
        </div>
      </div>
      <div ref={menuRef} className={`mobile-menu${menuOpen ? " open" : ""}`} id="mobileMenu">
        <nav className="lp-container" aria-label="Mobile">
          <ul>
            {NAV_LINKS.map((l) => (
              <li key={l.href}>
                <a href={l.href} onClick={closeMenu}>
                  {l.label} <span aria-hidden="true">→</span>
                </a>
              </li>
            ))}
            <li>
              <a href={authHref} onClick={closeMenu}>
                {authLabel} <span aria-hidden="true">→</span>
              </a>
            </li>
          </ul>
          <div className="mm-row">
            <ThemeToggle />
            <div className="mm-ctas">
              <a className="btn btn-primary" href={user ? authHref : "/register"} onClick={closeMenu}>
                {user ? "Open dashboard" : "Get started"} <ArrowRight className="btn-arrow" aria-hidden="true" />
              </a>
            </div>
          </div>
        </nav>
      </div>
    </header>
  );
}
