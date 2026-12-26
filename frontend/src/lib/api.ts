// Shared — used by several features (not tied to one of F1–F25)

// ============================================================
// WorkloadHub — public API surface. The frontend holds no data of its own: `api` is the FastAPI
// client in ./api-remote. The server enforces every permission.
// ============================================================

import { remoteApi, extendedApi } from "./api-remote";

export type {
  RegistrationKey, RolePrediction, MlModelInfo, ModelChatTurn, ModelChatInfo, ModelChatAnswer, TermInfo, FamilyInvite, UserRow, Role, AuthMeResult, LoginResult,
  Conversation, ChatMessage, DirectoryUser, KanbanProject, AdminOverview, RolePermissionsResult, NavGroup, SessionRow,
  ParentSummary, ModelProvenance, Preferences, ReportExportRow, CalendarConnection, CalendarProviderInfo, CalendarSyncResult, SsoSignupBody, WorkloadCalendar, DeadlineCalendar, ProjectGroups, GroupMember, WorkloadMonthly, WorkloadWeek, HeatmapRow,
  TermInput, TermRecord, HolidayRecord, NotificationTemplateRow, SettingRow,
  CourseRecord, CourseSection, RosterRow, StaffRow, ImportReport, LatePolicyBody, AssessmentDetail, AssessmentWarning,
  SuperOverview, SuperAdminRow, MilestoneRow, MilestoneBody, MyEstimate, EstimateRow, EstimateSummary, PlanRegenerateResult, EscalationAlertRow,
  LateSubmissionRow, AdviseeTimeRow, AdviseeTimeTracking, ReportStudent,
} from "./api-remote";
export { authApi, ApiError, AuthError, uploadFile, API_BASE } from "./api-remote";

export const api = { ...remoteApi, ...extendedApi };

/** A readable message for any thrown error (server message first). */
export function errorMessage(err: unknown, fallback = "Something went wrong. Try again."): string {
  if (err && typeof err === "object" && "message" in err && typeof (err as Error).message === "string") {
    return (err as Error).message || fallback;
  }
  return fallback;
}
