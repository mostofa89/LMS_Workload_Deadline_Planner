"use client";

import {
  useCallback,
  useEffect,
  useRef,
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
import { loginPath, saveNext, takeNext } from "./next-page";
import { pages, pagesFor } from "./pages";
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

  // Set by "Sign out", so the next person isn't sent to this person's last page.
  const signedOut = useRef(false);

  const router = useRouter();

  const path = usePathname();

  const isPublic = signInRoutes.some((url) =>
    path.startsWith(url)
  );

  const restoring = loading && !isPublic;

  const locked =
    !loading && !failure && !me && !isPublic;

  const clear = useCallback(() => {
    setToken("");

    setMe(null);

    setPending(null);

    client.clear();

    router.replace("/login");
  }, [client, router]);

  useEffect(() => {
    // Public forms share the root AuthProvider, which already restores the session.
    if (isPublic) return;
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

            // Links from other sites land here: the browser leaves out the Strict session cookies.
            if (window.location.pathname === "/login") {
              router.replace(takeNext());
            }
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
  }, [clear, router, isPublic]);

  useEffect(() => {
    if (path === "/login") {
      saveNext();
    }
  }, [path]);

  useEffect(() => {
    if (locked) {
      router.replace(
        signedOut.current ? "/login" : loginPath()
      );
    }
  }, [locked, router]);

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

      signedOut.current = false;

      router.replace(takeNext());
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
      signedOut.current = true;

      clear();
    }
  }

  if (restoring || locked) {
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

  const allowed = pagesFor(me);

  const home = allowed[0];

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
        {isPublic ? (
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
                    {allowed.map(([url, label]) => (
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
              {page && !allowed.includes(page) ? (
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