import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import AppLayout from "./layout";

const user = vi.hoisted(() => ({ id: "one", role: "student" }));
vi.mock("@/contexts/auth-context", () => ({ useAuth: () => ({ user }) }));
vi.mock("@/components/layout/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => children }));
afterEach(cleanup);

it("discards private revisions and drafts on account or role changes", () => {
  const root = new QueryClient();
  const clients = new Set<QueryClient>();
  function Probe() {
    const client = useQueryClient();
    clients.add(client);
    return <div>{client.getQueryData<string>(["my-estimate", "same-task"]) ?? "empty"}</div>;
  }
  const tree = () => <QueryClientProvider client={root}><AppLayout><Probe /></AppLayout></QueryClientProvider>;
  const view = render(tree());
  const first = [...clients][0];
  first.setQueryData(["my-estimate", "same-task"], "private");
  view.rerender(tree());
  expect(screen.getByText("private")).toBeTruthy();
  user.id = "two";
  view.rerender(tree());
  expect(screen.getByText("empty")).toBeTruthy();
  user.role = "instructor";
  view.rerender(tree());
  expect(clients.size).toBe(3);
});
