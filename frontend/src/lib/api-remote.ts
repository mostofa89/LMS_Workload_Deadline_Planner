"use client";

// Shared — used by several features (not tied to one of F1–F25)

// ============================================================
// DeadlineX — FastAPI client (the only data layer)
// ------------------------------------------------------------
// One base URL: NEXT_PUBLIC_API_BASE_URL, default "/api/v1" (same origin; the
// Next server proxies /api/* to FastAPI, see next.config.ts).
//
// Sessions:
//   • the short-lived ACCESS token lives in memory only (never localStorage);
//   • the REFRESH token is an HttpOnly cookie set by FastAPI, rotated on every
//     refresh (reuse is detected server-side); refresh calls carry the CSRF
//     double-submit header read from the non-HttpOnly `lms_csrf` cookie;
//   • a 401 triggers one silent refresh and a retry; a 403 is a real "not allowed".
// The server decides every permission. Nothing here (no role header, no cached
// role) is trusted by the backend.
// ============================================================

import type {
  Announcement, AppNotification, Assessment, Assignment, AuditLog, CalendarEvent, ClashAlert, EarlyWarning, TermAlert,
  Course, DeadlineSwapRequest, Discussion, Exam, ExtensionRequest, GradingQueueItem,
  InstructorWorkload, KanbanTask, KanbanActivity, Module, Role, SemesterInfo, StudentRisk, StudyBlock,
  Submission, SubmissionAnalytics, SupportTicket, SystemThreshold, TimerSession,
  WorkloadByCourse, WorkloadCell, RolePermission, PermissionKey,
} from "@/types";
import { saveBlob } from "@/lib/download";

export type { Role };

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api/v1").replace(/\/$/, "");
const TIMEOUT_MS = 15_000;

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

export function setAccessToken(token: string | null) {
  accessToken = token;
}
export function hasAccessToken() {
  return accessToken !== null;
}
/** Called when the session can no longer be refreshed (the auth context signs out). */
export function onSessionExpired(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

function csrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|;\s*)lms_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

/** Any failed API exchange. `status` 0 = network; `code` is the server's error code. */
export class ApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;
  constructor(status: number, message: string, code?: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}
/** 401 (not signed in / session over) or 403 (signed in, not allowed). */
export class AuthError extends ApiError {}

async function parseError(res: Response, path: string): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  let code: string | undefined;
  let details: unknown;
  try {
    const body = await res.json();
    if (typeof body?.error === "string") {
      message = body.error;
      code = body.code;
      details = body.details;
    } else if (body?.error) {
      message = body.error.message ?? message;
      code = body.error.code;
      details = body.error.details;
    } else if (typeof body?.detail === "string") {
      message = body.detail;
    } else if (Array.isArray(body?.detail)) {
      message = body.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ") || message;
      code = "VALIDATION_ERROR";
    }
  } catch { /* not JSON */ }
  if (res.status === 401 || res.status === 403) return new AuthError(res.status, message, code, details);
  void path;
  return new ApiError(res.status, message, code, details);
}

async function rawFetch(path: string, init: RequestInit = {}, auth = true): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (auth && accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  try {
    return await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: "same-origin",
      signal: init.signal ?? AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
}

/** Exchanges the refresh cookie for a new access token. Single-flight. */
/** Fetch a file (refreshing the session once on 401) and save it. */
async function downloadFrom(path: string, filename: string, errorKind: string): Promise<void> {
  let res = await rawFetch(path);
  if (res.status === 401 && (await refreshSession())) res = await rawFetch(path);
  if (!res.ok) throw await parseError(res, errorKind);
  saveBlob(await res.blob(), filename);
}

export function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const res = await rawFetch("/auth/refresh", { method: "POST", headers: { "X-CSRF-Token": csrfToken() } }, false);
        if (!res.ok) {
          accessToken = null;
          return false;
        }
        accessToken = (await res.json()).access_token;
        return true;
      } catch {
        return false;
      } finally {
        setTimeout(() => { refreshing = null; }, 0);
      }
    })();
  }
  return refreshing;
}

export async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res = await rawFetch(path, init);
  if (res.status === 401 && (await refreshSession())) res = await rawFetch(path, init);
  if (res.status === 401) listeners.forEach((fn) => fn());
  if (!res.ok) throw await parseError(res, path);
  const text = await res.text();
  return (text ? JSON.parse(text) : null) as T;
}

const get = <T,>(path: string) => req<T>(path);
const post = <T,>(path: string, body?: unknown) => req<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) });
const patch = <T,>(path: string, body: unknown) => req<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) });
const put = <T,>(path: string, body: unknown) => req<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) });
const del = <T,>(path: string) => req<T>(path, { method: "DELETE" });

/** Screen routes: /api/v1/app/* (one per method below). */
const A = "/app";

// ============================================================
// Wire-only types
// ============================================================

