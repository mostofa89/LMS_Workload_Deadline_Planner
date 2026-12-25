import { NextResponse, type NextRequest } from "next/server";

// The sign-in pages from app/(account)/layout.tsx, plus /status, which a web server shows to anyone.
const PUBLIC = [
  "/login",
  "/signup",
  "/two-factor",
  "/verify-email",
  "/reset-password",
  "/sso/callback",
  "/status",
];

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const isPublic = PUBLIC.some((p) => pathname === p || pathname.startsWith(p + "/"));

  // Only a hint that a session exists. The backend still checks every API call.
  if (isPublic || request.cookies.has("lms_csrf")) return NextResponse.next();

  const login = new URL("/login", request.url);
  if (pathname !== "/") login.searchParams.set("next", pathname + search);
  return NextResponse.redirect(login, 307);
}

export const config = { matcher: ["/((?!api|_next|.*\\..*).*)"] };
