import { afterEach, describe, expect, it, vi } from "vitest";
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
import { ProfileTab } from "./profile-tab";

const { updateProfile, refreshProfile } = vi.hoisted(() => ({
  updateProfile: vi.fn().mockResolvedValue({}),
  refreshProfile: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/contexts/auth-context", () => ({
  useAuth: () => ({
    user: {
      id: "student-1",
      name: "Amara Chen",
      email: "student@example.edu",
      role: "student",
      roleName: "Student",
      phone: "01712345678",
      timezone: "Asia/Dhaka",
    },
    refreshProfile,
  }),
}));

vi.mock("@/hooks/use-semester", () => ({
  useSemester: () => ({
    semester: null,
  }),
}));

vi.mock("@/lib/api", () => ({
  api: { updateProfile },
  errorMessage: () => "Unable to save profile",
}));

vi.mock("sonner", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

function renderProfile() {
  const queryClient = new QueryClient({
    defaultOptions: {
      mutations: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <ProfileTab />
    </QueryClientProvider>
  );
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Feature 3: Profile phone number", () => {
  it("displays the saved phone number", () => {
    renderProfile();

    const phone = screen.getByLabelText(/phone/i);

    expect(phone).toHaveProperty("value", "01712345678");
  });

  it("saves an updated phone number", async () => {
    renderProfile();

    fireEvent.change(screen.getByLabelText(/phone/i), {
      target: { value: "01812345678" },
    });

    fireEvent.click(
      screen.getByRole("button", { name: /save profile/i })
    );

    await waitFor(() => {
      expect(updateProfile).toHaveBeenCalledWith({
        full_name: "Amara Chen",
        timezone: "Asia/Dhaka",
        phone: "01812345678",
      });

      expect(refreshProfile).toHaveBeenCalled();
    });
  });

  it("sends null when the phone number is cleared", async () => {
    renderProfile();

    fireEvent.change(screen.getByLabelText(/phone/i), {
      target: { value: "" },
    });

    fireEvent.click(
      screen.getByRole("button", { name: /save profile/i })
    );

    await waitFor(() => {
      expect(updateProfile).toHaveBeenCalledWith({
        full_name: "Amara Chen",
        timezone: "Asia/Dhaka",
        phone: null,
      });

      expect(refreshProfile).toHaveBeenCalled();
    });
  });
});








describe("Feature 3: Profile input validation", () => {
  it.each([
    {
      value: "   ",
      message: "Full name is required.",
    },
    {
      value: "A".repeat(201),
      message: "Full name cannot exceed 200 characters.",
    },
  ])("rejects invalid name: $message", ({ value, message }) => {
    renderProfile();

    fireEvent.change(screen.getByLabelText(/full name/i), {
      target: { value },
    });

    expect(screen.getByText(message)).toBeTruthy();

    const button = screen.getByRole("button", {
      name: /save profile/i,
    });

    expect(button).toHaveProperty("disabled", true);

    fireEvent.click(button);

    expect(updateProfile).not.toHaveBeenCalled();
  });

  it.each([
    "abc123",
    "12345",
    "+" + "1".repeat(32),
  ])("rejects invalid phone number: %s", (value) => {
    renderProfile();

    fireEvent.change(screen.getByLabelText(/phone/i), {
      target: { value },
    });

    expect(
      screen.getByText("Enter a valid phone number.")
    ).toBeTruthy();

    const button = screen.getByRole("button", {
      name: /save profile/i,
    });

    expect(button).toHaveProperty("disabled", true);

    fireEvent.click(button);

    expect(updateProfile).not.toHaveBeenCalled();
  });
});