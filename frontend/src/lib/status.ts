// Shared — used by several features (not tied to one of F1–F25)

/** Title and message for every status code the site can show. */
export const STATUS: Record<number, { title: string; text: string }> = {
  400: { title: "Bad request", text: "The server couldn't understand that request. Check the address and try again." },
  401: { title: "Unauthorized", text: "You need to sign in before you can open this page." },
  403: { title: "Forbidden", text: "You're signed in, but your role isn't allowed to open this page." },
  404: { title: "Page not found", text: "There's nothing at this address. It may have moved, or the link is wrong." },
  408: { title: "Request timed out", text: "That took too long. Check your connection and try again." },
  429: { title: "Too many requests", text: "You've tried too many times. Wait a few minutes, then try again." },
  500: { title: "Something went wrong", text: "The problem is on our side, not yours. Try again in a moment." },
  502: { title: "Bad gateway", text: "The server sent a reply we couldn't use. Try again in a moment." },
  503: { title: "Service unavailable", text: "The server is down for maintenance or too busy. Try again in a few minutes." },
  504: { title: "Gateway timeout", text: "The server took too long to reply. Try again in a moment." },
};

/** Codes where the same address may work on a second try. */
export const canRetry = (code: number) => code === 408 || code === 429 || code >= 500;