export interface ModelProvenance {
  name: string; task: string; algorithm: string; features: string[]; metrics: Record<string, number>;
  trainedAt: string | null; version: number | null; dataLabel: string | null; method: "ml" | "rule_fallback";
}
export interface RolePrediction {
  role: Role;
  generatedAt: string;
  model: ModelProvenance;
  predictions: Record<string, unknown> & { summary?: string; disclaimer?: string };
}
/** One turn of a conversation with a role's prediction model. */
export interface ModelChatTurn {
  role: "user" | "assistant";
  content: string;
}
export interface ModelChatInfo {
  role: Role;
  model: string;
  suggestions: string[];
  engine: { engine: string; model: string | null; available: boolean; reason?: string | null };
  disclaimer?: string;
}
export interface ModelChatAnswer {
  answer: string;
  /** "open_source_model" when the local model answered, "rules" for the built-in fallback. */
  source: "open_source_model" | "rules";
  engineModel: string | null;
  fallbackReason: string | null;
  model: string;
  disclaimer?: string;
}
export interface MlModelInfo {
  role: Role; model: string; task: string; algorithm: string; features: string[];
  metrics: Record<string, number>; trainedAt: string | null; endpoint: string; status: string;
  activeVersion: number | null; latestVersion: number | null; latestStatus: string | null;
  gateFailures: string[]; dataLabel: string | null;
}
export interface RegistrationKey {
  id: string; key: string; role: Role; note?: string; createdAt: string; expiresAt: string;
  status: "unused" | "revoked" | "used"; uses: number; maxUses: number; createdBy?: string | null; shownOnce: boolean;
}
export interface FamilyInvite {
  id: string; guardianEmail: string; studentName: string; relation: string; code: string;
  status: "sent" | "revoked" | "accepted" | "expired"; invitedAt: string; expiresAt: string;
  permittedFields: string[]; shownOnce: boolean;
}
export interface TermInfo {
  currentTerm: string;
  terms: { id: string; code: string; name: string; start: string; end: string; weeks: number; status: string }[];
  holidays: { id: string; name: string; start: string; end: string; days: number }[];
}
export interface TermInput { code: string; name: string; start_date: string; end_date: string }
export interface TermRecord extends TermInput { id: string; status: string; timetable_published_at?: string | null }
export interface HolidayRecord { id: string; day: string; name: string }
export interface NotificationTemplateRow {
  kind: string; title: string; body: string; why: string;
  default: { title: string; body: string; why: string };
  placeholders: string[]; customized: boolean; locked: boolean;
  maxLength: { title: number; body: number; why: number };
}
export interface SettingRow { key: string; value: unknown; default: unknown; description: string; overridden: boolean }
export interface CourseSection {
  id: string; course_id: string; course_code: string; course_title: string; code: string;
  cohort_id: string | null; schedule: { weekday: number; start: string; end: string; room: string }[];
  term_status: string; my_role?: string | null;
}
export interface CourseRecord {
  id: string; code: string; title: string; credits: number; department_id: string; term_id: string; status: string;
  sections: CourseSection[];
}
export interface RosterRow { student_id: string; full_name: string; email: string; status: string }
export interface StaffRow { user_id: string; full_name: string; role_key: "instructor" | "teaching_assistant"; granted_capabilities: string[] | null }
export interface ImportReport { applied: boolean; total_rows: number; enrolled: number; already_enrolled: number; errors: { row: number; value: string; error: string }[] }
export interface LatePolicyBody {
  mode: "no_late" | "grace_only" | "per_day"; grace_minutes: number; percent_per_day: number;
  max_deduction_percent: number; hard_cutoff_hours: number | null;
}
// F8: a late submission a coordinator / instructor may waive.
export interface LateSubmissionRow {
  submissionId: string; studentName: string; submittedAt: string; penaltyPercent: number; waived: boolean; waiverReason: string;
}
// F16: an advisee's logged time vs estimates.
export interface AdviseeTimeRow {
  assessmentId: string; title: string; courseCode: string; dueAt: string; estimatedHours: number;
  estimateSource: "student" | "instructor"; loggedHours: number; varianceHours: number; submitted: boolean;
}
export interface AdviseeTimeTracking {
  studentId: string; studentName: string; periodDays: number; rows: AdviseeTimeRow[];
  totalEstimatedHours: number; totalLoggedHours: number; otherLoggedHours: number;
}
// F23: a student the caller may export a progress report for.
export interface ReportStudent { id: string; name: string; studentId: string }

export interface AssessmentDetail {
  id: string; section_id: string; course_code: string; course_title: string; kind: string; title: string;
  description: string; release_at: string | null; due_at: string; weight: number; max_marks: number;
  estimated_effort_hours: number; difficulty: number | null; state: string; publish_at: string | null;
  version: number; late_policy: LatePolicyBody | null;
}
export interface AssessmentWarning { code?: string; message?: string; [k: string]: unknown }
export interface MilestoneRow {
  id: string; title: string; deliverable: string; due_at: string; weight: number; progress: number;
  position: number; depends_on: string[]; warnings: string[];
}
export interface MilestoneBody { title: string; deliverable: string; due_at: string; weight: number; progress: number; depends_on: string[] }
export interface EstimateRow { hours: number; note: string; at: string }
export interface MyEstimate {
  assessment_id: string; current: EstimateRow | null; history: EstimateRow[]; instructor_hours: number;
  reported_actual_hours: number | null; timer_hours: number;
}
export interface EstimateSummary {
  assessment_id: string; instructor_hours: number; students: number; suppressed: boolean; min_cohort: number;
  median_hours?: number | null; mean_hours?: number | null;
}
export interface PlanRegenerateResult {
  plan_id: string | null; created: number; kept: number;
  unscheduled: { assessment_id: string; title: string; hours: number }[]; notes: string[];
}
export interface EscalationAlertRow {
  id: string; student_id: string; student_name: string; rule_key: string; level: string;
  reasons: { code?: string; text?: string; [k: string]: unknown }[]; status: "open" | "acknowledged"; created_at: string; why: string;
}
export interface SuperAdminRow {
  userId: string; name: string; email: string; role: "admin" | "superadmin"; status: string; mfa: boolean;
  lastLoginAt: string | null; grantedAt: string | null; isYou: boolean;
}
export interface SuperOverview {
  kpis: { superadmins: number; admins: number; withoutMfa: number; privilegedChanges7d: number };
  administrators: SuperAdminRow[];
  recentChanges: { id: string; at: string; action: string; category: string; summary: string; actor: string }[];
}
export interface StudyHourRow { day: string; hours: number; prev: number }
export interface MonthlyActivityRow { month: string; hours: number; tasks: number }
export interface RecentActivityItem { id: string; type: string; title: string; course: string; at: string }
export interface RiskDistributionRow { level: string; count: number; color: string }
export interface DepartmentPerformanceRow { code: string; name: string; avgScore: number; completion: number; atRisk: number; color: string }
/** `days`: this week's deadlines Mon..Sun. `months`: deadlines per month of `year`, Jan..Dec. */
export interface HeatmapRow { course: string; color: string; days: number[]; months: number[]; year: number; weekStart: string }
/** Course x month for the calendar year: estimated study hours and deadline counts, Jan..Dec. */
/** Course x weekday for one week (Mon..Sun from `weekStart`): study hours and the deadline titles each day. */
export interface WorkloadWeek { weekStart: string; days: string[]; students: number; rows: { course: string; hours: number[]; deadlines: string[][] }[] }
export interface WorkloadMonthly { year: number; students: number; rows: { course: string; hours: number[]; deadlines: number[] }[] }
export interface WeeklyDeadlineRow { week: string; weekStart: string; assignments: number; quizzes: number; exams: number; projects: number }
export interface ParentCourseProgress { code: string; name: string; color: string; grade: string; progress: number }
export interface ParentDeadline { title: string; course: string; dueAt: string; submitted: boolean }
export interface ParentSummary {
  student: { name: string; studentId: string; program: string; semester: string; year: string; avatarInitials: string };
  permittedFields: string[];
  privacyNote: string;
  gpa: number | null; gpaTrend: number[]; attendance: number | null;
  assignmentsCompleted: number | null; assignmentsTotal: number | null;
  courseProgress: ParentCourseProgress[];
  upcomingDeadlines: ParentDeadline[];
  announcements: Announcement[];
  weeklyActivity: { day: string; hours: number }[];
  workloadLevel: string | null;
}
export interface Conversation {
  id: string; withName: string; subject: string; role: string; initials: string; color: string;
  lastMessage: string; lastAt: string; unread: number; online: boolean;
}
export interface ChatMessage { id: string; senderId: string | null; sender: string; mine: boolean; body: string; at: string }
export interface DirectoryUser { id: string; name: string; email: string; role: string; initials: string }
/** One day of a month-calendar heatmap for workload (hours) … */
export interface WorkloadCalendar { month: string; students: number; days: WorkloadCell[] }
/** … and for coordinated deadlines (count, with the items due that day). */
export interface DeadlineCalendar { month: string; days: { date: string; count: number; items: { course: string; title: string; kind: string }[] }[] }
export interface GroupMember { id: string; name: string; initials: string }
/** A group project with its groups (each is a task board) and the students not placed yet. */
export interface ProjectGroups {
  assessmentId: string; title: string; kind: string; courseCode: string; dueAt: string; students: number;
  groups: { id: string; name: string; members: GroupMember[] }[];
  unassigned: GroupMember[];
  placed?: number;
}
export interface KanbanProject {
  id: string; name: string; courseCode: string; canManage: boolean;
  roleRequirements: string[];
  members: { id: string; name: string; initials: string; role: string }[];
}
export interface UserGrant {
  id: string;
  role_key: string;
  role_name: string;
  scope_type: string;
  scope_id: string | null;
}

