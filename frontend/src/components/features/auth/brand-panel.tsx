"use client";

// Feature F1 / FR-01 — User Authentication (Owner: Member 1)
// Branding half of the sign-in and sign-up screens. Same layout as before; colours follow the
// landing page's palette (navy #0c2b64 with brand blue #1a56db instead of teal).

import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowRight, CalendarClock, GraduationCap, ShieldCheck, Sparkles } from "lucide-react";
import { Separator } from "@/components/ui/separator";

const HIGHLIGHTS = [
  { icon: CalendarClock, text: "Unified deadlines across every course" },
  { icon: Sparkles, text: "Study plans that balance your week" },
  { icon: ShieldCheck, text: "Clash detection before crunch time" },
];

/** The app's logo tile: graduation cap on a brand-blue gradient. */
export function LogoTile({ className = "h-10 w-10 rounded-xl", iconClassName = "h-5 w-5" }: { className?: string; iconClassName?: string }) {
  return (
    <span className={`flex items-center justify-center bg-gradient-to-br from-[#1a56db] to-[#0c2b64] text-white shadow-sm ${className}`}>
      <GraduationCap className={iconClassName} />
    </span>
  );
}

export function BrandPanel() {
  return (
    <div className="relative hidden flex-col justify-between overflow-hidden bg-[#0c2b64] p-10 dark:bg-[#08080b] text-white lg:flex xl:p-14">
      <div className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-sky-400/20 blur-3xl dark:bg-white/5" />
      <div className="pointer-events-none absolute -bottom-32 -left-20 h-80 w-80 rounded-full bg-blue-500/25 blur-3xl dark:bg-white/5" />

      <div className="relative">
        <Link href="/register" className="mb-5 inline-flex items-center gap-2 rounded-full border border-blue-300/30 bg-blue-400/10 px-3 py-1.5 text-xs font-medium text-blue-100 transition-colors hover:bg-blue-400/20">
          Create an account <ArrowRight className="h-3 w-3" />
        </Link>
        <Link href="/" className="flex items-center gap-3" aria-label="WorkloadHub home">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/10 backdrop-blur">
            <GraduationCap className="h-5 w-5 text-blue-300" />
          </span>
          <div className="leading-tight">
            <p className="text-lg font-bold tracking-tight">WorkloadHub</p>
            <p className="text-[11px] text-slate-300">LMS Workload &amp; Deadline Planner</p>
          </div>
        </Link>
      </div>

      <div className="relative max-w-md">
        <motion.h1
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }}
          className="text-[32px] font-bold leading-tight tracking-tight text-balance"
        >
          Every deadline, every workload — <span className="text-blue-300">in perfect balance.</span>
        </motion.h1>
        <motion.p
          initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.1 }}
          className="mt-4 text-[15px] leading-relaxed text-slate-300"
        >
          The enterprise planning layer for your institution: students balance study load,
          instructors coordinate assessments, and leadership sees the full picture in real time.
        </motion.p>
        <ul className="mt-7 space-y-3">
          {HIGHLIGHTS.map((h, i) => (
            <motion.li
              key={h.text} initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.4, delay: 0.15 + i * 0.08 }}
              className="flex items-center gap-3 text-sm text-slate-200"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-500/15 text-blue-300">
                <h.icon className="h-3.5 w-3.5" />
              </span>
              {h.text}
            </motion.li>
          ))}
        </ul>
      </div>

      <div className="relative">
        <Separator className="my-5 bg-white/10" />
        <p className="text-[11px] text-slate-400">Choose a role during signup, verify your email, and access the workspace securely. Staff accounts use two-step verification.</p>
      </div>
    </div>
  );
}
