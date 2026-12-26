"use client";

import { fields, useData, useTask } from "../account";
import { api } from "../api";
import {
  Dialog,
  QueryState,
  closeDialog,
} from "../_components/ui";

import type { Board } from "./types";

type Section = {
  id: string;
  section: string;
  course: string;
  term: string;
};

export function NewBoard({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (id: string) => Promise<void>;
}) {
  const sections = useData<Section[]>(
    "/workload/boards/sections",
  );

  const { busy, run, message } = useTask();

  return (
    <Dialog title="New project board" onClose={onClose}>
      {!sections.data ? (
        <QueryState query={sections} />
      ) : !sections.data.length ? (
        <p className="muted">
          You need to be enrolled in a course section first.
        </p>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();

            const form = e.currentTarget;

            const get = fields(form);

            run(async () => {
              const board = await api<Board>(
                "/workload/boards",
                "POST",
                {
                  section_id: get("section_id"),
                  title: get("title"),
                  member_emails: get("member_emails")
                    .split(/[\s,;]+/)
                    .filter(Boolean),
                },
              );

              await onCreated(board.id);

              closeDialog(form);
            });
          }}
        >
          <label>
            Project name
            <input name="title" maxLength={160} required />
          </label>

          <label>
            Course section
            <select name="section_id" required>
              {sections.data.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.course} · section {item.section} ·{" "}
                  {item.term}
                </option>
              ))}
            </select>
          </label>

          <label>
            Teammates&apos; emails
            <textarea
              name="member_emails"
              rows={3}
              placeholder="One per line. They must be in the same section."
            />
          </label>

          <button disabled={busy}>Create board</button>

          <p role="alert">{message}</p>
        </form>
      )}
    </Dialog>
  );
}
