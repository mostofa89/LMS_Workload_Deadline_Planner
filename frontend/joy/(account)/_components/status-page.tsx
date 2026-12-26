import Link from "next/link";
import { Logo } from "./brand";
import "../account.css";

/** Title and message for every status code the site can show. */
export const STATUS: Record<number, [string, string]> = {
  400: [
    "Bad request",
    "The server couldn't understand that request. Check the address and try again.",
  ],
  401: ["Sign in required", "You need to sign in to open this page."],
  403: [
    "Access denied",
    "Your account doesn't have permission to open this page. If you need it, ask your administrator.",
  ],
  404: [
    "Page not found",
    "The address may be wrong, or the page may have moved.",
  ],
  408: [
    "Request timed out",
    "That took too long. Check your connection and try again.",
  ],
  429: [
    "Too many requests",
    "You've tried too many times. Wait a few minutes, then try again.",
  ],
  500: [
    "Something went wrong",
    "The problem is on our side, not yours. Try again in a moment.",
  ],
  502: [
    "Bad gateway",
    "The server sent a reply we couldn't use. Try again in a moment.",
  ],
  503: [
    "Service unavailable",
    "The server is down for maintenance or too busy. Try again in a few minutes.",
  ],
  504: [
    "Gateway timeout",
    "The server took too long to reply. Try again in a moment.",
  ],
};

type Links = [string, string][];

function defaultLinks(code: number): Links {
  if (code === 401) {
    return [
      ["/login", "Sign in"],
      ["/signup", "Create an account"],
    ];
  }

  // An empty address reloads the page the visitor is on.
  if (code === 408 || code === 429 || code >= 500) {
    return [["", "Try again"]];
  }

  return [
    ["/login", "Sign in"],
    ["/settings", "My account"],
  ];
}

/** Full page for one status code. The first link is the main button. */
export function StatusPage({
  code,
  message = STATUS[code][1],
  links = defaultLinks(code),
}: {
  code: number;
  message?: string;
  links?: Links;
}) {
  return (
    <div className="lms status">
      <Logo />

      <div>
        <p className="status-code">{code}</p>

        <h1>{STATUS[code][0]}</h1>

        <p>{message}</p>

        <div className="status-links">
          {links.map(([url, label]) =>
            url ? (
              <Link key={label} href={url}>
                {label}
              </Link>
            ) : (
              <a key={label} href="">
                {label}
              </a>
            ),
          )}
        </div>
      </div>

      <p className="legal">
        © 2026 DeadlineX. All rights reserved.
      </p>
    </div>
  );
}
