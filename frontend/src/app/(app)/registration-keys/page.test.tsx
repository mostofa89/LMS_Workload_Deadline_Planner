import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import RegistrationKeysPage from "./page";

const { getRegistrationKeys, createRegistrationKey } = vi.hoisted(() => ({
  getRegistrationKeys: vi.fn(),
  createRegistrationKey: vi.fn(),
}));
vi.mock("@/lib/api", () => ({
  api: { getRegistrationKeys, createRegistrationKey },
  errorMessage: () => "error",
}));

const key = {
  id: "k1", key: "••••ABCD", role: "student", note: "", createdAt: "2026-12-27T00:00:00Z", expiresAt: "2027-01-10T00:00:00Z",
  status: "unused", uses: 3, maxUses: 100, shownOnce: false,
};

function show() {
  getRegistrationKeys.mockResolvedValue([key]);
  createRegistrationKey.mockResolvedValue({ ...key, key: "INST-NEW" });
  render(<QueryClientProvider client={new QueryClient()}><RegistrationKeysPage /></QueryClientProvider>);
}
const limit = () => screen.getByLabelText(/How many people can use the key/);
const generate = () => screen.getByRole("button", { name: "Generate key" }) as HTMLButtonElement;

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("makes a key for 100 people and shows how often a key was used", async () => {
  show();
  expect(await screen.findByText("3 of 100")).toBeTruthy();
  fireEvent.click(generate());
  await waitFor(() => expect(createRegistrationKey).toHaveBeenCalledWith("instructor", expect.any(String), 100));
  expect(await screen.findByText("INST-NEW")).toBeTruthy();
});

it("uses the limit that was typed and refuses one outside 1 to 500", async () => {
  show();
  for (const bad of ["0", "501", "", "1.5"]) {
    fireEvent.change(limit(), { target: { value: bad } });
    expect(generate().disabled).toBe(true);
  }
  fireEvent.change(limit(), { target: { value: "1" } });
  fireEvent.click(generate());
  await waitFor(() => expect(createRegistrationKey).toHaveBeenCalledWith("instructor", expect.any(String), 1));
});
