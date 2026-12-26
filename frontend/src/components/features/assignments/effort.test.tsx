import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { MyEstimateCard } from "./my-estimate-card";
import { EstimateSummaryCard } from "./estimate-summary";

vi.mock("@/lib/api", () => ({
  api: { getMyEstimate: vi.fn(), setMyEstimate: vi.fn(), getEstimateSummary: vi.fn() },
  errorMessage: (e: Error) => e.message,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn() } }));

afterEach(() => { cleanup(); vi.resetAllMocks(); });
const row = { hours: 2, note: "first", at: "2026-01-10T00:00:00Z" };
const mine = {
  assessment_id: "a", current: row, history: [row],
  instructor_hours: 6, timer_hours: 1.25, reported_actual_hours: 4,
};

function show(staff = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}>
    {staff ? <EstimateSummaryCard assessmentId="a" /> : <MyEstimateCard assessmentId="a" />}
  </QueryClientProvider>);
}

it("keeps reported, timer and instructor hours separate and allows note-only revisions", async () => {
  vi.mocked(api.getMyEstimate).mockResolvedValue(mine);
  const current = { ...row, note: "revised" };
  vi.mocked(api.setMyEstimate).mockResolvedValue({ ...mine, current, history: [current, row] });
  show();
  await screen.findByText("1.25 h");
  expect(screen.getByText("4 h")).toBeTruthy();
  expect(screen.getByText("6 h")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Note (optional)"), { target: { value: " revised " } });
  fireEvent.click(screen.getByText("Save"));
  await screen.findByText("History (2)");
  expect(api.setMyEstimate).toHaveBeenCalledWith("a", 2, "revised");
});

it.each(["0", "-1", "501"])("rejects %s hours before saving", async value => {
  vi.mocked(api.getMyEstimate).mockResolvedValue(mine);
  show();
  fireEvent.change(await screen.findByRole("spinbutton"), { target: { value } });
  fireEvent.click(screen.getByText("Save"));
  expect(screen.getByRole("alert").textContent).toContain("500");
  expect(api.setMyEstimate).not.toHaveBeenCalled();
});

it("preserves the last revision when an archived term blocks a save", async () => {
  vi.mocked(api.getMyEstimate).mockResolvedValue(mine);
  vi.mocked(api.setMyEstimate).mockRejectedValue(new Error("Archived term"));
  show();
  fireEvent.change(await screen.findByRole("spinbutton"), { target: { value: "0.25" } });
  fireEvent.click(screen.getByText("Save"));
  await screen.findByText("Archived term");
  expect(screen.getByText("History (1)")).toBeTruthy();
  await waitFor(() => expect(api.setMyEstimate).toHaveBeenCalledWith("a", 0.25, "first"));
});

it.each([true, false])("renders only permitted class statistics (suppressed %s)", async suppressed => {
  vi.mocked(api.getEstimateSummary).mockResolvedValue({
    assessment_id: "a", instructor_hours: 4, students: 10, min_cohort: 10,
    suppressed, mean_hours: 7.4, median_hours: 6.5,
  });
  show(true);
  await screen.findByText(/10 students reporting/);
  expect(!!screen.queryByText(/Mean 7.4 h.*Median 6.5 h/)).toBe(!suppressed);
  expect(api.getMyEstimate).not.toHaveBeenCalled();
});
