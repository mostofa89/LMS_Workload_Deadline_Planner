"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import {
  fields,
  useAccount,
  useTask,
} from "../account";

import { api, type Login } from "../api";
import { SsoButtons } from "../_components/sso-buttons";

export default function LoginPage() {
  const { finish, me } = useAccount();

  const { busy, run, message } = useTask();

  const router = useRouter();

  if (me) {
    return (
      <Link href="/settings">
        Open account security
      </Link>
    );
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();

        const get = fields(e.currentTarget);

        run(async () => {
          const email = get("email")
            .trim()
            .toLowerCase();

          try {
            const result = await api<Login>(
              "/auth/login",
              "POST",
              {
                email,
                password: get("password"),
              }
            );

            await finish(result);
          } catch (error) {
            if (
              (error as { code?: string }).code !==
              "EMAIL_NOT_VERIFIED"
            ) {
              throw error;
            }

            router.push(
              "/verify-email?email=" +
                encodeURIComponent(email)
            );
          }
        });
      }}
    >
      <h1>Hello again!</h1>
      <p className="subtitle">Sign in to carry on.</p>

      <input
        name="email"
        type="email"
        placeholder="Institutional email"
        aria-label="Institutional email"
        autoComplete="email"
        required
      />

      <input
        name="password"
        type="password"
        placeholder="Password"
        aria-label="Password"
        autoComplete="current-password"
        required
      />

      <button disabled={busy}>
        Sign in
      </button>

      <button
        type="button"
        className="text"
        disabled={busy}
        onClick={(e) => {
          const email = fields(
            e.currentTarget.form!
          )("email").trim();

          router.push(
            "/reset-password?email=" +
              encodeURIComponent(email)
          );
        }}
      >
        Forgot password?
      </button>

      <SsoButtons />

      <div className="links">
        <Link href="/signup">Create an account</Link>
      </div>

      <p role="status">{message}</p>
    </form>
  );
}