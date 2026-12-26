"use client";

import { useState } from "react";
import Link from "next/link";

import { useRouter } from "next/navigation";

import {
  fields,
  useAccount,
  useTask,
} from "../account";

import { api, type Login } from "../api";

export default function Register() {
  const [type, setType] = useState("student");

  const { pending, finish } = useAccount();

  const sso =
    pending?.status === "signup_required"
      ? pending
      : null;

  const { busy, run, message } = useTask();

  const router = useRouter();

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();

        const get = fields(e.currentTarget);

        run(async () => {
          const email = get("email")
            .trim()
            .toLowerCase();

          const body = {
            account_type: type,

            full_name: get("name").trim(),

            timezone:
              Intl.DateTimeFormat()
                .resolvedOptions()
                .timeZone,

            ...(type === "parent"
              ? {
                  guardian_code: get("key").trim(),
                }
              : {
                  registration_key: get("key").trim(),
                }),
          };

          if (sso) {
            const result = await api<Login>(
              "/auth/signup/sso",
              "POST",
              {
                ...body,
                signup_token: sso.signup_token,
              }
            );

            await finish(result);

            return;
          }

          if (
            get("password") !== get("confirm")
          ) {
            throw new Error(
              "Passwords differ."
            );
          }

          await api("/auth/signup", "POST", {
            ...body,
            email,
            password: get("password"),
          });

          router.push(
            "/verify-email?email=" +
              encodeURIComponent(email)
          );
        });
      }}
    >
      <h1>Create your account</h1>
      <p className="subtitle">Pick your account type to get started.</p>

      <select
        value={type}
        onChange={(e) =>
          setType(e.target.value)
        }
        aria-label="Account type"
      >
        <option value="student">
          Student
        </option>

        <option value="staff">
          Staff
        </option>

        <option value="parent">
          Parent or guardian
        </option>
      </select>

      <input
        name="name"
        placeholder="Full name"
        aria-label="Full name"
        defaultValue={sso?.full_name}
        required
      />

      <input
        name="email"
        type="email"
        placeholder="Email"
        aria-label="Email"
        defaultValue={sso?.email}
        readOnly={!!sso}
        required
      />

      <input
        name="key"
        placeholder={
          type === "parent"
            ? "Guardian invite code"
            : "Registration key"
        }
        required
      />

      {!sso && (
        <>
          <input
            name="password"
            type="password"
            placeholder="Password (12+ characters)"
            aria-label="Password (12+ characters)"
            minLength={12}
            required
          />

          <input
            name="confirm"
            type="password"
            placeholder="Confirm password"
            aria-label="Confirm password"
            required
          />
        </>
      )}

      <button disabled={busy}>
        Create account
      </button>

      <p role="status">{message}</p>

      <div className="links">
        <Link href="/login">Already have an account? Sign in</Link>
      </div>
    </form>
  );
}