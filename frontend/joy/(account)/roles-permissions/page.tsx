"use client";

import { useState } from "react";

import {
  useAccount,
  useData,
  useTask,
} from "../account";

import { api } from "../api";

type Flags = Record<string, boolean>;

type Role = {
  key: string;
  capabilities: string[];
};

export default function Permissions() {
  const roles = useData<Role[]>(
    "/auth/admin/roles"
  );

  const overrides = useData<
    Record<string, Flags>
  >("/auth/admin/permissions");

  const { me, reload } = useAccount();

  const [edits, setEdits] = useState<
    Record<string, Flags>
  >({});

  const { busy, run, message } = useTask();

  const keys = [
    ...new Set(
      roles.data?.flatMap(
        (role) => role.capabilities
      )
    ),
  ];

  function save(
    role: string,
    reset = false
  ) {
    if (
      reset &&
      !confirm(
        `Reset all overrides for ${role}?`
      )
    ) {
      return;
    }

    run(async () => {
      await api(
        "/auth/admin/permissions/" +
          encodeURIComponent(role),

        "PUT",

        reset
          ? {
              overrides: {},
              reset: true,
            }
          : {
              // The backend replaces the whole set, so keep the earlier ones.
              overrides: {
                ...overrides.data?.[role],
                ...edits[role],
              },
            }
      );

      setEdits((previous) => ({
        ...previous,
        [role]: {},
      }));

      await overrides.refetch();

      if (me?.roles.includes(role)) {
        await reload();
      }

      return (
        "Permissions updated for " + role
      );
    });
  }

  return (
    <section>
      <h1>Roles and permissions</h1>

      <p>
        {roles.error?.message ||
          overrides.error?.message ||
          message}
      </p>

      <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Role</th>

            <th>Actions</th>

            {keys.map((key) => (
              <th key={key}>
                {key}
              </th>
            ))}
          </tr>
        </thead>

        <tbody>
          {overrides.data && roles.data?.map(
            ({ key: role, capabilities }) => (
              <tr key={role}>
                <th>{role}</th>

                <td>
                  <button
                    disabled={
                      busy ||
                      !Object.keys(
                        edits[role] ?? {}
                      ).length
                    }
                    onClick={() =>
                      save(role)
                    }
                  >
                    Save
                  </button>

                  <button
                    disabled={busy}
                    onClick={() =>
                      save(role, true)
                    }
                  >
                    Reset
                  </button>
                </td>

                {keys.map((key) => (
                  <td key={key}>
                    <input
                      type="checkbox"

                      aria-label={
                        role + " " + key
                      }

                      disabled={busy}

                      checked={
                        edits[role]?.[key] ??
                        overrides.data[role]?.[key] ??
                        capabilities.includes(key)
                      }

                      onChange={(e) => {
                        const value =
                          e.target.checked;

                        setEdits(
                          (previous) => ({
                            ...previous,

                            [role]: {
                              ...previous[role],

                              [key]: value,
                            },
                          })
                        );
                      }}
                    />
                  </td>
                ))}
              </tr>
            )
          )}
        </tbody>
      </table>
      </div>
    </section>
  );
}