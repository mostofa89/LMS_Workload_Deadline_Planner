import type { NextConfig } from "next";

/**
 * WorkloadHub web UI. The browser only ever talks to `/api/*` on this origin:
 *  - in development and in the standalone server, Next rewrites `/api/*` to the FastAPI backend
 *    (BACKEND_ORIGIN, default http://127.0.0.1:3030), path unchanged, so `/api/v1/...` reaches FastAPI once;
 *  - behind Caddy (Docker), the proxy sends `/api/*` straight to FastAPI and everything else here.
 * `/` is the landing page (src/app/page.tsx, built from src/components/landing/); the sign-in screen is /login.
 * TypeScript errors fail the build (no ignoreBuildErrors).
 */
const backend = process.env.BACKEND_ORIGIN ?? "http://127.0.0.1:3030";

const nextConfig: NextConfig = {
  output: "standalone",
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
