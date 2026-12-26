"use client";

import { useState } from "react";

import {
  fields,
  useData,
  useTask,
} from "../account";

import { api } from "../api";

type Session = {
  id: string;
  current: boolean;
  user_agent: string;
};

export default function Settings() {
  const sessions = useData<Session[]>(
    "/auth/sessions"
  );

  const mfa = useData<{
    enrolled: boolean;
    exempt?: boolean;
  }>("/auth/mfa");

  const { busy, run, message } = useTask();

  const [secret, setSecret] = useState("");

  const [codes, setCodes] =
    useState<string[]>([]);

  return (
    <>
      <h1>Account security</h1>

      <p role="status">{message}</p>

      <form
        onSubmit={(e) => {
          e.preventDefault();

          const form = e.currentTarget;

          const get = fields(form);

          run(async () => {
            const response = await api(
              "/auth/password/change",
              "POST",
              {
                current_password: get("old"),
                new_password: get("new"),
              }
            );

            form.reset();

            await sessions.refetch();

            return response.message;
          });
        }}
      >
        <input
          type="password"
          name="old"
          placeholder="Current password"
          aria-label="Current password"
          required
        />

        <input
          type="password"
          name="new"
          placeholder="New password"
          aria-label="New password"
          minLength={12}
          required
        />

        <button disabled={busy}>
          Change password
        </button>
      </form>

      {mfa.data &&
        !mfa.data.exempt &&
        !mfa.data.enrolled &&
        !codes.length && (
          <form
            onSubmit={(e) => {
              e.preventDefault();

              const get = fields(
                e.currentTarget
              );

              run(async () => {
                if (!secret) {
                  const response = await api<{
                    secret: string;
                  }>(
                    "/auth/mfa/totp/start",
                    "POST",
                    {}
                  );

                  setSecret(response.secret);

                  return;
                }

                const response = await api<{
                  recovery_codes: string[];
                }>(
                  "/auth/mfa/totp/confirm",
                  "POST",
                  {
                    code: get("code"),
                  }
                );

                setCodes(
                  response.recovery_codes
                );

                setSecret("");

                await mfa.refetch();
              });
            }}
          >
            {secret && (
              <>
                <code>
                  Authenticator key: {secret}
                </code>

                <input
                  name="code"
                  placeholder="Verification code"
                  aria-label="Verification code"
                  required
                />
              </>
            )}

            <button disabled={busy}>
              {secret
                ? "Confirm setup"
                : "Set up authenticator"}
            </button>
          </form>
        )}

      {mfa.data?.enrolled && !mfa.data.exempt && (
        <p>Authenticator enabled</p>
      )}

      {codes.length > 0 && (
        <section>
          Save your recovery codes

          {codes.map((code) => (
            <code key={code}>{code}</code>
          ))}
        </section>
      )}

      <section>
        <h2>Signed-in sessions</h2>

        <p>
          {sessions.error?.message ||
            mfa.error?.message}
        </p>

        {sessions.data?.map((session) => (
          <article key={session.id}>
            {session.user_agent || "Device"}

            {session.current ? (
              " · Current session"
            ) : (
              <button
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await api(
                      "/auth/sessions/" +
                        encodeURIComponent(
                          session.id
                        ),
                      "DELETE"
                    );

                    await sessions.refetch();
                  })
                }
              >
                Sign out device
              </button>
            )}
          </article>
        ))}

        <button
          disabled={busy}
          onClick={() =>
            run(async () => {
              const response = await api(
                "/auth/logout-all",
                "POST",
                {}
              );

              await sessions.refetch();

              return response.message;
            })
          }
        >
          Sign out other sessions
        </button>
      </section>
    </>
  );
}