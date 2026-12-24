"use client";

// Shared — used by several features (not tied to one of F1–F25)

import {
  ArrowLeftRight, BarChart3, BookOpen, BrainCircuit, CalendarDays, CalendarRange, Crown, KeyRound, LibraryBig, ChartColumnBig, ClipboardList,
  Database, FileBarChart, FileClock, FileSpreadsheet, GanttChartSquare, Gauge, Globe, GraduationCap,
  Grid3x3, KanbanSquare, LayoutDashboard, LifeBuoy, Mail, Megaphone, MessagesSquare, Network,
  ScrollText, Settings, Settings2, ShieldCheck, Sigma, Timer, Users, type LucideIcon,
} from "lucide-react";

const ICONS: Record<string, LucideIcon> = {
  LayoutDashboard, BookOpen, ClipboardList, CalendarDays, GanttChartSquare, KanbanSquare,
  MessagesSquare, Megaphone, GraduationCap, FileClock, ChartColumnBig, FileBarChart, Users,
  FileSpreadsheet, ShieldCheck, LifeBuoy, Mail, Settings, Timer, Grid3x3, ArrowLeftRight,
  ScrollText, Settings2, BarChart3, Gauge, CalendarRange, KeyRound, LibraryBig, Crown,
};

// Course icon registry
export const COURSE_ICONS: Record<string, LucideIcon> = {
  BrainCircuit, Database, Globe, ShieldHalf: ShieldCheck, Sigma, Network, ShieldCheck,
};

export function NavIcon({ name, className }: { name: string; className?: string }) {
  const Icon = ICONS[name] ?? LayoutDashboard;
  return <Icon className={className} />;
}

export function CourseIcon({ name, className }: { name: string; className?: string }) {
  const Icon = COURSE_ICONS[name] ?? BookOpen;
  return <Icon className={className} />;
}
