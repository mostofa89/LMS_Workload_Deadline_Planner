"use client";

import {
  useCallback,
  useEffect,
  useState,
} from "react";

import {
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

import Link from "next/link";

import {
  usePathname,
  useRouter,
} from "next/navigation";

import { Account, type Profile } from "./account";

import {
  api,
  restore,
  setToken,
  type Login,
} from "./api";

import { BrandPanel, Logo } from "./_components/brand";
import { STATUS, StatusPage } from "./_components/status-page";
import { AlertCount } from "./alerts/count";
import "./account.css";
import "./planner.css";

const signInRoutes = [
  "/login",
  "/signup",
  "/two-factor",
  "/verify-email",
  "/reset-password",
  "/sso",
];

const STAFF = [
  "advisor",
  "instructor",
  "teaching_assistant",
  "coordinator",
  "department_head",
  "exam_controller",
  "registrar",
  "support",
  "admin",
  "superadmin",
];

// Path, label, required capability, and the roles it is for (everyone if left out).
const pages: [string, string, string, string[]?][] = [
  ["/workload", "Workload", "courses.read"],

  ["/alerts", "Alerts", "courses.read"],

  [
    "/projects",
    "Projects",
    "",
    ["student", "instructor", "teaching_assistant"],
  ],

  ["/early-warning", "Early warning", "", STAFF],

  ["/settings", "Account security", ""],

  ["/users", "Users", "users.write"],

  [
    "/registration-keys",
    "Registration keys",
    "regkeys.manage",
  ],

  [
    "/roles-permissions",
    "Roles & permissions",
    "roles.read",
  ],
];

export default function Layout({
  children,
}: {
  children: React.ReactNode;
}) {
  const [client] = useState(
    () => new QueryClient()
  );

  const [me, setMe] =
    useState<Profile | null>(null);

  const [pending, setPending] =
    useState<Login | null>(null);

  const [loading, setLoading] = useState(true);

  // Set when the server can't be used at all.
  const [failure, setFailure] = useState(0);

  const router = useRouter();

  const path = usePathname();

  const clear = useCallback(() => {
    setToken("");

    setMe(null);

    setPending(null);

    client.clear();

    router.replace("/login");
  }, [client, router]);

  useEffect(() => {
    let live = true;

    window.addEventListener(
      "session-expired",
      clear
    );

    restore()
      .then(async (status) => {
        if (status >= 500 && live) {
          setFailure(status in STATUS ? status : 500);
        }

        if (status === 200 && live) {
          const profile =
            await api<Profile>("/auth/me");

          if (live) {
            setMe(profile);
          }
        }
      })
      .catch(() => {
        if (live) {
          setToken("");
        }
      })
      .finally(() => {
        if (live) {
          setLoading(false);
        }
      });

    return () => {
      live = false;

      window.removeEventListener(
        "session-expired",
        clear
      );
    };
  }, [clear]);

  async function reload() {
    setMe(await api<Profile>("/auth/me"));
  }

  async function finish(result: Login) {
    if (result.status === "authenticated") {
      if (!result.access_token) {
        throw new Error("Missing access token");
      }

      setToken(result.access_token);

      await reload();

      setPending(null);

      router.replace("/settings");
    } else {
      setPending(result);

      router.replace(
        result.status === "signup_required"
          ? "/signup"
          : "/two-factor"
      );
    }
  }

  async function signOut() {
    try {
      await api("/auth/logout", "POST");
    } catch {
      alert("Server sign-out could not be confirmed.");
    } finally {
      clear();
    }
  }

  if (loading) {
    return <p style={{ padding: 32 }}>Loading account…</p>;
  }

  if (failure) {
    return <StatusPage code={failure} />;
  }

  const page = pages.find(
    ([url]) =>
      path === url ||
      path.startsWith(url + "/")
  );

  const allowed = ([, , capability, roles]: (typeof pages)[0]) =>
    (!capability ||
      me?.capabilities.includes(capability)) &&
    (!roles ||
      me?.roles.some((role) => roles.includes(role)));

  if (page && !me) {
    return (
      <StatusPage
        code={401}
        message={`Sign in to open ${page[1]}.`}
      />
    );
  }

  const home = pages.find(allowed)!;

  return (
    <QueryClientProvider client={client}>
      <Account.Provider
        value={{
          me,
          pending,
          finish,
          reload,
        }}
      >
        {signInRoutes.some((url) => path.startsWith(url)) ? (
          <div className="lms auth-shell">
            <BrandPanel />
            <main className="auth-main">
              <div>{children}</div>
            </main>
          </div>
        ) : (
          <div className="lms app-shell">
            <aside className="sidebar">
              <Logo />
              {me && (
                <>
                  <nav>
                    {pages
                      .filter(allowed)
                      .map(([url, label]) => (
                        <Link
                          key={url}
                          href={url}
                          aria-current={path === url ? "page" : undefined}
                        >
                          {label}
                          {url === "/alerts" &&
                            me.roles.includes("student") && (
                              <AlertCount />
                            )}
                        </Link>
                      ))}
                  </nav>
                  <div className="who">
                    {me.full_name}
                    <small>
                      {me.roles.join(", ").replaceAll("_", " ")}
                    </small>
                    <button onClick={signOut}>Sign out</button>
                  </div>
                </>
              )}
            </aside>
            <main className="content">
              {page && !allowed(page) ? (
                <StatusPage
                  code={403}
                  message={`Your account doesn't have permission to open ${page[1]}. If you need it, ask your administrator.`}
                  links={[[home[0], `Go to ${home[1]}`]]}
                />
              ) : (
                children
              )}
            </main>
          </div>
        )}
      </Account.Provider>
    </QueryClientProvider>
  );
}