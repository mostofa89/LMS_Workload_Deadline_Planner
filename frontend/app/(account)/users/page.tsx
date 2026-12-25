"use client";

import { useState } from "react";

import {
  useData,
  useTask,
} from "../account";

import { api } from "../api";

type User = {
  id: string;
  full_name: string;
  email: string;
  roles: string[];
  status: string;
};

export default function Users() {
  const users = useData<User[]>(
    "/auth/admin/users"
  );

  const [search, setSearch] = useState("");

  const { busy, run, message } = useTask();

  return (
    <section>
      <h1>Users</h1>

      <input
        placeholder="Search name, email or role"
        aria-label="Search name, email or role"
        value={search}
        onChange={(e) =>
          setSearch(e.target.value)
        }
      />

      <p>
        {users.isLoading
          ? "Loading users…"
          : users.error?.message || message}
      </p>

      {users.data
        ?.filter((user) =>
          [
            user.full_name,
            user.email,
            ...user.roles,
          ]
            .join(" ")
            .toLowerCase()
            .includes(search.toLowerCase())
        )
        .map((user) => (
          <article key={user.id}>
            <strong>{user.full_name}</strong>

            {user.email} · {user.roles.join(", ")} ·{" "}
            {user.status}

            <button
              disabled={busy}
              onClick={() =>
                run(async () => {
                  const status =
                    user.status === "active"
                      ? "disabled"
                      : "active";

                  if (
                    !confirm(
                      `Set ${user.email} to ${status}?`
                    )
                  ) {
                    return;
                  }

                  await api(
                    "/auth/admin/users/" +
                      encodeURIComponent(
                        user.id
                      ) +
                      "/status",

                    "POST",

                    {
                      status,
                      reason:
                        "Updated from user management",
                    }
                  );

                  await users.refetch();
                })
              }
            >
              {user.status === "active"
                ? "Disable"
                : "Enable"}
            </button>

            <button
              disabled={busy}
              onClick={() =>
                run(async () => {
                  const response = await api(
                    "/auth/password-reset/request",

                    "POST",

                    {
                      email: user.email,
                    }
                  );

                  return response.message;
                })
              }
            >
              Send reset link
            </button>
          </article>
        ))}
    </section>
  );
}