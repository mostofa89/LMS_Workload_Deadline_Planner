"use client";

import Link from "next/link";

import { Suspense, useState } from "react";

import { useSearchParams } from "next/navigation";

import {
  fields,
  useLinkToken,
  useTask,
} from "../account";

import { api } from "../api";

export default function ResetPassword() {
  return (
    <Suspense fallback={<p>Loading…</p>}>
      <ResetPasswordForm />
    </Suspense>
  );
}

// Without a token: ask for a reset link. With one (from the email): set the password.
function ResetPasswordForm() {
  const { busy, run, message } = useTask();

  const [done, setDone] = useState(false);

  const email = useSearchParams().get("email");

  const token = useLinkToken();

  if (done) {
    return (
      <section>
        <h1>Password changed</h1>

        <p className="subtitle">
          Sign in with your new password.
        </p>

        <Link href="/login">Continue to sign in</Link>
      </section>
    );
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();

        const get = fields(e.currentTarget);

        run(async () => {
          if (!token) {
            const response = await api(
              "/auth/password-reset/request",
              "POST",
              { email: get("email").trim() }
            );

            return response.message;
          }

          if (
            get("password") !== get("confirm")
          ) {
            throw new Error("Passwords differ.");
          }

          await api(
            "/auth/password-reset/confirm",
            "POST",
            {
              token,
              new_password: get("password"),
            }
          );

          setDone(true);
        });
      }}
    >
      <h1>
        {token
          ? "Choose a new password"
          : "Forgot your password?"}
      </h1>

      <p className="subtitle">
        {token
          ? "You'll be signed out on all your devices."
          : "Enter your email and we'll send you a reset link."}
      </p>

      {token ? (
        <>
          <input
            name="password"
            type="password"
            placeholder="New password (12+ characters)"
            aria-label="New password (12+ characters)"
            autoComplete="new-password"
            minLength={12}
            required
          />

          <input
            name="confirm"
            type="password"
            placeholder="Confirm new password"
            aria-label="Confirm new password"
            autoComplete="new-password"
            required
          />
        </>
      ) : (
        <input
          name="email"
          type="email"
          placeholder="Institutional email"
          aria-label="Institutional email"
          autoComplete="email"
          defaultValue={email ?? ""}
          required
        />
      )}

      <button disabled={busy}>
        {token ? "Change password" : "Send reset link"}
      </button>

      {token && (
        <button
          type="button"
          className="text"
          disabled={busy}
          onClick={() => {
            window.location.hash = "";
          }}
        >
          Request a new link
        </button>
      )}

      <p role="status">{message}</p>

      <div className="links">
        <Link href="/login">Back to sign in</Link>
      </div>
    </form>
  );
}