export interface UserRow {
  id: string; name: string; email: string; role: Role; roleName: string; roles: string[];
  department?: string | null; avatarInitials: string; status: string; lastActive?: string | null; created_at?: string;
}
export interface AdminOverview {
  userGrowth: { month: string; users: number }[];
  roleDistribution: { name: string; value: number; color: string }[];
  activeNow: number; totalUsers: number; openTickets: number;
  jobs: { job: string; lastFinishedAt: string | null }[];
  notificationTemplates: { kind: string; title: string; body: string }[];
}
export interface RolePermissionsResult {
  role: string; roleName: string; permissions: Record<PermissionKey, boolean>; keys: PermissionKey[];
  capabilities: string[]; overrides: Record<string, boolean>;
}
export interface NavGroup { title: string; items: { label: string; href: string; icon: string; badge?: string; permission: PermissionKey }[] }
export interface AuthMeResult { user: Record<string, unknown>; permissions: Record<PermissionKey, boolean>; nav: NavGroup[] }
export interface LoginResult {
  /** "signup_required": Google/Apple verified the person but there's no account yet. */
  status: "authenticated" | "mfa_required" | "mfa_enrollment_required" | "signup_required";
  mfaToken?: string;
  methods?: string[];
  signupToken?: string;
  email?: string;
  fullName?: string;
}
type LoginWire = { status: LoginResult["status"]; access_token?: string; mfa_token?: string; methods?: string[]; signup_token?: string; email?: string; full_name?: string };
export interface CalendarConnection { id: string; provider: string; status: string; simulated: boolean; last_sync_at: string | null; last_error: string | null }
export interface CalendarProviderInfo { id: "google" | "microsoft"; name: string; mode: "live" | "simulated" }
export interface CalendarSyncResult { simulated: boolean; created: number; updated: number; canceled: number; error?: string }
export interface SsoSignupBody {
  signup_token: string; account_type: "student" | "parent" | "staff"; full_name: string; timezone?: string;
  institution_id?: string; registration_key?: string; role_key?: string; guardian_code?: string;
}
export interface ReportExportRow {
  id: string; kind: string; file_format: "pdf" | "xlsx"; status: string; row_count: number | null;
  error: string | null; created_at: string; finished_at: string | null;
}
export interface Preferences {
  channels: Record<"in_app" | "email" | "sms" | "push", boolean>;
  events: Record<string, boolean>;
  quiet_hours_start: string | null; quiet_hours_end: string | null;
  digest: "none" | "daily" | "weekly";
  available_hours_per_week: number; daily_available_hours: number; study_block_minutes: number;
  study_days: number[]; study_window_start: string; study_window_end: string;
  advisor_visibility: "aggregate" | "detail"; leaderboard_opt_in: boolean; ai_opt_in: boolean;
}
export interface PasskeyOptions { challenge_id: string; options: Record<string, unknown> }
export interface PasskeyRow { id: string; name: string; created_at: string; last_used_at: string | null; backed_up: boolean; transports: string[] }
export interface SessionRow { id: string; created_at: string; last_seen_at: string | null; ip: string | null; user_agent: string | null; auth_method: string; mfa_verified: boolean; current: boolean }

// ============================================================
// Authentication
// ============================================================

async function authPost<T>(path: string, body: unknown): Promise<T> {
  const res = await rawFetch(path, { method: "POST", body: JSON.stringify(body) }, false);
  if (!res.ok) throw await parseError(res, path);
  return res.json() as Promise<T>;
}

function loginResult(r: LoginWire): LoginResult {
  if (r.access_token) accessToken = r.access_token;
  return { status: r.status, mfaToken: r.mfa_token, methods: r.methods, signupToken: r.signup_token, email: r.email, fullName: r.full_name };
}

