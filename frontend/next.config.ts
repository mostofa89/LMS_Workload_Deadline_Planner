import type { NextConfig } from "next";

/**
 * DeadlineX web UI. The browser only ever talks to `/api/*` on this origin, and Next passes that on to the FastAPI
 * backend (BACKEND_ORIGIN) with the path unchanged. TypeScript errors fail the build (no ignoreBuildErrors).
 */
const backend = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:8080";

const nextConfig: NextConfig = {
  output: "standalone",
  env: { NEXT_PUBLIC_FULL_LMS: process.env.NEXT_PUBLIC_FULL_LMS ?? "true" },
  reactStrictMode: true,
  poweredByHeader: false,
  // No trailing-slash redirects anywhere in the chain (avoids proxy redirect loops).
  skipTrailingSlashRedirect: true,
  async rewrites() {
    // Plain-array rewrites (applied after pages and public files). Keep the array form: the
    // beforeFiles/afterFiles object form stalls proxied POST bodies in the standalone server (Next 16.4).
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
