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
} from "@testing-library/react";

import {
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";

import type { Preferences } from "@/lib/api";
import { NotificationsTab } from "./notifications-tab";

const { getPreferences, savePreferences } = vi.hoisted(() => ({
  getPreferences: vi.fn(),
  savePreferences: vi.fn(),
}));

vi.mock("@/lib/api", () => ({
  api: {
    getPreferences,
    savePreferences,
  },
  errorMessage: () => "Unable to save preferences",
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const initialPreferences: Preferences = {
  channels: {
    in_app: true,
    email: true,
    sms: false,
    push: false,
  },
  events: {},
  quiet_hours_start: "22:00",
  quiet_hours_end: "07:00",
  digest: "none",
  available_hours_per_week: 20,
  daily_available_hours: 4,
  study_block_minutes: 60,
  study_days: [0, 1, 2, 3, 4, 5, 6],
  study_window_start: "08:00",
  study_window_end: "22:00",
  advisor_visibility: "aggregate",
  leaderboard_opt_in: false,
  ai_opt_in: false,
};

beforeEach(() => {
  getPreferences.mockResolvedValue(initialPreferences);

  savePreferences.mockImplementation(
    async (preferences: Preferences) => preferences
  );
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function renderNotifications() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });

  render(
    <QueryClientProvider client={queryClient}>
      <NotificationsTab />
    </QueryClientProvider>
  );

  await screen.findByRole("switch", {
    name: "Email",
  });
}

function saveButton() {
  return screen.getByRole("button", {
    name: /save notification settings/i,
  });
}

describe("Feature 3: Notification preferences", () => {

  it("saves notification events, email and digest", async () => {
    await renderNotifications();

    fireEvent.click(
      screen.getByRole("switch", {
        name: "Email",
      })
    );

    fireEvent.click(
      screen.getByRole("switch", {
        name: "Deadline reminders",
      })
    );

    fireEvent.change(screen.getByLabelText("Digest"), {
      target: { value: "weekly" },
    });

    fireEvent.click(saveButton());

    await waitFor(() => {
      expect(savePreferences).toHaveBeenCalledWith({
        ...initialPreferences,
        channels: {
          ...initialPreferences.channels,
          email: false,
        },
        events: {
          reminder: false,
        },
        digest: "weekly",
      });
    });
  });

  it("allows quiet hours that cross midnight", async () => {
    await renderNotifications();

    fireEvent.change(
      screen.getByLabelText("Quiet hours start"),
      {
        target: { value: "23:00" },
      }
    );

    fireEvent.change(
      screen.getByLabelText("Quiet hours end"),
      {
        target: { value: "06:00" },
      }
    );

    fireEvent.click(saveButton());

    await waitFor(() => {
      expect(savePreferences).toHaveBeenCalledWith({
        ...initialPreferences,
        quiet_hours_start: "23:00",
        quiet_hours_end: "06:00",
      });
    });
  });

  it.each([
    "Quiet hours start",
    "Quiet hours end",
  ])("rejects an empty %s", async (field) => {
    await renderNotifications();

    fireEvent.change(screen.getByLabelText(field), {
      target: { value: "" },
    });

    expect(
      screen.getByText("Enter both quiet hours times.")
    ).toBeTruthy();

    expect(saveButton()).toHaveProperty("disabled", true);

    fireEvent.click(saveButton());

    expect(savePreferences).not.toHaveBeenCalled();
  });

  it("rejects identical quiet hours times", async () => {
    await renderNotifications();

    fireEvent.change(
      screen.getByLabelText("Quiet hours end"),
      {
        target: { value: "22:00" },
      }
    );

    expect(
      screen.getByText(
        "Start and end times must be different."
      )
    ).toBeTruthy();

    expect(saveButton()).toHaveProperty("disabled", true);

    fireEvent.click(saveButton());

    expect(savePreferences).not.toHaveBeenCalled();
  });

  it("clears both times when quiet hours are disabled", async () => {
    await renderNotifications();

    fireEvent.click(
      screen.getByRole("switch", {
        name: "Hold emails overnight",
      })
    );

    fireEvent.click(saveButton());

    await waitFor(() => {
      expect(savePreferences).toHaveBeenCalledWith({
        ...initialPreferences,
        quiet_hours_start: null,
        quiet_hours_end: null,
      });
    });
  });
});