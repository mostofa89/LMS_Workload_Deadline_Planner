"use client";

import { fields, useTask } from "../account";
import { api } from "../api";
import { Dialog, closeDialog } from "../_components/ui";
import { timeAgo, useZone } from "../dates";

import {
  boardPath,
  memberName,
  type Board,
  type Card,
} from "./types";

/** Adds a task, or shows and edits an existing one. */
export function CardDialog({
  board,
  card,
  canEdit,
  refresh,
  onClose,
}: {
  board: Board;
  card?: Card;
  canEdit: boolean;
  refresh: () => Promise<unknown>;
  onClose: () => void;
}) {
  const { busy, run, message } = useTask();

  const { local, toInstant } = useZone();

  const cards = boardPath(board.id) + "/cards";

  const path = cards + "/" + card?.id;

  async function patch(body: Partial<Card>) {
    await api(path, "PATCH", body);
    await refresh();
  }

  return (
    <Dialog
      title={card ? card.title : "Add task"}
      onClose={onClose}
    >
      <div className="stack">
        <form
          onSubmit={(e) => {
            e.preventDefault();

            const form = e.currentTarget;

            const get = fields(form);

            run(async () => {
              await api(
                card ? path : cards,
                card ? "PATCH" : "POST",
                {
                  title: get("title"),
                  column_id: get("column_id"),
                  assignee_id: get("assignee_id") || null,
                  due_at: get("due_at")
                    ? toInstant(get("due_at"))
                    : null,
                  estimated_hours: Number(get("estimated_hours")),
                  labels: get("labels")
                    .split(",")
                    .map((label) => label.trim())
                    .filter(Boolean),
                },
              );

              await refresh();

              closeDialog(form);
            });
          }}
        >
          <fieldset disabled={!canEdit || busy}>
            <label className="full">
              Title
              <input
                name="title"
                maxLength={200}
                defaultValue={card?.title}
                required
              />
            </label>

            <label>
              Column
              <select
                name="column_id"
                defaultValue={card?.column_id}
              >
                {board.columns.map(({ id, name }) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Assignee
              <select
                name="assignee_id"
                defaultValue={card?.assignee_id ?? ""}
              >
                <option value="">Unassigned</option>

                {board.members.map(({ id, name }) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>

            <label>
              Due
              <input
                name="due_at"
                type="datetime-local"
                defaultValue={
                  card?.due_at ? local(card.due_at) : ""
                }
              />
            </label>

            <label>
              Estimated hours
              <input
                name="estimated_hours"
                type="number"
                min={card ? 0 : 0.25}
                max={500}
                step={0.25}
                defaultValue={card?.estimated_hours ?? 1}
                required
              />
            </label>

            <label className="full">
              Labels, separated by commas
              <input
                name="labels"
                defaultValue={card?.labels.join(", ")}
              />
            </label>
          </fieldset>

          {canEdit && (
            <div className="row">
              <button disabled={busy}>
                {card ? "Save" : "Add task"}
              </button>

              {card && (
                <button
                  type="button"
                  className="danger"
                  disabled={busy}
                  onClick={(e) => {
                    const button = e.currentTarget;

                    if (!confirm(`Delete “${card.title}”?`)) {
                      return;
                    }

                    run(async () => {
                      await api(path, "DELETE");
                      closeDialog(button);
                      await refresh();
                    });
                  }}
                >
                  Delete
                </button>
              )}
            </div>
          )}
        </form>

        <p role="alert">{message}</p>

        {card && (
          <>
            <h3>Checklist</h3>

            <ul className="checklist">
              {card.checklist.map((item, index) => (
                <li key={index}>
                  <label>
                    <input
                      type="checkbox"
                      checked={item.done}
                      disabled={!canEdit || busy}
                      onChange={() =>
                        run(() =>
                          patch({
                            checklist: card.checklist.map(
                              (other, i) =>
                                i === index
                                  ? {
                                      ...item,
                                      done: !item.done,
                                    }
                                  : other,
                            ),
                          }),
                        )
                      }
                    />
                    {item.text}
                  </label>

                  {canEdit && (
                    <button
                      type="button"
                      className="text"
                      disabled={busy}
                      aria-label={`Remove ${item.text}`}
                      onClick={() =>
                        run(() =>
                          patch({
                            checklist: card.checklist.filter(
                              (_, i) => i !== index,
                            ),
                          }),
                        )
                      }
                    >
                      ✕
                    </button>
                  )}
                </li>
              ))}
            </ul>

            {canEdit ? (
              <LineForm
                label="New checklist item"
                action="Add item"
                maxLength={300}
                busy={busy}
                run={run}
                onSubmit={(text) =>
                  patch({
                    checklist: [
                      ...card.checklist,
                      { text, done: false },
                    ],
                  })
                }
              />
            ) : (
              !card.checklist.length && (
                <p className="muted">No checklist.</p>
              )
            )}

            <h3>Comments</h3>

            {card.comments.length ? (
              <ul className="feed">
                {card.comments.map((comment) => (
                  <li key={comment.id}>
                    <b>{memberName(board, comment.actor_id)}</b>{" "}
                    <small className="muted">
                      {timeAgo(comment.created_at)}
                    </small>
                    <p>{comment.text}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No comments yet.</p>
            )}

            {canEdit && (
              <LineForm
                label="Write a comment"
                action="Comment"
                maxLength={4000}
                busy={busy}
                run={run}
                onSubmit={async (text) => {
                  await api(path + "/comments", "POST", {
                    text,
                  });
                  await refresh();
                }}
              />
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}

function LineForm({
  label,
  action,
  maxLength,
  busy,
  run,
  onSubmit,
}: {
  label: string;
  action: string;
  maxLength: number;
  busy: boolean;
  run: (job: () => Promise<unknown>) => void;
  onSubmit: (text: string) => Promise<void>;
}) {
  return (
    <form
      className="line"
      onSubmit={(e) => {
        e.preventDefault();

        const form = e.currentTarget;

        const text = fields(form)("text").trim();

        if (text) {
          run(async () => {
            await onSubmit(text);
            form.reset();
          });
        }
      }}
    >
      <input
        name="text"
        placeholder={label}
        aria-label={label}
        maxLength={maxLength}
        required
      />

      <button className="secondary" disabled={busy}>
        {action}
      </button>
    </form>
  );
}
