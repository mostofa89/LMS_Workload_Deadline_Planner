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

export default function VerifyEmail() {
  return (
    <Suspense
      fallback={<p>Loading verification…</p>}
    >
      <VerifyEmailForm />
    </Suspense>
  );
}

function VerifyEmailForm() {
  const { busy, run, message } = useTask();

  const [done, setDone] = useState(false);

  // Sign-up and sign-in pass the email; the emailed link carries a token.
  const email = useSearchParams().get("email");

  const token = useLinkToken();

  if (done) {
    return (
      <section>
        <h1>Email confirmed</h1>

        <p className="subtitle">
          Your account is ready. You can sign in now.
        </p>

        <Link href="/login">Continue to sign in</Link>
      </section>
    );
  }

  if (!token && !email) {
    return (
      <section>
        <h1>Verify email</h1>

        <p className="subtitle">
          Create your account first. We&apos;ll email
          you a code to confirm your address.
        </p>

        <Link href="/signup">Create an account</Link>
      </section>
    );
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();

        const get = fields(e.currentTarget);

        run(async () => {
          if (token) {
            await api(
              "/auth/email-verification/confirm",
              "POST",
              { token }
            );
          } else {
            await api(
              "/auth/email-verification/confirm-code",
              "POST",
              { email, code: get("code") }
            );
          }

          setDone(true);
        });
      }}
    >
      <h1>Verify email</h1>

      <p className="subtitle">
        {token
          ? "Confirm your email address to finish creating your account."
          : `Enter the six-digit code we sent to ${email}.`}
      </p>

      {!token && (
        <input
          name="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9]{6}"
          placeholder="Six-digit code"
          aria-label="Six-digit code"
          required
        />
      )}

      <button disabled={busy}>
        Verify email
      </button>

      {!token && (
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() =>
            run(async () => {
              const response = await api(
                "/auth/email-verification/resend",
                "POST",
                { email }
              );

              return response.message;
            })
          }
        >
          Resend code
        </button>
      )}

      <p role="status">{message}</p>

      <div className="links">
        <Link href="/login">Back to sign in</Link>
      </div>
    </form>
  );
}
