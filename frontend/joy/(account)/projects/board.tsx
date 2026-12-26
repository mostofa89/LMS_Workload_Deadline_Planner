"use client";

import { useState } from "react";

import {
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  TouchSensor,
  pointerWithin,
  rectIntersection,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type Announcements,
  type CollisionDetection,
  type KeyboardCoordinateGetter,
} from "@dnd-kit/core";

import { useQueryClient } from "@tanstack/react-query";

import { useAccount, useData } from "../account";
import { api } from "../api";
import { QueryState } from "../_components/ui";
import { timeAgo, useZone } from "../dates";

import { CardDialog } from "./card-dialog";

import {
  boardPath,
  initials,
  memberName,
  type Activity,
  type Board,
  type Card,
  type Column,
} from "./types";

const hoursOf = (cards: Card[]) =>
  cards.reduce((n, card) => n + card.estimated_hours, 0);

const isOverdue = (card: Card, column: Column) =>
  !column.done &&
  card.due_at !== null &&
  Date.parse(card.due_at) < Date.now();

/** The column under the pointer; the keyboard has no pointer, so use the card itself. */
const columnUnder: CollisionDetection = (args) =>
  args.pointerCoordinates
    ? pointerWithin(args)
    : rectIntersection(args);

/** Left and right arrows carry a card to the next column. */
const toNextColumn: KeyboardCoordinateGetter = (
  event,
  { currentCoordinates, context },
) => {
  const step = { ArrowLeft: -1, ArrowRight: 1 }[event.code] ?? 0;

  if (!step) return;

  event.preventDefault();

  const columns = context.droppableContainers
    .getEnabled()
    .flatMap(({ id }) => context.droppableRects.get(id) ?? [])
    .sort((a, b) => a.left - b.left);

  const current = columns.findIndex(
    ({ left, right }) =>
      currentCoordinates.x >= left &&
      currentCoordinates.x < right,
  );

  const target = columns[current + step];

  return (
    target && {
      x: target.left + 10,
      y: currentCoordinates.y,
    }
  );
};