export const authApi = {
  /** POST /auth/login. Students without 2FA are signed in at once; others get an MFA step. */
  login: async (email: string, password: string): Promise<LoginResult> => {
    const r = await authPost<{ status: LoginResult["status"]; access_token?: string; mfa_token?: string; methods?: string[] }>(
      "/auth/login", { email, password },
    );
    if (r.access_token) accessToken = r.access_token;
    return { status: r.status, mfaToken: r.mfa_token, methods: r.methods };
  },
  /** Passkey sign-in, step 1: a single-use challenge and the WebAuthn request options. */
  passkeyLoginOptions: () => authPost<PasskeyOptions>("/auth/passkeys/login/options", {}),
  /** Passkey sign-in, step 2: the browser's signed answer. Signs in at once (a passkey is already two factors). */
  passkeyLogin: async (challengeId: string, credential: Record<string, unknown>): Promise<LoginResult> =>
    loginResult(await authPost<LoginWire>("/auth/passkeys/login", { challenge_id: challengeId, credential })),
  /** Sign-in providers and their honest status (configured / not_configured / simulated). */
  ssoProviders: () => get<{ key: string; label: string; status: string }[]>("/auth/sso/providers"),
  /** Begins sign-in with Google or Apple: the provider's consent URL to send the browser to. */
  ssoStart: (provider: string) => get<{ url: string }>(`/auth/sso/${provider}/start`),
  /** Completes a provider sign-in. `state` comes back from the provider; the simulated provider (development only) takes "subject|email" as the code and no state. */
  ssoCallback: async (provider: string, code: string, state?: string): Promise<LoginResult> => {
    const query = new URLSearchParams(state ? { code, state } : { code });
    const res = await rawFetch(`/auth/sso/${encodeURIComponent(provider)}/callback?${query}`, { method: "POST" }, false);
    if (!res.ok) throw await parseError(res, "sso");
    return loginResult((await res.json()) as LoginWire);
  },
  /** Finishes signing up after Google or Apple verified the identity (signup key or guardian code still required). */
  signupSso: async (body: SsoSignupBody): Promise<LoginResult> => loginResult(await authPost<LoginWire>("/auth/signup/sso", body)),
  sendCode: (mfaToken: string) => authPost<{ message: string }>("/auth/mfa/send-code", { mfa_token: mfaToken, channel: "email" }),
  verify2FA: async (mfaToken: string, code: string, method: "totp" | "email" | "recovery_code") => {
    const r = await authPost<{ access_token: string }>("/auth/mfa/verify", { mfa_token: mfaToken, method, code });
    accessToken = r.access_token;
  },
  enrollStart: (mfaToken: string) => authPost<{ secret: string; otpauth_uri: string }>("/auth/mfa/enrollment/start", { mfa_token: mfaToken }),
  enrollConfirm: async (mfaToken: string, code: string) => {
    const r = await authPost<{ access_token: string; recovery_codes: string[] }>("/auth/mfa/enrollment/confirm", { mfa_token: mfaToken, code });
    accessToken = r.access_token;
    return r.recovery_codes;
  },
  me: () => get<AuthMeResult>(`${A}/me`),
  demoMode: async (): Promise<{ enabled: boolean; roles: string[] }> => {
    try {
      const res = await rawFetch("/auth/demo-mode", {}, false);
      return res.ok ? res.json() : { enabled: false, roles: [] };
    } catch {
      return { enabled: false, roles: [] };
    }
  },
  demoToken: async (role: Role) => {
    const r = await authPost<{ access_token: string }>("/auth/demo-token", { role });
    accessToken = r.access_token;
  },
  restore: () => refreshSession(),
  logout: async () => {
    try {
      await rawFetch("/auth/logout", { method: "POST", headers: { "X-CSRF-Token": csrfToken() } });
    } finally {
      accessToken = null;
    }
  },
  signupOptions: () => get<{ institutions: { id: string; name: string; students_open: boolean; student_key_required: boolean; guardians_open: boolean; email_domains: string[] }[]; staff_roles: string[]; email_confirmation: boolean }>("/auth/signup/options"),
  signup: (body: Record<string, unknown>) => authPost<{ message: string }>("/auth/signup", body),
  verifyEmail: (token: string, newPassword?: string) =>
    authPost<{ message: string }>("/auth/email-verification/confirm", { token, new_password: newPassword || undefined }),
  verifyEmailCode: (email: string, code: string, newPassword?: string) =>
    authPost<{ message: string }>("/auth/email-verification/confirm-code", { email, code, new_password: newPassword || undefined }),
  resendEmailVerification: (email: string) =>
    authPost<{ message: string }>("/auth/email-verification/resend", { email }),
  requestPasswordReset: (email: string) => authPost<{ message: string }>("/auth/password-reset/request", { email }),
  confirmPasswordReset: (token: string, newPassword: string) =>
    authPost<{ message: string }>("/auth/password-reset/confirm", { token, new_password: newPassword }),
  sessions: () => get<SessionRow[]>("/auth/sessions"),
  revokeSession: (id: string) => del<null>(`/auth/sessions/${id}`),
  logoutAll: () => post<{ message: string }>("/auth/logout-all"),
  changePassword: (current_password: string, new_password: string) => post<{ message: string }>("/auth/password/change", { current_password, new_password }),
  mfaStatus: () => get<{ totp_enabled: boolean; required_for_role: boolean; recovery_codes_remaining: number; email_otp_available: boolean }>("/auth/mfa"),
  totpStart: () => post<{ secret: string; otpauth_uri: string }>("/auth/mfa/totp/start"),
  totpConfirm: (code: string) => post<{ recovery_codes: string[] }>("/auth/mfa/totp/confirm", { code }),
  passkeys: () => get<PasskeyRow[]>("/auth/passkeys"),
  /** Adding a passkey needs the current password (accounts without one: a sign-in within the last 15 minutes). */
  passkeyRegisterOptions: (password?: string) => post<PasskeyOptions>("/auth/passkeys/register/options", { password: password || undefined }),
  passkeyRegister: (challengeId: string, credential: Record<string, unknown>, name: string) =>
    post<PasskeyRow>("/auth/passkeys", { challenge_id: challengeId, credential, name }),
  deletePasskey: (id: string) => del<null>(`/auth/passkeys/${id}`),
};

/** Upload a file (multipart) and return its id. */
export async function uploadFile(file: File, purpose: "submission" | "extension" | "card" | "post" | "assessment") {
  const fd = new FormData();
  fd.append("purpose", purpose);
  fd.append("file", file);
  return req<{ id: string; original_name: string; size_bytes: number }>("/files", { method: "POST", body: fd });
}

// ============================================================
// Screens
// ============================================================

