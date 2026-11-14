"use client";

// Shared — used by several features (not tied to one of F1–F25)

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Home, LogIn, type LucideIcon, SearchX, ShieldX, UserX } from "lucide-react";
import { Button } from "@/components/ui/button";

// ============================================================
// Full-page status screen for refused or missing addresses:
// shows the HTTP status code, what it means and a way out.
// ============================================================

const STATUS: Record<number, { title: string; text: string; icon: LucideIcon }> = {
  401: { title: "Unauthorized", text: "You need to sign in before you can open this page.", icon: UserX },
  403: { title: "Forbidden", text: "You're signed in, but your role isn't allowed to open this page.", icon: ShieldX },
  404: { title: "Page not found", text: "There's nothing at this address. It may have moved, or the link is wrong.", icon: SearchX },
};

export function StatusPage({
  code, reason, path, homeHref, fullScreen = false, pending = false,
}: {
  code: 401 | 403 | 404;
  reason?: string;
  path?: string;
  /** The signed-in user's dashboard; omitted when signed out. */
  homeHref?: string;
  fullScreen?: boolean;
  /** Sign-in state still loading: hold back the main button so it doesn't flip. */
  pending?: boolean;
}) {
  const router = useRouter();
  const s = STATUS[code];
  const Icon = s.icon;
  const signIn = path ? `/login?next=${encodeURIComponent(path)}` : "/login";

  return (
    <div className={fullScreen ? "flex min-h-screen items-center justify-center bg-background px-4" : "flex min-h-[60vh] items-center justify-center py-10"}>
      <section
        role="alert"
        aria-labelledby="status-title"
        className="w-full max-w-lg rounded-2xl border border-border/70 bg-card p-8 text-center shadow-card"
      >
        <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-brand-soft text-brand">
          <Icon className="h-6 w-6" />
        </span>
        <p className="mt-5 bg-gradient-to-br from-[#1a56db] to-[#38bdf8] bg-clip-text text-7xl font-extrabold tracking-tight text-transparent tabular-nums">
          {code}
        </p>
        <h1 id="status-title" className="mt-2 text-lg font-semibold text-foreground">{s.title}</h1>
        <p className="mx-auto mt-2 max-w-sm text-sm leading-relaxed text-muted-foreground">{reason ?? s.text}</p>
        {path && (
          <p className="mx-auto mt-3 w-fit max-w-full truncate rounded-md bg-muted px-2 py-1 font-mono text-[11px] text-muted-foreground">{path}</p>
        )}
        <div className="mt-6 flex flex-wrap items-center justify-center gap-2">
          {pending ? null : code === 401 || !homeHref ? (
            <Button asChild className="bg-btn text-white hover:bg-btn-hover">
              <Link href={signIn}><LogIn className="h-4 w-4" /> Sign in</Link>
            </Button>
          ) : (
            <Button asChild className="bg-btn text-white hover:bg-btn-hover">
              <Link href={homeHref}><Home className="h-4 w-4" /> Go to my dashboard</Link>
            </Button>
          )}
          <Button variant="outline" onClick={() => (window.history.length > 1 ? router.back() : router.push(homeHref ?? "/"))}>
            <ArrowLeft className="h-4 w-4" /> Go back
          </Button>
        </div>
      </section>
    </div>
  );
}
