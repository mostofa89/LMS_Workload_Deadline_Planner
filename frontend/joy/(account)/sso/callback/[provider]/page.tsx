"use client";

import {
  Suspense,
  useEffect,
  useRef,
  useState,
} from "react";

import {
  useParams,
  useSearchParams,
} from "next/navigation";

import Link from "next/link";

import { useAccount } from "../../../account";

import {
  api,
  type Login,
} from "../../../api";

export default function Callback() {
  return (
    <Suspense fallback={<p>Signing in…</p>}>
      <CallbackForm />
    </Suspense>
  );
}

function CallbackForm() {
  const { provider } = useParams<{
    provider: string;
  }>();

  const params = useSearchParams();

  const { finish } = useAccount();

  const started = useRef(false);

  const [error, setError] = useState("");

  // Read callback parameters
  const code = params.get("code");

  const state = params.get("state");

  // Validate callback parameters during rendering
  const invalid =
    !["google", "apple", "github"].includes(provider) ||
    !code ||
    !state ||
    params.has("error");

  useEffect(() => {
    if (
      invalid ||
      !code ||
      !state ||
      started.current
    ) {
      return;
    }

    started.current = true;

    const query = new URLSearchParams({
      code,
      state,
    });

    // Send authentication request
    api<Login>(
      `/auth/sso/${provider}/callback?${query}`,
      "POST"
    )
      .then(finish)
      .catch((error) => {
        setError(error.message);
      });

  }, [invalid, code, state, provider, finish]);

  // Display validation or API errors
  if (invalid || error) {
    return (
      <p>
        {invalid
          ? "Sign-in cancelled or incomplete."
          : error}

        {" "}

        <Link href="/login">
          Try again
        </Link>
      </p>
    );
  }

  return <p>Signing in…</p>;
}