export type Column = { id: string; name: string; done: boolean };

export type BoardSummary = {
  id: string;
  title: string;
  columns: Column[];
};

export type Card = {
  id: string;
  title: string;
  column_id: string;
  assignee_id: string | null;
  due_at: string | null;
  estimated_hours: number;
  labels: string[];
  checklist: { text: string; done: boolean }[];
  comments: {
    id: string;
    actor_id: string;
    text: string;
    created_at: string;
  }[];
  attachments: { id: string }[];
};

export type Board = BoardSummary & {
  members: { id: string; name: string }[];
  cards: Card[];
};

export type Activity = {
  id: string;
  actor: string | null;
  action: string;
  details: {
    card_title?: string;
    changes?: Record<string, { to: unknown }>;
  };
  created_at: string;
};

export const boardPath = (id: string) => "/workload/boards/" + id;

export const memberName = (board: Board, id: string | null) =>
  id
    ? (board.members.find((member) => member.id === id)?.name ??
      "Former member")
    : "Unassigned";

export const initials = (name: string) =>
  name
    .split(/\s+/)
    .map((word) => word[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
