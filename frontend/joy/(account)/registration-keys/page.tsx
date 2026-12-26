"use client";

import { useState } from "react";

import {
  fields,
  useData,
  useTask,
} from "../account";

import { api } from "../api";

type Key = {
  id: string;
  role_key: string;
  key_hint: string;
  uses: number;
  max_uses: number;
  expires_at: string;
  revoked_at: string | null;
};

const path = "/auth/registration-keys";

// SIGNUP_KEY_ROLES in backend/app/controllers/roles.py
const roleKeys = [
  "student",
  "instructor",
  "teaching_assistant",
  "coordinator",
  "department_head",
  "advisor",
  "exam_controller",
  "registrar",
  "admin",
  "superadmin",
  "support",
];

function keyStatus(key: Key) {
  if (key.revoked_at) return "revoked";
  if (new Date(key.expires_at) < new Date()) return "expired";
  return key.uses < key.max_uses ? "active" : "used up";
}

export default function RegistrationKeys() {
  const keys = useData<Key[]>(path);

  const [fresh, setFresh] = useState("");

  const { busy, run, message } = useTask();

  function revoke(key: Key) {
    if (!confirm("Revoke key?")) {
      return;
    }

    run(async () => {
      await api(
        path +
          "/" +
          encodeURIComponent(key.id) +
          "/revoke",
        "POST",
        {
          reason:
            "Revoked from registration keys",
        }
      );

      setFresh("");

      await keys.refetch();
    });
  }

  return (
    <section>
      <h1>Registration keys</h1>

      <form
        onSubmit={(e) => {
          e.preventDefault();

          const role_key = fields(
            e.currentTarget
          )("role_key");

          run(async () => {
            const key = await api<{
              raw_key: string;
            }>(
              path,
              "POST",
              {
                role_key,
                label:
                  "Issued from admin console",
              }
            );

            setFresh(key.raw_key);

            await keys.refetch();
          });
        }}
      >
        <select
          name="role_key"
          aria-label="Role"
        >
          {roleKeys.map((role) => (
            <option key={role}>
              {role}
            </option>
          ))}
        </select>

        <button disabled={busy}>
          Generate key
        </button>
      </form>

      {fresh && (
        <p>
          Copy this key now{" "}
          <code>{fresh}</code>
        </p>
      )}

      <p>
        {keys.error?.message ||
          message}
      </p>

      {keys.data?.length === 0 && (
        <p>No registration keys yet</p>
      )}

      {keys.data?.map((key) => (
        <article key={key.id}>
          ••••{key.key_hint} · {key.role_key} ·{" "}
          {keyStatus(key)}

          {keyStatus(key) === "active" && (
            <button
              disabled={busy}
              className="danger"
              onClick={() =>
                revoke(key)
              }
            >
              Revoke
            </button>
          )}

        </article>
      ))}
    </section>
  );
}