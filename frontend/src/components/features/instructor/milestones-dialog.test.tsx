import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import {
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

import { MilestonesDialog } from "./milestones-dialog";
import { api, type MilestoneRow } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    getMilestones: vi.fn(),
    addMilestone: vi.fn(),
    editMilestone: vi.fn(),
  },
  errorMessage: (error: Error) => error.message,
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const milestone: MilestoneRow = {
  id: "milestone-1",
  title: "F06 Test Milestone",
  deliverable: "Calendar integration test",
  due_at: "2027-01-15T10:00:00Z",
  weight: 10,
  progress: 0,
  position: 0,
  depends_on: [],
  warnings: [],
};

let queryClient: QueryClient;

function renderDialog() {
  return render(
    <QueryClientProvider client={queryClient}>
      <MilestonesDialog
        assessmentId="assessment-1"
        title="Software Engineering Project"
        open={true}
        onOpenChange={vi.fn()}
      />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  vi.resetAllMocks();

  queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: Infinity,
      },
      mutations: {
        retry: false,
      },
    },
  });

  queryClient.setQueryData(["calendar-events"], []);

  vi.mocked(api.getMilestones).mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  queryClient.clear();
});

describe("Feature 6 milestone calendar integration", () => {
  it("invalidates calendar events after creating a milestone", async () => {
    vi.mocked(api.addMilestone).mockResolvedValue([
      milestone,
    ]);

    renderDialog();

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Add milestone",
      })
    );

    fireEvent.change(screen.getByLabelText("Title"), {
      target: {
        value: "F06 Test Milestone",
      },
    });

    fireEvent.change(screen.getByLabelText("Due"), {
      target: {
        value: "2027-01-15T10:00",
      },
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Save milestone",
      })
    );

    await waitFor(() => {
      expect(
        queryClient.getQueryState(["calendar-events"])
          ?.isInvalidated
      ).toBe(true);
    });

    expect(api.addMilestone).toHaveBeenCalledTimes(1);

    expect(
      queryClient.getQueryData([
        "milestones",
        "assessment-1",
      ])
    ).toEqual([milestone]);
  });

  it("invalidates calendar events after editing a milestone", async () => {
    const updatedMilestone = {
      ...milestone,
      title: "Updated milestone",
    };

    vi.mocked(api.getMilestones).mockResolvedValue([
      milestone,
    ]);

    vi.mocked(api.editMilestone).mockResolvedValue([
      updatedMilestone,
    ]);

    renderDialog();

    fireEvent.click(
      await screen.findByRole("button", {
        name: "F06 Test Milestone",
      })
    );

    fireEvent.change(screen.getByLabelText("Title"), {
      target: {
        value: "Updated milestone",
      },
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Save milestone",
      })
    );

    await waitFor(() => {
      expect(
        queryClient.getQueryState(["calendar-events"])
          ?.isInvalidated
      ).toBe(true);
    });

    expect(api.editMilestone).toHaveBeenCalledWith(
      "milestone-1",
      expect.objectContaining({
        title: "Updated milestone",
      })
    );
  });

  it("does not invalidate calendar events when saving fails", async () => {
    vi.mocked(api.addMilestone).mockRejectedValue(
      new Error("Milestone could not be saved")
    );

    renderDialog();

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Add milestone",
      })
    );

    fireEvent.change(screen.getByLabelText("Title"), {
      target: {
        value: "Invalid milestone",
      },
    });

    fireEvent.change(screen.getByLabelText("Due"), {
      target: {
        value: "2027-01-15T10:00",
      },
    });

    fireEvent.click(
      screen.getByRole("button", {
        name: "Save milestone",
      })
    );

    await screen.findByText(
      "Milestone could not be saved"
    );

    expect(
      queryClient.getQueryState(["calendar-events"])
        ?.isInvalidated
    ).toBe(false);
  });
});