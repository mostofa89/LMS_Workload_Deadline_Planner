"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)
// The split-screen frame shared by sign-in, sign-up, two-step verification, email confirmation and the SSO
// callback: brand panel on the left, the page's own content on the right, the entrance timeline on load.
// Exports the small building blocks the pages share (fields, buttons, dividers) so every screen matches.

import { useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowLeft, Eye, EyeOff, Loader2, type LucideIcon } from "lucide-react";
import s from "./auth-shell.module.css";
import { BrandPanel, RiseText } from "./brand-panel";
import { useEntrance } from "./use-entrance";
import { cn } from "@/lib/utils";

export { s as authStyles };

const DEFAULT_FOOTER = [
  { href: "/", label: "Home" },
  { href: "/#faq", label: "Help" },
  { href: "/register", label: "Create an account" },
];

export function AuthShell({
  title,
  subtitle,
  back,
  footer = DEFAULT_FOOTER,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  back?: { href?: string; onClick?: () => void; label: string };
  footer?: { href: string; label: string }[];
  children: ReactNode;
}) {
  const rootRef = useRef<HTMLDivElement>(null);
  const entering = useEntrance(rootRef);
  return (
    <div ref={rootRef} className={cn(s.root, entering && s.entering)}>
      <div className={s.shell}>
        <BrandPanel />
        <main className={s.auth}>
          <div className={s.authMain}>
            <section className={s.panel} aria-labelledby="auth-title">
              {back &&
                (back.href ? (
                  <Link href={back.href} className={s.back}><ArrowLeft aria-hidden="true" /> {back.label}</Link>
                ) : (
                  <button type="button" onClick={back.onClick} className={cn(s.back, s.linkStrong)}>
                    <ArrowLeft aria-hidden="true" /> {back.label}
                  </button>
                ))}
              <h1 className={s.panelTitle} id="auth-title"><RiseText key={title} text={title} /></h1>
              {subtitle && <p className={s.panelSub}>{subtitle}</p>}
              <div className={s.body}>{children}</div>
            </section>
          </div>
          <nav className={s.authFoot} aria-label="More">
            {footer.map((f) => <Link key={f.href + f.label} href={f.href}>{f.label}</Link>)}
          </nav>
        </main>
      </div>
    </div>
  );
}

/** "Or ..." rule with a centred label. */
export function AuthDivider({ children }: { children: ReactNode }) {
  return <div className={s.or} role="separator"><span>{children}</span></div>;
}

/** A labelled text field with an optional leading icon; password fields get a show/hide toggle. */
export function AuthField({
  id, label, icon: Icon, error, type = "text", className, ...input
}: {
  id: string;
  label: ReactNode;
  icon?: LucideIcon;
  error?: string;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  const [shown, setShown] = useState(false);
  const isPassword = type === "password";
  return (
    <div className={s.field}>
      <label className={s.label} htmlFor={id}>{label}</label>
      <div className={s.control}>
        {Icon && <Icon className={s.controlIcon} aria-hidden="true" />}
        <input
          id={id}
          type={isPassword && shown ? "text" : type}
          className={cn(s.input, !Icon && s.inputPlain, className)}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          {...input}
        />
        {isPassword && (
          <button
            type="button" className={s.reveal} onClick={() => setShown((v) => !v)}
            aria-label={shown ? "Hide password" : "Show password"} aria-pressed={shown} aria-controls={id}
          >
            {shown ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
          </button>
        )}
      </div>
      {error && <p className={s.fieldError} id={`${id}-error`}>{error}</p>}
    </div>
  );
}

/** The black primary action. */
export function AuthCta({ busy, children, ...button }: { busy?: boolean } & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <div className={s.ctaSlot}>
      <button type="submit" className={s.cta} disabled={busy || button.disabled} {...button}>
        {busy ? <Loader2 className="animate-spin" aria-label="Working" /> : children}
      </button>
    </div>
  );
}

/** Fingerprint mark used by the passkey button. */
export function FingerprintIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 10a2 2 0 0 0-2 2c0 1.02-.1 2.51-.26 4" /><path d="M14 13.12c0 2.38 0 6.38-1 8.88" /><path d="M17.29 21.02c.12-.6.43-2.3.5-3.02" />
      <path d="M2 12a10 10 0 0 1 18-6" /><path d="M2 16h.01" /><path d="M21.8 16c.2-2 .131-5.354 0-6" />
      <path d="M5 19.5C5.5 18 6 15 6 12a6 6 0 0 1 .34-2" /><path d="M8.65 22c.21-.66.45-1.32.57-2" /><path d="M9 6.8a6 6 0 0 1 9 5.2v2" />
    </svg>
  );
}
