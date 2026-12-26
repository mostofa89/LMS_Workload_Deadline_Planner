import { describe, expect, it } from "vitest";
import {filterCalendarEvents, eventLink, eventHint, canEditPersonalCalendar, calendarQueryKey } from "./calendar-utils";
import type { CalendarEvent } from "@/types";

const events: CalendarEvent[] = [
  {
    id: "1",
    title: "Software Engineering Assignment",
    type: "assignment",
    courseId: "cse470",
    courseCode: "CSE470",
    courseColor: "#2563EB",
    start: "2027-01-10T10:00:00Z",
    status: "upcoming",
  },
  {
    id: "2",
    title: "Project Proposal",
    type: "project_milestone",
    courseId: "cse470",
    courseCode: "CSE470",
    courseColor: "#2563EB",
    start: "2027-01-11T10:00:00Z",
    status: "overdue",
  },
  {
    id: "3",
    title: "Artificial Intelligence Quiz",
    type: "quiz",
    courseId: "cse422",
    courseCode: "CSE422",
    courseColor: "#8B5CF6",
    start: "2027-01-12T10:00:00Z",
    status: "submitted",
  },
  {
    id: "4",
    title: "System Design Milestone",
    type: "project_milestone",
    courseId: "cse422",
    courseCode: "CSE422",
    courseColor: "#2563EB",
    start: "2027-01-13T10:00:00Z",
    status: "upcoming",
  },
];

describe("Feature 6 calendar filtering", () => {
  it("returns all events when no filters are selected", () => {
    const result = filterCalendarEvents(events, {
      courseId: "all",
      type: "all",
      status: "all",
    });

    expect(result).toHaveLength(4);
  });

  it("filters events by course", () => {
    const result = filterCalendarEvents(events, {
      courseId: "cse470",
      type: "all",
      status: "all",
    });

    expect(result.map((event) => event.id)).toEqual([
      "1",
      "2",
    ]);
  });

  it("filters project milestones", () => {
    const result = filterCalendarEvents(events, {
      courseId: "all",
      type: "project_milestone",
      status: "all",
    });

    expect(result.map((event) => event.id)).toEqual([
      "2",
      "4",
    ]);
  });

  it("filters overdue events", () => {
    const result = filterCalendarEvents(events, {
      courseId: "all",
      type: "all",
      status: "overdue",
    });

    expect(result.map((event) => event.id)).toEqual([
      "2",
    ]);
  });

  it("supports combined course, type and status filters", () => {
    const result = filterCalendarEvents(events, {
      courseId: "cse470",
      type: "project_milestone",
      status: "overdue",
    });

    expect(result.map((event) => event.id)).toEqual([
      "2",
    ]);
  });

  it("returns an empty list when no events match", () => {
    const result = filterCalendarEvents(events, {
      courseId: "cse470",
      type: "exam",
      status: "all",
    });

    expect(result).toEqual([]);
  });

  it("treats events without a status as upcoming", () => {
    const eventWithoutStatus: CalendarEvent = {
      ...events[0],
      status: undefined,
    };

    const result = filterCalendarEvents(
      [eventWithoutStatus],
      {
        courseId: "all",
        type: "all",
        status: "upcoming",
      }
    );

    expect(result).toHaveLength(1);
  });
});








describe("Feature 6 calendar event details", () => {
  it("creates assignment links for backend event IDs", () => {
    expect(
      eventLink({ id: "a-assignment-123" }, "student")
    ).toBe("/calendar/assessment/assignment-123");
  });

  it("supports older assignment event IDs", () => {
    expect(
      eventLink({ id: "ev-a-assignment-123" }, "student")
    ).toBe("/calendar/assessment/assignment-123");
  });

  it("does not create assignment links for milestone events", () => {
    expect(
      eventLink({ id: "m-milestone-123" }, "student")
    ).toBeNull();
  });

  it("does not create assignment links for exam sessions", () => {
    expect(
      eventLink({ id: "x-exam-123" }, "student")
    ).toBeNull();
  });

  it("does not create assignment links for guardian events", () => {
    expect(
      eventLink({ id: "g-student-123" }, "parent")
    ).toBeNull();
  });

  it("does not expose student assignment links to guardians", () => {
    expect(
      eventLink({ id: "a-assignment-123" }, "parent")
    ).toBeNull();
  });

  it("rejects an empty assignment ID", () => {
    expect(
      eventLink({ id: "a-" }, "student")
    ).toBeNull();
  });

  it("provides the correct description for milestones", () => {
    expect(
      eventHint({ type: "project_milestone" })
    ).toContain("project deadline");
  });

  it("provides the correct description for examinations", () => {
    expect(
      eventHint({ type: "exam" })
    ).toContain("examination");
  });

  it("provides the correct description for study sessions", () => {
    expect(
      eventHint({ type: "study_session" })
    ).toContain("personal study time");
  });
});



describe("Feature 6 guardian calendar protection", () => {
  it("allows students with planner access to edit personal calendars", () => {
    expect(
      canEditPersonalCalendar("student", true)
    ).toBe(true);
  });

  it("prevents students without planner access from editing", () => {
    expect(
      canEditPersonalCalendar("student", false)
    ).toBe(false);
  });

  it("prevents guardians from editing calendar events", () => {
    expect(
      canEditPersonalCalendar("parent", false)
    ).toBe(false);

    expect(
      canEditPersonalCalendar("parent", true)
    ).toBe(false);
  });

  it("prevents instructors and administrators from editing personal calendar events", () => {
    expect(
      canEditPersonalCalendar("instructor", true)
    ).toBe(false);

    expect(
      canEditPersonalCalendar("admin", true)
    ).toBe(false);
  });

  it("isolates student and guardian calendar cache keys", () => {
    const studentKey = calendarQueryKey(
      "calendar-events",
      "student-1",
      "student"
    );

    const guardianKey = calendarQueryKey(
      "calendar-events",
      "guardian-1",
      "parent"
    );

    expect(studentKey).not.toEqual(guardianKey);
  });

  it("isolates calendars belonging to different students", () => {
    expect(
      calendarQueryKey(
        "calendar-events",
        "student-1",
        "student"
      )
    ).not.toEqual(
      calendarQueryKey(
        "calendar-events",
        "student-2",
        "student"
      )
    );
  });

  it("preserves the query prefix for milestone cache invalidation", () => {
    const key = calendarQueryKey(
      "calendar-events",
      "student-1",
      "student"
    );

    expect(key[0]).toBe("calendar-events");
  });
});
it("links staff to an authorized assessment deadline", () => {
  expect(eventLink({ id: "a-project-1" }, "instructor")).toBe("/calendar/assessment/project-1");
  expect(eventLink({ id: "g-student-task" }, "instructor")).toBeNull();
  expect(eventLink({ id: "a-.." }, "student")).toBeNull();
});
