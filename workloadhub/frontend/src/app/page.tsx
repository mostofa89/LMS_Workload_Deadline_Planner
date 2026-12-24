// "/" — public landing page. The sections live in components/landing/ (one file per section);
// the app's sign-in screen is /login.

import type { Metadata } from "next";
import { LandingPage } from "@/components/landing/landing-page";

export const metadata: Metadata = {
  title: "WorkloadHub — the calm LMS workspace for online course creators",
  description:
    "WorkloadHub is the LMS workspace for course creators: plan lessons, guide students, and hit every launch date without the Sunday-night scramble.",
};

export default function Home() {
  return <LandingPage />;
}
