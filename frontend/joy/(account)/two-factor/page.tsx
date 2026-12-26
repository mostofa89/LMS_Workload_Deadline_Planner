"use client";

import Link from "next/link";

import {
  useState,
  useEffect,
  useRef,
} from "react";

import {
  fields,
  useAccount,
  useTask,
} from "../account";

import { api } from "../api";

type Result = {
  access_token: string;
  recovery_codes?: string[];
};

export default function TwoFactor() {
  const { pending, finish } = useAccount();

  const { busy, run, message } = useTask();

  const [result, setResult] =
    useState<Result | null>(null);

  const [secret, setSecret] = useState("");

  const [error, setError] = useState("");

  const started = useRef(false);

  const mfa_token = pending?.mfa_token;

  const enroll =
    pending?.status ===
    "mfa_enrollment_required";

  useEffect(() => {
    if (
      enroll &&
      mfa_token &&
      !started.current
    ) {
      started.current = true;

      api<{ secret: string }>(
        "/auth/mfa/enrollment/start",
        "POST",
        { mfa_token }
      )
        .then((response) =>
          setSecret(response.secret)
        )
        .catch((error) =>
          setError(error.message)
        );
    }
  }, [enroll, mfa_token]);

  if (!mfa_token) {
    return (
      <Link href="/login">
        Sign in again
      </Link>
    );
  }

  if (result) {
    return (
      <section>
        <h1>Save your recovery codes</h1>

        {result.recovery_codes?.map(
          (code) => (
            <code key={code}>{code}</code>
          )
        )}

        <button
          disabled={busy}
          onClick={() =>
            run(() =>
              finish({
                status: "authenticated",
                ...result,
              })
            )
          }
        >
          Continue
        </button>

        <p>{message}</p>
      </section>
    );
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();

        const get = fields(e.currentTarget);

        run(async () => {
          const response = await api<Result>(
            enroll
              ? "/auth/mfa/enrollment/confirm"
              : "/auth/mfa/verify",

            "POST",

            {
              mfa_token,

              code: get("code").trim(),

              method: enroll
                ? undefined
                : get("method"),
            }
          );

          if (enroll) {
            setResult(response);
          } else {
            await finish({
              status: "authenticated",
              ...response,
            });
          }
        });
      }}
    >
      <h1>Two-step verification</h1>

      {enroll ? (
        <p>
          Authenticator key:{" "}
          {error || secret || "Loading…"}
        </p>
      ) : (
        <select
          name="method"
          aria-label="Verification method"
        >
          {(pending?.methods?.length
            ? pending.methods
            : ["totp"]
          ).map((method) => (
            <option
              key={method}
              value={method}
            >
              {method.replaceAll("_", " ")}
            </option>
          ))}
        </select>
      )}

      {pending?.methods?.includes("email") && (
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() =>
            run(async () => {
              const response = await api(
                "/auth/mfa/send-code",
                "POST",
                {
                  mfa_token,
                  channel: "email",
                }
              );

              return response.message;
            })
          }
        >
          Email me a code
        </button>
      )}

      <input
        name="code"
        autoComplete="one-time-code"
        placeholder="Verification code"
        aria-label="Verification code"
        required
      />

      <button
        disabled={busy || (enroll && !secret)}
      >
        Confirm and continue
      </button>

      <p>{message}</p>
    </form>
  );
}