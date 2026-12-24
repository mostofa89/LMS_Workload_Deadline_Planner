// Shared — used by several features (not tied to one of F1–F25)

import type { Metadata, Viewport } from "next";
import "@fontsource/google-sans/400.css";
import "@fontsource/google-sans/500.css";
import "@fontsource/google-sans/600.css";
import "@fontsource/google-sans/700.css";
import "./globals.css";
import { Toaster } from "@/components/ui/sonner";
import { Providers } from "@/components/providers";
import { THEME_BOOT_SCRIPT } from "@/lib/theme";

// Google Sans (SIL OFL 1.1) is self-hosted from @fontsource: no request to a font CDN.
export const metadata: Metadata = {
  title: "WorkloadHub — LMS Workload & Deadline Planner",
  description:
    "Academic workload planning, deadline coordination and early-warning analytics.",
  keywords: ["LMS", "workload planner", "deadline", "academic", "university", "dashboard"],
  authors: [{ name: "WorkloadHub" }],
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#050507" },
    { media: "(prefers-color-scheme: light)", color: "#030712" },
  ],
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {/* Apply the saved theme before first paint, so dark mode survives reloads without a flash of light. */}
        <script
          dangerouslySetInnerHTML={{
            __html: THEME_BOOT_SCRIPT,
          }}
        />
      </head>
      <body
        className="antialiased bg-background text-foreground"
      >
        <Providers>
          {children}
          <Toaster position="bottom-right" richColors closeButton />
        </Providers>
      </body>
    </html>
  );
}
