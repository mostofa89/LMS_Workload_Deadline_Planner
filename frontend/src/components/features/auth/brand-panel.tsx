// Feature F1 / FR-01 — User Authentication (Owner: Member 1)
// The brand half of every sign-in / sign-up screen: the keyhole still with two breathing light layers, the
// headline, a marquee of frosted-glass cards (what each role gets: no invented quotes or customers), the roles
// WorkloadHub is built for, and the copyright line. Styles: auth-shell.module.css.

import Link from "next/link";
import type { LucideIcon } from "lucide-react";
import { CalendarDays, Compass, GraduationCap, HeartHandshake, LifeBuoy, Presentation } from "lucide-react";
import s from "./auth-shell.module.css";
import { cn } from "@/lib/utils";

/** The app's logo tile: graduation cap in ink on a white tile (the brand panel's mark, reusable elsewhere). */
export function LogoTile({ className = "h-10 w-10 rounded-xl", iconClassName = "h-5 w-5" }: { className?: string; iconClassName?: string }) {
  return (
    <span className={cn("flex items-center justify-center bg-foreground text-background shadow-sm", className)}>
      <GraduationCap className={iconClassName} />
    </span>
  );
}

const CARDS: { text: string; who: string; what: string; Icon: LucideIcon; tone: string }[] = [
  {
    text: "Every deadline from every course in one calendar, with study blocks planned around your classes and a week you can see coming.",
    who: "Students",
    what: "Planner, heatmap and reminders",
    Icon: GraduationCap,
    tone: s.avatarA,
  },
  {
    text: "See a clash before you publish. Move a date and every affected student hears about it, with the reason attached.",
    who: "Instructors and coordinators",
    what: "Clash checks and deadline swaps",
    Icon: Presentation,
    tone: s.avatarB,
  },
  {
    text: "Know which advisees to check in with this week, and why, before a missed deadline turns into a missed term.",
    who: "Advisors",
    what: "Early warning and interventions",
    Icon: Compass,
    tone: s.avatarC,
  },
];

const ROLE_ROWS: { label: string; Icon: LucideIcon }[][] = [
  [
    { label: "Students", Icon: GraduationCap },
    { label: "Faculty", Icon: Presentation },
    { label: "Advisors", Icon: Compass },
  ],
  [
    { label: "Registrars", Icon: CalendarDays },
    { label: "Guardians", Icon: HeartHandshake },
    { label: "Support", Icon: LifeBuoy },
  ],
];

function RoleCard({ card, hidden }: { card: (typeof CARDS)[number]; hidden?: boolean }) {
  return (
    <figure className={s.card} aria-hidden={hidden || undefined}>
      <p className={s.cardText}>{card.text}</p>
      <figcaption className={s.cardWho}>
        <span className={s.cardId}>
          <span className={s.cardName}>{card.who}</span>
          <span className={s.cardRole}>{card.what}</span>
        </span>
        <span className={cn(s.avatar, card.tone)} aria-hidden="true">
          <card.Icon />
        </span>
      </figcaption>
    </figure>
  );
}

/** Words that rise out of their own masks, line by line, during the entrance (see use-entrance.ts). */
export function RiseText({ text }: { text: string }) {
  const words = text.trim().split(/\s+/);
  return (
    <>
      {words.map((w, i) => (
        <span key={i}>
          <span className={s.word} data-rise-word="">
            <span className={s.wordIn}>{w}</span>
          </span>
          {i < words.length - 1 ? " " : null}
        </span>
      ))}
    </>
  );
}

export function BrandPanel() {
  return (
    <aside className={s.brand} aria-label="About WorkloadHub">
      <div className={cn(s.inset, s.top)}>
        <Link className={s.logo} href="/" aria-label="WorkloadHub home">
          <span className={s.logoMark} aria-hidden="true">
            <GraduationCap strokeWidth={2.4} />
          </span>
          <span className={s.logoWord}>workloadhub.</span>
        </Link>
      </div>

      <div className={s.mid}>
        <div className={cn(s.inset, s.hero)}>
          <h2 className={s.heroTitle}>
            <RiseText text="Plan calmly. Meet every deadline." />
          </h2>
          <p className={s.heroCopy}>
            See every course&apos;s deadlines and your real weekly load in one place. Made so the whole term stays calm,
            not just this week.
          </p>
        </div>

        <div className={s.reel} aria-label="What each role gets">
          <div className={s.track}>
            {[0, 1, 2].map((set) => CARDS.map((card) => <RoleCard key={`${set}-${card.who}`} card={card} hidden={set > 0} />))}
          </div>
        </div>

        <div className={cn(s.inset, s.trust)}>
          <div className={s.trustRule}>
            <span className={s.trustLabel}>Built for every role on campus</span>
          </div>
          <div className={s.marks} aria-label="Roles">
            {ROLE_ROWS.map((row, i) => (
              <div className={s.marksRow} key={i}>
                {row.map(({ label, Icon }) => (
                  <span className={s.mark} key={label}>
                    <Icon aria-hidden="true" strokeWidth={2.3} />
                    {label}
                  </span>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className={cn(s.inset, s.bottom)}>
        <p className={s.legal}>© 2026 WorkloadHub. Your data stays with your institution.</p>
      </div>
    </aside>
  );
}