export function BoardView({ id }: { id: string }) {
  const path = boardPath(id);

  const query = useData<Board>(path);

  const activity = useData<Activity[]>(
    path + "/activity?limit=20",
  );

  const client = useQueryClient();

  const me = useAccount().me!;

  const [dragged, setDragged] = useState<string | null>(null);

  const [open, setOpen] = useState<string | null>(null);

  const [message, setMessage] = useState("");

  const sensors = useSensors(
    useSensor(MouseSensor, {
      activationConstraint: { distance: 6 },
    }),
    useSensor(TouchSensor, {
      activationConstraint: { delay: 200, tolerance: 6 },
    }),
    useSensor(KeyboardSensor, {
      coordinateGetter: toNextColumn,
    }),
  );

  const board = query.data;

  if (!board) {
    return (
      <div className="card">
        <QueryState query={query} />
      </div>
    );
  }

  // Course staff can read a board; only its student members can change it.
  const canEdit =
    me.roles.includes("student") &&
    board.members.some((member) => member.id === me.id);

  const cardOf = (cardId: unknown) =>
    board.cards.find((card) => card.id === cardId);

  const columnName = (columnId: unknown) =>
    board.columns.find((column) => column.id === columnId)?.name;

  const refresh = () =>
    Promise.all([query.refetch(), activity.refetch()]);

  function place(cardId: string, column_id: string) {
    client.setQueryData<Board>(
      [path],
      (current) =>
        current && {
          ...current,
          cards: current.cards.map((card) =>
            card.id === cardId ? { ...card, column_id } : card,
          ),
        },
    );
  }

  async function move(card: Card, column_id: string) {
    setMessage("");

    client.cancelQueries({ queryKey: [path] });

    place(card.id, column_id);

    try {
      await api(`${path}/cards/${card.id}`, "PATCH", {
        column_id,
      });
    } catch (error) {
      place(card.id, card.column_id);

      setMessage(
        `“${card.title}” was moved back. ${(error as Error).message}`,
      );
    }

    await refresh();
  }

  const announcements: Announcements = {
    onDragStart: ({ active }) =>
      `Picked up ${cardOf(active.id)?.title}. Use the left and right arrows to change column.`,
    onDragOver: ({ over }) =>
      over
        ? `Over ${columnName(over.id)}.`
        : "Not over a column.",
    onDragEnd: ({ active, over }) =>
      `${cardOf(active.id)?.title} dropped in ${columnName(over?.id) ?? "its old column"}.`,
    onDragCancel: ({ active }) =>
      `Moving ${cardOf(active.id)?.title} was cancelled.`,
  };

  const done = board.cards.filter(
    (card) =>
      board.columns.find((column) => column.id === card.column_id)
        ?.done,
  );

  const draggedCard = cardOf(dragged);

  const openCard = cardOf(open);

  return (
    <>
      <div className="card-head">
        <div>
          <h2>{board.title}</h2>

          <p className="muted">
            {done.length} of {board.cards.length} tasks done ·{" "}
            {hoursOf(board.cards)} estimated hours
          </p>
        </div>

        <div className="row">
          <ul className="avatars" aria-label="Members">
            {board.members.map((member) => (
              <li key={member.id} title={member.name}>
                <span aria-hidden="true">
                  {initials(member.name)}
                </span>
                <span className="sr-only">{member.name}</span>
              </li>
            ))}
          </ul>

          {canEdit && (
            <button type="button" onClick={() => setOpen("new")}>
              Add task
            </button>
          )}
        </div>
      </div>

      <p role="alert">{message}</p>

      <div className="with-aside">
        <DndContext
          id={id}
          sensors={sensors}
          collisionDetection={columnUnder}
          accessibility={{
            announcements,
            screenReaderInstructions: {
              draggable:
                "Press Space to pick up this task, the arrow keys to change column, Space to drop it, or Escape to cancel.",
            },
          }}
          onDragStart={({ active }) =>
            setDragged(String(active.id))
          }
          onDragCancel={() => setDragged(null)}
          onDragEnd={({ active, over }) => {
            setDragged(null);

            const card = cardOf(active.id);

            if (card && over && over.id !== card.column_id) {
              move(card, String(over.id));
            }
          }}
        >
          <div
            className="board"
            style={{
              gridTemplateColumns: `repeat(${board.columns.length}, minmax(190px, 1fr))`,
            }}
          >
            {board.columns.map((column) => (
              <BoardColumn
                key={column.id}
                column={column}
                board={board}
                canEdit={canEdit}
                onOpen={setOpen}
              />
            ))}
          </div>

          <DragOverlay>
            {draggedCard && (
              <div className="task" data-dragging>
                <b>{draggedCard.title}</b>
              </div>
            )}
          </DragOverlay>
        </DndContext>

        <div className="card">
          <h2>Activity</h2>

          {!activity.data ? (
            <QueryState query={activity} />
          ) : (
            <ul className="feed">
              {activity.data.map((event) => (
                <li key={event.id}>
                  <b>{event.actor ?? "Former member"}</b>{" "}
                  {describe(event, columnName)}{" "}
                  <small className="muted">
                    {timeAgo(event.created_at)}
                  </small>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {(open === "new" || openCard) && (
        <CardDialog
          key={open}
          board={board}
          card={openCard}
          canEdit={canEdit}
          refresh={refresh}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

function describe(
  { action, details }: Activity,
  columnName: (id: unknown) => string | undefined,
) {
  const title = `“${details.card_title}”`;

  switch (action) {
    case "board_created":
      return "created the board";
    case "columns_updated":
      return "changed the columns";
    case "card_created":
      return `added ${title}`;
    case "card_moved":
      return `moved ${title} to ${
        columnName(details.changes?.column_id.to) ??
        "a removed column"
      }`;
    case "card_updated":
      return `edited ${title}`;
    case "card_deleted":
      return `deleted ${title}`;
    case "comment_added":
      return `commented on ${title}`;
    case "file_attached":
      return `attached a file to ${title}`;
    case "file_removed":
      return `removed a file from ${title}`;
    default:
      return action.replaceAll("_", " ");
  }
}

type ColumnProps = {
  board: Board;
  column: Column;
  canEdit: boolean;
  onOpen: (id: string) => void;
};

function BoardColumn({
  board,
  column,
  canEdit,
  onOpen,
}: ColumnProps) {
  const { setNodeRef, isOver } = useDroppable({
    id: column.id,
  });

  const cards = board.cards.filter(
    (card) => card.column_id === column.id,
  );

  return (
    <div ref={setNodeRef} className="column" data-over={isOver}>
      <h3>
        {column.name}
        <small>
          {cards.length} · {hoursOf(cards)}h
        </small>
      </h3>

      {cards.map((card) => (
        <TaskCard
          key={card.id}
          card={card}
          board={board}
          column={column}
          canEdit={canEdit}
          onOpen={onOpen}
        />
      ))}

      {!cards.length && <p className="muted">No tasks</p>}
    </div>
  );
}

function TaskCard({
  board,
  card,
  column,
  canEdit,
  onOpen,
}: ColumnProps & { card: Card }) {
  const { dateTime } = useZone();

  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    isDragging,
  } = useDraggable({ id: card.id, disabled: !canEdit });

  const overdue = isOverdue(card, column);

  const checked = card.checklist.filter(
    (item) => item.done,
  ).length;

  const assignee = memberName(board, card.assignee_id);

  return (
    // The mouse and touch can drag the whole card; the keyboard uses its handle.
    <div
      ref={setNodeRef}
      className="task"
      data-moving={isDragging}
      {...listeners}
    >
      <div className="card-head">
        <button
          type="button"
          className="text"
          onClick={() => onOpen(card.id)}
        >
          {card.title}
        </button>

        {canEdit && (
          <button
            ref={setActivatorNodeRef}
            type="button"
            className="handle"
            {...attributes}
            aria-label={`Move ${card.title}`}
          >
            ⠿
          </button>
        )}
      </div>

      {card.labels.length > 0 && (
        <div className="row">
          {card.labels.map((label) => (
            <span key={label} className="chip">
              {label}
            </span>
          ))}
        </div>
      )}

      {card.checklist.length > 0 && (
        <label className="progress">
          <progress value={checked} max={card.checklist.length} />
          {checked}/{card.checklist.length}
          <span className="sr-only"> checklist items done</span>
        </label>
      )}

      {card.due_at && (
        <p className={overdue ? "overdue" : "muted"}>
          {overdue && "Overdue · "}
          {dateTime(card.due_at)}
        </p>
      )}

      <div className="task-foot">
        <span>{card.estimated_hours}h</span>

        <span>
          💬 {card.comments.length}
          <span className="sr-only"> comments</span>
        </span>

        <span>
          📎 {card.attachments.length}
          <span className="sr-only"> attachments</span>
        </span>

        <span className="assignee" title={assignee}>
          {card.assignee_id ? initials(assignee) : "–"}
          <span className="sr-only">{assignee}</span>
        </span>
      </div>
    </div>
  );
}
