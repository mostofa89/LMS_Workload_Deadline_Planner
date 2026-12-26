import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";

import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";

import {
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

import type { CourseRecord } from "@/lib/api";
import { NewSectionDialog } from "./new-section-dialog";

// Mock backend API functions
const { getCohorts, createSection } = vi.hoisted(() => ({
  getCohorts: vi.fn(),
  createSection: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: {
    getCohorts,
    createSection,
  },
  errorMessage: () => "Unable to create section",
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

// Example course for testing
const course: CourseRecord = {
  id: "course-1",
  code: "CSE470",
  title: "Software Engineering",
  credits: 3,
  department_id: "department-1",
  term_id: "term-1",
  status: "active",
  sections: [],
};

beforeEach(() => {
  getCohorts.mockResolvedValue([]);
  createSection.mockResolvedValue({});
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

// Render the section creation dialog
function renderDialog() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <NewSectionDialog
        course={course}
        onOpenChange={vi.fn()}
      />
    </QueryClientProvider>
  );
}

// Helper: enter the section code
function enterSectionCode(code = "02") {
  fireEvent.change(
    screen.getByLabelText("Section code"),
    {
      target: { value: code },
    }
  );
}

// Helper: add a class meeting
function addMeeting() {
  fireEvent.click(
    screen.getByRole("button", {
      name: /add meeting/i,
    })
  );
}

// Helper: submit the form
function submitSection() {
  fireEvent.click(
    screen.getByRole("button", {
      name: "Create section",
    })
  );
}

describe("Feature 4: Section schedule form", () => {

  it("creates a section with multiple meetings", async () => {
    renderDialog();
    enterSectionCode();

    addMeeting();
    addMeeting();

    const first = within(
      screen.getByRole("group", {
        name: "Meeting 1",
      })
    );

    const second = within(
      screen.getByRole("group", {
        name: "Meeting 2",
      })
    );

    // First meeting: Monday
    fireEvent.change(first.getByLabelText("Classroom"), {
      target: { value: "R101" },
    });

    fireEvent.change(first.getByLabelText("Start time"), {
      target: { value: "10:00" },
    });

    fireEvent.change(first.getByLabelText("End time"), {
      target: { value: "11:30" },
    });

    // Second meeting: Thursday
    fireEvent.change(second.getByLabelText("Weekday"), {
      target: { value: "3" },
    });

    fireEvent.change(second.getByLabelText("Classroom"), {
      target: { value: "R202" },
    });

    fireEvent.change(second.getByLabelText("Start time"), {
      target: { value: "13:00" },
    });

    fireEvent.change(second.getByLabelText("End time"), {
      target: { value: "14:30" },
    });

    submitSection();

    await waitFor(() => {
      expect(createSection).toHaveBeenCalledWith(
        "course-1",
        {
          code: "02",
          cohort_id: null,
          schedule: [
            {
              weekday: 0,
              start: "10:00",
              end: "11:30",
              room: "R101",
            },
            {
              weekday: 3,
              start: "13:00",
              end: "14:30",
              room: "R202",
            },
          ],
        }
      );
    });
  });

  it("allows sections without meetings", async () => {
    renderDialog();
    enterSectionCode();

    submitSection();

    await waitFor(() => {
      expect(createSection).toHaveBeenCalledWith(
        "course-1",
        {
          code: "02",
          cohort_id: null,
          schedule: [],
        }
      );
    });
  });

  it("removes a meeting before submission", async () => {
    renderDialog();
    enterSectionCode();

    addMeeting();

    fireEvent.click(
      screen.getByRole("button", {
        name: "Remove meeting 1",
      })
    );

    expect(
      screen.queryByRole("group", {
        name: "Meeting 1",
      })
    ).toBeNull();

    submitSection();

    await waitFor(() => {
      expect(createSection).toHaveBeenCalledWith(
        "course-1",
        {
          code: "02",
          cohort_id: null,
          schedule: [],
        }
      );
    });
  });

  it.each([
    "08:00",
    "09:00",
  ])("rejects invalid end time: %s", (endTime) => {
    renderDialog();
    enterSectionCode();

    addMeeting();

    fireEvent.change(
      screen.getByLabelText("End time"),
      {
        target: { value: endTime },
      }
    );

    submitSection();

    expect(
      screen.getByText(
        "Meeting 1: End time must be after start time."
      )
    ).toBeTruthy();

    expect(createSection).not.toHaveBeenCalled();
  });

  it("rejects a missing start time", () => {
    renderDialog();
    enterSectionCode();

    addMeeting();

    fireEvent.change(
      screen.getByLabelText("Start time"),
      {
        target: { value: "" },
      }
    );

    submitSection();

    expect(
      screen.getByText(
        "Meeting 1: Enter valid times."
      )
    ).toBeTruthy();

    expect(createSection).not.toHaveBeenCalled();
  });

  it("rejects an empty section code", () => {
    renderDialog();

    enterSectionCode("   ");

    submitSection();

    expect(
      screen.getByText(
        "Enter a section code of 1 to 20 characters."
      )
    ).toBeTruthy();

    expect(createSection).not.toHaveBeenCalled();
  });

  it("rejects an excessively long classroom name", () => {
    renderDialog();
    enterSectionCode();

    addMeeting();

    fireEvent.change(
      screen.getByLabelText("Classroom"),
      {
        target: {
          value: "R".repeat(61),
        },
      }
    );

    submitSection();

    expect(
      screen.getByText(
        "Meeting 1: Classroom cannot exceed 60 characters."
      )
    ).toBeTruthy();

    expect(createSection).not.toHaveBeenCalled();
  });
});