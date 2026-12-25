import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

// Google Sans (SIL Open Font License), bundled so the build needs no font server.
const sans = localFont({
  variable: "--font-app",
  display: "swap",
  src: [
    { path: "./fonts/gs-400.woff2", weight: "400" },
    { path: "./fonts/gs-500.woff2", weight: "500" },
    { path: "./fonts/gs-600.woff2", weight: "600" },
    { path: "./fonts/gs-700.woff2", weight: "700" },
  ],
});

export const metadata: Metadata = {
  title: "DeadlineX — Deadline & Workload Planner",
  description: "Every due date, in plain sight.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${sans.variable} h-full antialiased`}>
      <body className="min-h-full">{children}</body>
    </html>
  );
}