export const remoteApi = {
  // courses
  getCourses: () => get<Course[]>(`${A}/courses`),
  getCourseCatalog: () => get<Course[]>(`${A}/course-catalog`),
  enrollInCourse: (sectionId: string) => post<{ id: string; sectionId: string; status: string }>(`${A}/courses/${sectionId}/enroll`),
  getCourse: (id: string) => get<Course>(`${A}/courses/${id}`),
  getCourseModules: (courseId: string) => get<Module[]>(`${A}/courses/${courseId}/modules`),
  completeLesson: (lessonId: string, done: boolean) => post<{ id: string; completed: boolean }>(`${A}/lessons/${lessonId}/complete`, { done }),

  // assignments
  getAssignments: () => get<Assignment[]>(`${A}/assignments`),
  getAssignment: (id: string) => get<Assignment>(`${A}/assignments/${id}`),
  getSubmissions: () => get<Submission[]>(`${A}/submissions`),
  submitAssignment: async (assignmentId: string, file: File | null, note: string) => {
    const fileId = file ? (await uploadFile(file, "submission")).id : null;
    return post<Submission>(`${A}/assignments/${assignmentId}/submit`, { note, fileId });
  },

  // calendar and workload
  getCalendarEvents: () => get<CalendarEvent[]>(`${A}/calendar-events`),
  getWorkloadCells: () => get<WorkloadCell[]>(`${A}/workload/cells`),
  getWorkloadMonthly: () => get<WorkloadMonthly>(`${A}/workload/monthly`),
  getWorkloadWeek: (week: string) => get<WorkloadWeek>(`${A}/workload/week?week=${week}`),
  getWorkloadCalendar: (month: string) => get<WorkloadCalendar>(`${A}/workload/calendar?month=${month}`),
  getWorkloadByCourse: () => get<WorkloadByCourse[]>(`${A}/workload/by-course`),
  getClashAlerts: () => get<ClashAlert[]>(`${A}/workload/clashes`),
  getTermAlerts: () => get<{ terms: { id: string; code: string; alerts: TermAlert[] }[] }>("/workload/clashes"),

  // planner
  getStudyBlocks: () => get<StudyBlock[]>(`${A}/study-blocks`),
  generateStudyPlan: () => post<StudyBlock[]>(`${A}/study-blocks/generate`),
  acceptStudyBlock: (id: string) => post<StudyBlock>(`${A}/study-blocks/${id}/accept`),
  deleteStudyBlock: (id: string) => del<{ deleted: boolean }>(`${A}/study-blocks/${id}`),
  moveStudyBlock: (id: string, date: string, startTime: string, endTime: string) =>
    patch<StudyBlock>(`${A}/study-blocks/${id}`, { date, startTime, endTime }),
  getTimerSessions: () => get<TimerSession[]>(`${A}/timer-sessions`),
  logTimerSession: (s: Omit<TimerSession, "id">) => post<TimerSession | { stored: false }>(`${A}/timer-sessions`, s),

  // extensions
  getExtensions: () => get<ExtensionRequest[]>(`${A}/extensions`),
  createExtensionRequest: async (r: { assignmentId: string; requestedDeadline: string; reason: string; file?: File | null }) => {
    const fileIds = r.file ? [(await uploadFile(r.file, "extension")).id] : [];
    return post<ExtensionRequest>(`${A}/extensions`, { assignmentId: r.assignmentId, requestedDeadline: r.requestedDeadline, reason: r.reason, fileIds });
  },
  reviewExtension: (id: string, decision: "approved" | "rejected" | "counter_offered", comment: string, approvedDeadline?: string) =>
    post<ExtensionRequest>(`${A}/extensions/${id}/review`, { decision, comment, approvedDeadline }),
  withdrawExtension: (id: string) => post<ExtensionRequest>(`${A}/extensions/${id}/withdraw`),

  // notifications
  getNotifications: () => get<AppNotification[]>(`${A}/notifications`),
  markNotificationRead: (id: string) => post<{ ok: boolean }>(`${A}/notifications/${id}/read`),
  markAllNotificationsRead: () => post<{ ok: boolean }>(`${A}/notifications/read-all`),
  deleteNotification: (id: string) => del<{ deleted: boolean }>(`${A}/notifications/${id}`),

  // project boards
  getKanbanProjects: () => get<KanbanProject[]>(`${A}/kanban/projects`),
  /** The sections where the student can start a board. */
  getBoardSections: () => get<{ id: string; section: string; course: string; term: string }[]>("/workload/boards/sections"),
  createBoard: (sectionId: string, title: string, memberEmails: string[]) =>
    post<{ id: string }>("/workload/boards", { section_id: sectionId, title, member_emails: memberEmails }),
  getProjectGroups: () => get<ProjectGroups[]>(`${A}/project-groups`),
  assignProjectGroups: (assessmentId: string, groupSize: number) => post<ProjectGroups>(`${A}/project-groups/${assessmentId}/assign`, { groupSize }),
  moveGroupMember: (assessmentId: string, studentId: string, boardId: string) => post<ProjectGroups>(`${A}/project-groups/${assessmentId}/move`, { studentId, boardId }),
  getProjectChat: (id: string) => get<Conversation>(`${A}/kanban/projects/${id}/chat`),
  updateProjectRoles: (id: string, roleRequirements: string[], memberRoles: Record<string, string>) =>
    patch<KanbanProject>(`${A}/kanban/projects/${id}/roles`, { role_requirements: roleRequirements, member_roles: memberRoles }),
  getKanbanTasks: () => get<KanbanTask[]>(`${A}/kanban/tasks`),
  getKanbanActivity: () => get<KanbanActivity[]>(`${A}/kanban/activity`),
  moveKanbanTask: (id: string, column: KanbanTask["column"]) => post<{ ok: boolean }>(`${A}/kanban/tasks/${id}/move`, { column }),
  createKanbanTask: (task: Partial<KanbanTask> & { projectId: string; title: string }) => post<KanbanTask>(`${A}/kanban/tasks`, task),
  updateKanbanTask: (id: string, p: Partial<KanbanTask> & { comment?: string }) => patch<KanbanTask>(`${A}/kanban/tasks/${id}`, p),
  deleteKanbanTask: (id: string) => del<{ deleted: boolean }>(`${A}/kanban/tasks/${id}`),

  // discussions and announcements
  getDiscussions: () => get<Discussion[]>(`${A}/discussions`),
  createDiscussion: (d: { assignmentId: string; title: string; body: string; tags: string[] }) => post<Discussion>(`${A}/discussions`, d),
  replyDiscussion: (id: string, text: string) => post<Discussion>(`${A}/discussions/${id}/reply`, { text }),
  likeDiscussion: (id: string) => post<Discussion>(`${A}/discussions/${id}/like`),
  viewDiscussion: (id: string) => post<Discussion>(`${A}/discussions/${id}/view`),
  acceptReply: (discussionId: string, replyId: string) => post<Discussion>(`${A}/discussions/${discussionId}/accept-reply`, { replyId }),
  getAnnouncements: () => get<Announcement[]>(`${A}/announcements`),
  createAnnouncement: (a: { courseId: string; title: string; body: string; pinned: boolean; publishAt?: string | null }) =>
    post<Announcement>(`${A}/announcements`, a),

  // messages
  getConversations: () => get<Conversation[]>(`${A}/conversations`),
  getMessages: (id: string) => get<ChatMessage[]>(`${A}/conversations/${id}/messages`),
  sendMessage: (id: string, body: string) => post<ChatMessage>(`${A}/conversations/${id}/messages`, { body }),
  startConversation: (recipientIds: string[], subject: string, body: string) =>
    post<Conversation>(`${A}/conversations`, { recipientIds, subject, body }),
  getDirectory: (q = "") => get<DirectoryUser[]>(`${A}/directory?q=${encodeURIComponent(q)}`),

  // people / risk
  getStudentsAtRisk: () => get<StudentRisk[]>(`${A}/students-at-risk`),
  /** Every student the caller may see, highest score first. */
  getEarlyWarnings: async () => {
    type Page = { as_of: string; since: string; total: number; students: EarlyWarning[] };
    const students: EarlyWarning[] = [];
    let page: Page;
    do {
      page = await get<Page>(`/workload/early-warning/students?limit=200&offset=${students.length}`);
      students.push(...page.students);
    } while (page.students.length && students.length < page.total);
    return { ...page, students };
  },

  // teaching
  getGradingQueue: () => get<GradingQueueItem[]>(`${A}/grading-queue`),
  gradeSubmission: (submissionId: string, marks: number, feedback: string) =>
    post<GradingQueueItem>(`${A}/grading-queue/${submissionId}/grade`, { marks, feedback }),
  getAssessments: () => get<Assessment[]>(`${A}/assessments`),
  createAssessment: (a: Omit<Assessment, "id" | "submissionsCount" | "status" | "courseCode" | "totalStudents"> & { description?: string; publish?: boolean }) =>
    post<Assessment & { warnings: unknown[] }>(`${A}/assessments`, a),
  getInstructorWorkload: () => get<InstructorWorkload[]>(`${A}/instructor-workload`),

  // coordinator
  getDeadlineSwaps: () => get<DeadlineSwapRequest[]>(`${A}/deadline-swaps`),
  reviewSwap: (id: string, decision: "approved" | "rejected", comment = "") =>
    post<DeadlineSwapRequest>(`${A}/deadline-swaps/${id}/review`, { decision, comment }),
  getCoordinatorHeatmap: (week = "") => get<HeatmapRow[]>(`${A}/coordinator/heatmap?week=${week}`),
  getCoordinatorCalendar: (month: string) => get<DeadlineCalendar>(`${A}/coordinator/calendar?month=${month}`),
  getWeeklyDeadlineDistribution: () => get<WeeklyDeadlineRow[]>(`${A}/coordinator/deadline-distribution`),

  // registrar
  getExams: () => get<Exam[]>(`${A}/exams`),
  publishExamSchedule: (confirm = false) => post<{ ok: boolean; publishedAt: string; notified: number }>(`${A}/exams/publish`, { confirm }),
  createExam: (e: { assessmentId?: string; courseCode: string; date: string; startTime: string; durationMinutes: number; room: string; seats?: number; invigilators: string[] }) =>
    post<Exam>(`${A}/exams`, e),

  // analytics
  getSubmissionAnalytics: () => get<SubmissionAnalytics & { suppressed: boolean; cohortSize: number }>(`${A}/analytics/submissions`),
  getStudyHours: () => get<StudyHourRow[]>(`${A}/analytics/study-hours`),
  getMonthlyActivity: () => get<MonthlyActivityRow[]>(`${A}/analytics/monthly-activity`),
  getRecentActivity: () => get<RecentActivityItem[]>(`${A}/activity/recent`),
  getRiskDistribution: () => get<RiskDistributionRow[]>(`${A}/analytics/risk-distribution`),
  getDepartmentCoursePerformance: () => get<DepartmentPerformanceRow[]>(`${A}/analytics/department`),
  getParentSummary: () => get<ParentSummary>(`${A}/parent/summary`),

  // administration
  getAuditLogs: () => get<AuditLog[]>(`${A}/audit-logs`),
  getSystemThresholds: () => get<SystemThreshold[]>(`${A}/system-thresholds`),
  updateSystemThreshold: (id: string, value: string) => post<SystemThreshold>(`${A}/system-thresholds/${id}`, { value }),
  getAdminOverview: () => get<AdminOverview>(`${A}/admin/overview`),
  /** The backend exposes API liveness only. */
  getReadiness: async (): Promise<{ status: string }> => {
    const res = await fetch("/api/health", { signal: AbortSignal.timeout(5000) });
    if (!res.ok) throw new Error("Health check failed");
    return res.json();
  },
  supportLookup: (q: string) => get<(UserRow & { permissions: string[]; mfaEnrolled: boolean })[]>(`${A}/support/users?q=${encodeURIComponent(q)}`),

  // support
  getTickets: () => get<SupportTicket[]>(`${A}/tickets`),
  createTicket: (t: { subject: string; description: string; category: string; priority: string }) => post<SupportTicket>(`${A}/tickets`, t),
  replyTicket: (id: string, text: string, internal = false) => post<SupportTicket>(`${A}/tickets/${id}/reply`, { text, internal }),
  updateTicketStatus: (id: string, status: SupportTicket["status"]) => post<SupportTicket>(`${A}/tickets/${id}/status`, { status }),

  // reports (built by the server)
  getReportExports: () => get<ReportExportRow[]>("/reports"),
  requestReport: (r: { kind: string; file_format: "pdf" | "xlsx"; date_from: string; date_to: string; section_id?: string; student_id?: string }) =>
    post<ReportExportRow>("/reports", r),
  // F23: advisees / linked students the caller may export a progress report for
  getReportStudents: () => get<ReportStudent[]>("/reports/students"),
  downloadReport: async (id: string, filename: string) => {
    await downloadFrom(`/reports/${id}/download`, filename, "download");
  },
  downloadFile: async (id: string, filename: string) => {
    await downloadFrom(`/files/${id}`, filename, "download");
  },
  downloadText: (filename: string, content: string, contentType = "text/plain;charset=utf-8") => {
    saveBlob(new Blob([content], { type: contentType }), filename);
  },

  // calendar integrations (provider adapters are SIMULATED in this build)
  getCalendarConnections: () => get<CalendarConnection[]>("/calendar-connections"),
  getCalendarProviders: () => get<CalendarProviderInfo[]>("/calendar-providers"),
  /** Live providers: the consent URL to send the browser to. */
  startCalendarConnect: (provider: "google" | "microsoft") => post<{ url: string }>(`/calendar-connections/${provider}/start`),
  /** Live providers pass the code and state the consent screen returned; simulated ones pass nothing. */
  connectCalendar: (c: { provider: "google" | "microsoft"; code?: string; state?: string }) => post<CalendarConnection>("/calendar-connections", { provider: c.provider, authorization_code: c.code ?? "simulated-consent", state: c.state }),
  syncCalendar: (id: string) => post<CalendarSyncResult>(`/calendar-connections/${id}/sync`),
  revokeCalendar: (id: string) => post<CalendarConnection>(`/calendar-connections/${id}/revoke`),

  updateProfile: (p: {
  full_name?: string;
  phone?: string | null;
  timezone?: string;
}) => patch<unknown>("/me", p),

  // personal preferences (notifications, study time)
  getPreferences: () => get<Preferences>("/me/preferences"),
  savePreferences: (p: Preferences) => put<Preferences>("/me/preferences", p),

  // term
  getSemester: () => get<SemesterInfo & { startDate?: string; endDate?: string }>(`${A}/semester`),
};

