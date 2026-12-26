"use client";

import { useState } from "react";

import { useAccount, useData } from "../account";
import { QueryState } from "../_components/ui";

import { BoardView } from "./board";
import { NewBoard } from "./new-board";
import type { BoardSummary } from "./types";

export default function Projects() {
  const boards = useData<BoardSummary[]>("/workload/boards");

  const student = useAccount().me!.roles.includes("student");

  const [chosen, setChosen] = useState("");

  const [creating, setCreating] = useState(false);

  const board =
    boards.data?.find(({ id }) => id === chosen) ??
    boards.data?.[0];

  return (
    <div className="page wide">
      <div className="card-head">
        <h1>Projects</h1>

        <div className="row">
          {boards.data && boards.data.length > 1 && (
            <select
              aria-label="Project board"
              value={board?.id}
              onChange={(e) => setChosen(e.target.value)}
            >
              {boards.data.map(({ id, title }) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
            </select>
          )}

          {student && (
            <button
              type="button"
              className="secondary"
              onClick={() => setCreating(true)}
            >
              New board
            </button>
          )}
        </div>
      </div>

      {!boards.data ? (
        <div className="card">
          <QueryState query={boards} />
        </div>
      ) : board ? (
        <BoardView key={board.id} id={board.id} />
      ) : (
        <div className="card">
          <p className="muted">
            {student
              ? "You have no project boards yet. Create one for your group."
              : "Your students haven't created any project boards yet."}
          </p>
        </div>
      )}

      {creating && (
        <NewBoard
          onClose={() => setCreating(false)}
          onCreated={async (id) => {
            await boards.refetch();
            setChosen(id);
          }}
        />
      )}
    </div>
  );
}
