import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AcademicCourse } from "./academic-course";

const fixtures = vi.hoisted(() => ({
  role: "student",
  getCourseModules: vi.fn(),
  completeLesson: vi.fn(),
}));
vi.mock("@/contexts/auth-context", () => ({
  useAuth: () => ({ user: { id: "u", role: fixtures.role }, permissions: {} }),
}));
vi.mock("@/lib/api", () => ({
  api: {
    getCourse: async () => ({ name: "Testing", progress: 25, color: "#000000", performanceScore: 83, attendance: 82, grade: "A" }),
    getCourseModules: fixtures.getCourseModules,
    completeLesson: fixtures.completeLesson,
  },
  errorMessage: (e: Error) => e.message,
}));

afterEach(() => { cleanup(); vi.resetAllMocks(); });
function show(role = "student") {
  fixtures.role = role;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><AcademicCourse id="section" /></QueryClientProvider>);
}
const modules = (completed: boolean) => [{
  id: "m", title: "First module", lessons: [{ id: "l", title: "First lesson", completed }],
}];

it("reports actual results without manufacturing lessons", async () => {
  fixtures.getCourseModules.mockResolvedValue([]);
  show();
  await screen.findByText("No modules available.");
  expect(screen.getByText("82%")).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
});
it("refreshes completion from the server after saving", async () => {
  fixtures.getCourseModules.mockResolvedValueOnce(modules(false)).mockResolvedValue(modules(true));
  fixtures.completeLesson.mockResolvedValue({ id: "l", completed: true });
  show();
  fireEvent.click(await screen.findByRole("checkbox"));
  await waitFor(() => expect(screen.getByRole("checkbox").getAttribute("aria-checked")).toBe("true"));
  expect(fixtures.completeLesson).toHaveBeenCalledWith("l", true);
});
it("keeps completion unchanged on failure", async () => {
  fixtures.getCourseModules.mockResolvedValue(modules(false));
  fixtures.completeLesson.mockRejectedValue(new Error("Cannot update lesson"));
  show();
  fireEvent.click(await screen.findByRole("checkbox"));
  await screen.findByText("Cannot update lesson");
  expect(screen.getByRole("checkbox").getAttribute("aria-checked")).toBe("false");
});
it("provides read-only lessons to staff", async () => {
  fixtures.getCourseModules.mockResolvedValue(modules(false));
  show("instructor");
  await screen.findByText("First lesson");
  expect(screen.queryByRole("checkbox")).toBeNull();
});
