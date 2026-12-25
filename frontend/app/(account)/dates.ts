import { useAccount } from "./account";

// Calendar dates are "YYYY-MM-DD" strings; the server buckets them in the user's time zone.
const DAY = 86_400_000;

export function addDays(date: string, days: number) {
  return new Date(Date.parse(date) + days * DAY)
    .toISOString()
    .slice(0, 10);
}

export function mondayOf(date: string) {
  return addDays(date, -((new Date(date).getUTCDay() + 6) % 7));
}

export function formatDate(
  date: string,
  options: Intl.DateTimeFormatOptions = {
    weekday: "short",
    day: "numeric",
    month: "short",
  }
) {
  return new Intl.DateTimeFormat("en-GB", {
    ...options,
    timeZone: "UTC",
  }).format(new Date(date));
}

const relative = new Intl.RelativeTimeFormat("en", {
  numeric: "auto",
});

export function timeAgo(at: string) {
  const seconds = (Date.parse(at) - Date.now()) / 1000;

  for (const [unit, size] of [
    ["day", 86_400],
    ["hour", 3_600],
    ["minute", 60],
  ] as const) {
    if (Math.abs(seconds) >= size) {
      return relative.format(Math.round(seconds / size), unit);
    }
  }

  return "just now";
}

/** Conversions between server timestamps and the signed-in user's time zone. */
export function useZone() {
  const timeZone = useAccount().me?.timezone ?? "UTC";

  // "YYYY-MM-DDTHH:MM", the format of <input type="datetime-local">
  const local = (at: string | number) =>
    new Intl.DateTimeFormat("sv-SE", {
      timeZone,
      dateStyle: "short",
      timeStyle: "short",
    })
      .format(new Date(at))
      .replace(" ", "T");

  return {
    local,

    localDate: (at: string) => local(at).slice(0, 10),

    today: () => local(Date.now()).slice(0, 10),

    dateTime: (at: string) =>
      new Intl.DateTimeFormat("en-GB", {
        timeZone,
        weekday: "short",
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(at)),

    toInstant: (value: string) => {
      const utc = Date.parse(value + "Z");
      const offset = Date.parse(local(utc) + "Z") - utc;

      return new Date(utc - offset).toISOString();
    },
  };
}