/** Super admins use the admin prediction model. */

export const extendedApi = {
  getRolePredictions: (role: Role) => get<RolePrediction>(`${A}/ml/${role === "superadmin" ? "admin" : role}`),
  getMlModels: () => get<MlModelInfo[]>(`${A}/ml/models`),
  // The chat keeps the caller's own role (a super administrator gets their own suggested questions); the server
  // answers from the administrator's forecast for both.
  getModelChat: (role: Role) => get<ModelChatInfo>(`${A}/ml/${role}/chat`),
  askModel: (role: Role, messages: ModelChatTurn[]) => post<ModelChatAnswer>(`${A}/ml/${role}/chat`, { messages }),
  retrainMlModels: () => post<{ ok: boolean; requestedAt: string; jobs: { task: string; jobId: string; status: string }[] }>(`${A}/ml/retrain`),

  getUsers: () => get<UserRow[]>(`${A}/users`),
  setUserStatus: (id: string, status: "active" | "disabled", reason: string) => patch<unknown>(`/users/${id}/status`, { status, reason }),
  // roles of one person (feature 2)
  getUserRoles: (userId: string) => get<UserGrant[]>(`/auth/admin/users/${userId}/roles`),
  getAdminRoles: () => get<{ id: string; key: string; name: string; default_scope: string }[]>("/auth/admin/roles"),
  getScopes: () => get<Record<"departments" | "programs" | "sections", { id: string; name: string }[]>>("/auth/admin/scopes"),
  giveRole: (userId: string, role: string, scopeType: string, scopeId: string | null) =>
    post<UserGrant>(`/auth/admin/users/${userId}/roles`, { role_key: role, scope_type: scopeType, scope_id: scopeId }),
  removeRole: (userId: string, grantId: string) => del<null>(`/auth/admin/users/${userId}/roles/${grantId}`),
  getRegistrationKeys: () => get<RegistrationKey[]>(`${A}/registration-keys`),
  createRegistrationKey: (role: Role, note: string, maxUses: number) => post<RegistrationKey>(`${A}/registration-keys`, { role, note, max_uses: maxUses }),
  revokeRegistrationKey: (id: string) => post<RegistrationKey>(`${A}/registration-keys/${id}/revoke`),
  deleteRegistrationKey: (id: string) => del<{ deleted: boolean }>(`${A}/registration-keys/${id}`),

  getTerms: () => get<TermInfo>(`${A}/terms`),
  // super administrator console
  getSuperOverview: () => get<SuperOverview>(`${A}/super-admin`),
  grantAdmin: (email: string, role: "admin" | "superadmin") => post<SuperOverview>(`${A}/administrators`, { email, role }),
  revokeAdmin: (userId: string, role: "admin" | "superadmin") => del<SuperOverview>(`${A}/administrators/${userId}?role=${role}`),

  // course and section management (F4)
  listCourses: () => get<CourseRecord[]>(`/courses`),
  getDepartments: () => get<{ id: string; code: string; name: string }[]>(`/departments`),
  getCohorts: () => get<{ id: string; code: string; name: string; program_id: string }[]>(`/cohorts`),
  getTermRecords: () => get<TermRecord[]>(`/terms`),
  createCourse: (body: { department_id: string; term_id: string; code: string; title: string; credits: number }) =>
    post<CourseRecord>(`/courses`, body),
  createSection: (
  courseId: string,
  body: {
    code: string;
    cohort_id: string | null;
    schedule?: CourseSection["schedule"];
  }
) =>
  post<CourseSection>(`/courses/${courseId}/sections`, {
    ...body,
    schedule: body.schedule ?? [],
  }),
  getRoster: (sectionId: string) => get<RosterRow[]>(`/sections/${sectionId}/roster`),
  enrollByEmail: (sectionId: string, email: string) => post<{ id: string; status: string }>(`/sections/${sectionId}/enrollments`, { email }),
  dropStudent: (sectionId: string, studentId: string) => del<null>(`/sections/${sectionId}/enrollments/${studentId}`),
  importRoster: async (sectionId: string, file: File, dryRun: boolean) => {
    const fd = new FormData();
    fd.append("file", file);
    return req<ImportReport>(`/sections/${sectionId}/enrollments/import?dry_run=${dryRun}`, { method: "POST", body: fd });
  },
  getStaff: (sectionId: string) => get<StaffRow[]>(`/sections/${sectionId}/staff`),
  setStaffByEmail: (sectionId: string, email: string, role: StaffRow["role_key"], granted?: string[] | null) =>
    put<StaffRow>(`/sections/${sectionId}/staff`, { email, role_key: role, granted_capabilities: granted ?? null }),
  removeStaff: (sectionId: string, userId: string, role: StaffRow["role_key"]) =>
    del<null>(`/sections/${sectionId}/staff/${userId}?role_key=${role}`),

  // assessment lifecycle (F5, F8)
  getAssessmentDetail: (id: string) => get<AssessmentDetail>(`/assessments/${id}`),
  updateAssessment: (id: string, body: Partial<Omit<AssessmentDetail, "id" | "version">> & { expected_version: number; confirm_warnings?: boolean; confirm_reschedule?: boolean }) =>
    patch<AssessmentDetail>(`/assessments/${id}`, body),
  publishAssessment: (id: string, publishAt: string | null, confirmWarnings: boolean) =>
    post<AssessmentDetail>(`/assessments/${id}/publish`, { publish_at: publishAt, confirm_warnings: confirmWarnings }),
  cancelAssessment: (id: string, reason: string) => post<AssessmentDetail>(`/assessments/${id}/cancel`, { reason }),
  waiveLatePenalty: (submissionId: string, reason: string) => post<{ id: string; waived: boolean }>(`/submissions/${submissionId}/waive`, { reason }),
  // F8: late policy on its own (instructor/TA editors and Course Coordinators) + late submissions to waive
  setLatePolicy: (id: string, body: LatePolicyBody) => put<AssessmentDetail>(`/assessments/${id}/late-policy`, body),
  getLateSubmissions: (id: string) => get<LateSubmissionRow[]>(`${A}/assessments/${id}/late-submissions`),

  // milestones (F9)
  getMilestones: (assessmentId: string) => get<MilestoneRow[]>(`/assessments/${assessmentId}/milestones`),
  addMilestone: (assessmentId: string, body: MilestoneBody) => post<MilestoneRow[]>(`/assessments/${assessmentId}/milestones`, body),
  editMilestone: (milestoneId: string, body: MilestoneBody) => put<MilestoneRow[]>(`/milestones/${milestoneId}`, body),

  // student effort estimates (F10)
  getMyEstimate: (assessmentId: string) => get<MyEstimate>(`/assessments/${assessmentId}/my-estimate`),
  setMyEstimate: (assessmentId: string, hours: number, note: string) => put<MyEstimate>(`/assessments/${assessmentId}/my-estimate`, { hours, note }),
  getEstimateSummary: (assessmentId: string) => get<EstimateSummary>(`/assessments/${assessmentId}/estimates/summary`),

  // planner (F14): the API route reports what couldn't be scheduled
  regenerateStudyPlan: () => post<PlanRegenerateResult>(`/study-plan/regenerate`),

  // escalation alerts (F18)
  getAlerts: () => get<EscalationAlertRow[]>(`/alerts`),
  acknowledgeAlert: (id: string) => post<EscalationAlertRow>(`/alerts/${id}/acknowledge`),

  // calendar file (F6)
  downloadCalendarIcs: async () => {
    await downloadFrom(`/calendar/export.ics`, "deadlines.ics", "ics");
  },

  createTerm: (body: TermInput) => post<TermRecord>(`/terms`, body),
  updateTerm: (id: string, body: Partial<Omit<TermInput, "code">>) => patch<TermRecord>(`/terms/${id}`, body),
  archiveTerm: (id: string) => post<TermRecord>(`/terms/${id}/archive`),
  createHoliday: (day: string, name: string) => post<HolidayRecord>(`/holidays`, { day, name }),
  deleteHoliday: (id: string) => del<null>(`/holidays/${id}`),

  getNotificationTemplates: () => get<NotificationTemplateRow[]>(`${A}/notification-templates`),
  updateNotificationTemplate: (kind: string, body: { title?: string; body?: string; why?: string }) =>
    put<NotificationTemplateRow>(`${A}/notification-templates/${encodeURIComponent(kind)}`, body),
  resetNotificationTemplate: (kind: string) => del<NotificationTemplateRow>(`${A}/notification-templates/${encodeURIComponent(kind)}`),

  getSettings: () => get<SettingRow[]>(`/admin/settings`),
  updateSetting: (key: string, value: unknown) => put<SettingRow>(`/admin/settings/${encodeURIComponent(key)}`, { value }),
  resetSetting: (key: string) => del<SettingRow>(`/admin/settings/${encodeURIComponent(key)}`),
  getAdvisees: () => get<(StudentRisk & { successProbability: number; priorityScore: number; visibility: string; reasons: string[] })[]>(`${A}/advisees`),
  addIntervention: (studentId: string, body: { kind: "meeting" | "email" | "call" | "referral" | "study_plan" | "other"; summary: string; notes?: string; followUpOn?: string }) =>
    post<{ id: string }>(`${A}/advisees/${studentId}/interventions`, body),
  getAdviseeExtensions: () => get<ExtensionRequest[]>(`${A}/advisees/extensions`),
  // F16: an advisee's logged time vs estimates (student must allow "detail")
  getAdviseeTimeTracking: (studentId: string, days = 28) => get<AdviseeTimeTracking>(`${A}/advisees/${studentId}/time-tracking?days=${days}`),
  // F7: advisor / help-desk recorded review on an extension request (no decision)
  adviseExtension: (id: string, recommendation: "support" | "oppose" | "info", comment: string) =>
    post<ExtensionRequest>(`${A}/extensions/${id}/advise`, { recommendation, comment }),
  getSupportDisputes: () => get<ExtensionRequest[]>(`${A}/support/disputes`),

  getRolePermissions: (role: Role) => get<RolePermissionsResult>(`${A}/permissions/${role}`),
  updatePermissionOverrides: (role: Role, overrides: Record<string, boolean>) =>
    put<RolePermissionsResult>(`${A}/permissions/${role}`, { overrides }),
  resetPermissionOverrides: (role: Role) => put<RolePermissionsResult>(`${A}/permissions/${role}`, { overrides: {}, reset: true }),
  getRolePermissionRows: () => get<RolePermission[]>(`${A}/role-permissions`),

  getFamilyInvites: () => get<FamilyInvite[]>(`${A}/family-invites`),
  createFamilyInvite: (guardianEmail: string, relation: string) => post<FamilyInvite>(`${A}/family-invites`, { guardianEmail, relation }),
  revokeFamilyInvite: (id: string) => post<FamilyInvite>(`${A}/family-invites/${id}/revoke`),
};
