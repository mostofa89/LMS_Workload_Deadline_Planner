// Shared — used by several features (not tied to one of F1–F25)

// ============================================================
// DeadlineX — Global TypeScript domain model
// Single source of truth for all feature modules.
// ============================================================

export type Role =
  | "student"
  | "instructor"
  | "teaching_assistant"
  | "coordinator"
  | "department_head"
  | "advisor"
  | "parent"
  | "exam_controller"
  | "registrar"
  | "admin"
  | "superadmin"
  | "support";

export interface User {
  id: string;
  name: string;
  email: string;
  phone?: string | null;
  timezone?: string;
  role: Role;
  roleName: string;
  department?: string;
  studentId?: string;
  employeeId?: string;
  avatarInitials: string;
  title?: string;
  /** Courses (student) or assigned courses (staff) */
  courseIds?: string[];
  linkedStudentId?: string; // parent/guardian, advisor
  semester?: string;
  academicYear?: string;
}

// ---------------- Courses ----------------

export type CourseStatus = "active" | "completed" | "upcoming";

export interface Lesson {
  id: string;
  title: string;
  duration: string; // e.g. "12:40"
  type: "video" | "pdf" | "reading" | "quiz";
  completed: boolean;
}

export interface Module {
  id: string;
  title: string;
  lessons: Lesson[];
  completed: boolean;
}

export interface Course {
  id: string;
  code: string;
  name: string;
  instructor: string;
  instructorEmail: string;
  department: string;
  semester: string;
  credits: number;
  progress: number; // 0-100
  totalModules: number;
  totalAssignments: number;
  completedAssignments: number;
  nextDeadline?: string; // ISO
  nextDeadlineTitle?: string;
  status: CourseStatus;
  color: string; // hex accent used across charts/calendar
  icon: string; // lucide icon name hint, e.g. "BrainCircuit"
  description: string;
  objectives: string[];
  enrolledStudents: number;
  enrolled?: boolean;
  attendance: number; // %
  performanceScore: number; // 0-100
  improvement: number; // % vs last period
  remainingLessons: number;
  grade?: string;
}

// ---------------- Assignments ----------------

export type AssignmentStatus = "pending" | "submitted" | "graded" | "overdue";
export type Priority = "critical" | "high" | "medium" | "low";
export type Difficulty = "easy" | "moderate" | "hard" | "expert";

export interface Assignment {
  id: string;
  courseId: string;
  courseCode: string;
  courseName: string;
  courseColor: string;
  title: string;
  type: "assignment" | "quiz" | "exam" | "project_milestone" | "presentation" | "study_session";
  description: string;
  instructions: string[];
  attachments: { id?: string; name: string; size: string; type: string }[];
  maxMarks: number;
  weightage: number; // % of final grade
  estimatedHours: number;
  publishedAt: string; // ISO
  dueAt: string; // ISO
  status: AssignmentStatus;
  priority: Priority;
  difficulty: Difficulty;
  latePolicy: string;
  submissionId?: string;
  grade?: number;
  feedback?: string;
  submittedAt?: string;
  lateByHours?: number;
  penaltyApplied?: number; // %
  adjustedMarks?: number;
  extendedDeadline?: string; // approved extension new deadline
}

export interface Submission {
  id: string;
  assignmentId: string;
  studentId: string;
  studentName: string;
  submittedAt: string;
  fileName: string;
  fileSize: string;
  note?: string;
  status: "submitted" | "late" | "graded" | "resubmitted";
  grade?: number;
  feedback?: string;
  onTime: boolean;
}

// ---------------- Calendar / Deadlines ----------------

export type EventType =
  | "assignment"
  | "quiz"
  | "exam"
  | "project_milestone"
  | "presentation"
  | "study_session";

export interface CalendarEvent {
  id: string;
  title: string;
  type: EventType;
  courseId: string;
  courseCode: string;
  courseColor: string;
  start: string; // ISO
  end?: string;
  allDay?: boolean;
  status?: "due_soon" | "upcoming" | "overdue" | "submitted";
  location?: string;
  description?: string;
}

// ---------------- Workload ----------------

export type WorkloadStatus = "light" | "moderate" | "heavy" | "overloaded";

export interface WorkloadCell {
  date: string; // ISO date
  day: string; // Monday..
  hours: number;
  assignments: number;
  courses: string[]; // course codes contributing
  deadlines: string[]; // deadline titles
  level: WorkloadStatus;
}

export interface WorkloadByCourse {
  courseId: string;
  courseCode: string;
  courseName: string;
  courseColor: string;
  estimatedHours: number;
  actualHours: number;
  percentage: number;
}

export interface ClashAlert {
  id: string;
  severity: "critical" | "high" | "medium";
  title: string;
  type: "deadline_24h" | "major_assessments_week" | "exam_clash" | "excessive_workload";
  affectedCourses: string[];
  conflictingDeadlines: { title: string; dueAt: string }[];
  combinedWorkloadHours: number;
  recommendation: string;
  suggestedAlternativeDates: string[];
}

/** A clash or overload somewhere in the term (the Alerts page). Which fields are filled depends on `type`. */
export interface TermAlert {
  type: "deadline_clash" | "daily_overload" | "weekly_overload";
  severity: "critical" | "high" | "medium";
  assessments: { id: string; title: string; course_code: string; due_at: string }[];
  affected_students: number;
  within_hours?: number;
  date?: string;
  week_start?: string;
  hours?: number;
  threshold_hours?: number;
  /** A better date per assessment id. */
  suggestions?: Record<string, string | null>;
}

export interface EarlyWarning {
  student_id: string;
  name: string;
  score: number | null;
  level: "Low" | "Medium" | "High" | null;
  scoring_method: "xgboost_policy" | "xgboost_outcomes" | "rules" | "unscored";
  reasons: { signal: string; points: number; explanation: string }[];
  suggested_actions: string[];
  available_signals: string[];
  last_observed_at: string | null;
}

export interface StudyBlock {
  id: string;
  taskId: string;
  taskTitle: string;
  courseId: string;
  courseCode: string;
  courseColor: string;
  date: string; // ISO
  startTime: string; // "09:00"
  endTime: string; // "10:30"
  type: "deep_work" | "review" | "break" | "reading";
  priority: Priority;
  aiGenerated: boolean;
  accepted: boolean;
  completed: boolean;
}

export interface PlannerPreferences {
  availableHoursPerDay: number;
  preferredStudyTime: "morning" | "afternoon" | "evening" | "night";
  dailyMaxHours: number;
  priorityCourseIds: string[];
  difficultyPreference: "deadline_order" | "difficulty_first" | "balanced";
}

// ---------------- Extensions ----------------

export type ExtensionStatus = "pending" | "approved" | "rejected" | "withdrawn" | "counter_offered";

export interface ExtensionRequest {
  id: string;
  assignmentId: string;
  assignmentTitle: string;
  courseId: string;
  courseCode: string;
  studentId: string;
  studentName: string;
  originalDeadline: string;
  requestedDeadline: string;
  approvedDeadline?: string;
  reason: string;
  supportingDocument?: { name: string; size: string };
  status: ExtensionStatus;
  submittedAt: string;
  reviewedBy?: string;
  reviewedAt?: string;
  comments: { author: string; role: string; text: string; at: string }[];
  penaltyWaived?: boolean;
  history: { event: string; at: string; actor: string }[];
}

// ---------------- Notifications ----------------

export type NotificationCategory =
  | "assignment_reminder"
  | "deadline_change"
  | "extension_decision"
  | "grade_published"
  | "announcement"
  | "escalation"
  | "system";

export interface AppNotification {
  id: string;
  category: NotificationCategory;
  title: string;
  body: string;
  at: string; // ISO
  read: boolean;
  link?: string;
  courseCode?: string;
}

// ---------------- Kanban ----------------

export type KanbanColumn = "todo" | "in_progress" | "under_review" | "completed";

export interface KanbanTask {
  id: string;
  column: KanbanColumn;
  title: string;
  projectId: string;
  assigneeId: string;
  assigneeName: string;
  assigneeInitials: string;
  dueDate: string;
  estimatedHours: number;
  priority: Priority;
  labels: string[];
  checklist: { text: string; done: boolean }[];
  comments: { author: string; text: string; at: string }[];
  attachments: number;
  description?: string;
}

export interface KanbanActivity {
  id: string;
  member: string;
  action: string;
  target: string;
  at: string;
}

// ---------------- Discussions & Announcements ----------------

export interface DiscussionReply {
  id: string;
  author: string;
  role: "student" | "instructor" | "teaching_assistant";
  text: string;
  at: string;
  likes: number;
  accepted?: boolean;
}

export interface Discussion {
  id: string;
  courseId: string;
  courseCode: string;
  title: string;
  body: string;
  author: string;
  authorRole: "student" | "instructor";
  at: string;
  replies: DiscussionReply[];
  likes: number;
  views: number;
  tags: string[];
  pinned?: boolean;
}

export interface Announcement {
  id: string;
  title: string;
  body: string;
  author: string;
  scope: "course" | "department" | "institutional";
  courseCode?: string;
  at: string;
  priority: "important" | "normal";
  pinned?: boolean;
  scheduledFor?: string;
}

// ---------------- People / Risk ----------------

export interface StudentRisk {
  id: string;
  name: string;
  studentId: string;
  department: string;
  program?: string;
  riskScore: number; // 0-100
  /** Where the score came from: the activated ML model or the documented rules. */
  riskSource?: "ml" | "rules";
  /** Plain-language reasons behind the level. */
  reasons?: string[];
  riskLevel: "low" | "medium" | "high" | "critical";
  missedDeadlines: number;
  lateSubmissions: number;
  gpaTrend: number[]; // last 6 terms
  attendance: number;
  workloadStatus: WorkloadStatus;
  performanceTrend: number[]; // weekly scores
  lastIntervention?: string;
  interventionStatus?: "none" | "monitoring" | "contacted" | "meeting_scheduled";
}

// ---------------- Instructor / Coordinator ----------------

export interface GradingQueueItem {
  submissionId: string;
  assignmentId: string;
  assignmentTitle: string;
  courseCode: string;
  studentId: string;
  studentName: string;
  submittedAt: string;
  dueAt: string;
  late: boolean;
  lateByHours?: number;
  penalty?: number;
  waived?: boolean;
  waiverReason?: string | null;
  maxMarks: number;
  fileName: string;
  status: "ungraded" | "draft" | "graded" | "approved";
  marks?: number;
  adjustedMarks?: number;
  feedback?: string;
  gradedAt?: string | null;
  canGrade?: boolean;
  fileId?: string | null;
  note?: string | null;
}

export interface Assessment {
  id: string;
  courseId: string;
  courseCode: string;
  title: string;
  type: "assignment" | "quiz" | "exam" | "project_milestone" | "presentation";
  dueAt: string;
  estimatedHours: number;
  maxMarks: number;
  weightage: number;
  submissionsCount: number;
  totalStudents: number;
  status: "published" | "draft" | "closed" | "scheduled";
  latePolicy: string;
}

export interface DeadlineSwapRequest {
  id: string;
  courseId: string;
  courseCode: string;
  instructor: string;
  currentDeadline: string;
  requestedDeadline: string;
  reason: string;
  status: "pending" | "approved" | "rejected";
  conflictsWith?: string[];
  at: string;
}

export interface InstructorWorkload {
  instructor: string;
  department: string;
  courses: number;
  students: number;
  pendingGrading: number;
  weeklyHours: number;
  loadPercent: number;
}

// ---------------- Registrar / Exams ----------------

export interface Exam {
  id: string;
  courseCode: string;
  courseName: string;
  date: string; // ISO
  startTime: string;
  durationMinutes: number;
  room: string;
  seats: number;
  enrolled: number;
  invigilators: string[];
  status: "scheduled" | "published" | "draft" | "clash";
  clashWith?: string;
  term: string;
}

// ---------------- Admin ----------------

export type PermissionKey =
  | "dashboard.access"
  | "courses.access"
  | "calendar.access"
  | "workload.access"
  | "planner.access"
  | "analytics.access"
  | "notifications.access"
  | "assessments.access"
  | "extensions.access"
  | "projects.access"
  | "messages.access"
  | "announcements.access"
  | "advisees.access"
  | "exams.access"
  | "terms.access"
  | "courses.manage"
  | "admins.manage"
  | "users.access"
  | "regkeys.access"
  | "roles.access"
  | "settings.access"
  | "settings.manage"
  | "ml.access"
  | "audit.access"
  | "support.access"
  | "grading.grade"
  | "extensions.review"
  | "exams.publish"
  | "report_export"
  | "extensions.advise" // F7: advisor / help-desk review on an extension request
  | "latepolicy.manage" // F8: configure late policies (coordinator, assessment editors)
  | "timelogs.advisee"; // F16: advisee time logs vs estimates

export interface RolePermission {
  role: Role;
  permissions: Record<PermissionKey, boolean>;
}

export interface AuditLog {
  id: string;
  timestamp: string;
  user: string;
  role: Role;
  action: string;
  resource: string;
  ip: string;
  status: "success" | "failed" | "warning";
  details?: string;
}

export interface SystemThreshold {
  id: string;
  name: string;
  description: string;
  value: string;
  unit: string;
  category: "workload" | "reminders" | "escalation" | "late_policy";
}

export interface SupportTicket {
  id: string;
  userId: string;
  userName: string;
  userRole: Role;
  category: "extension_dispute" | "login_problem" | "access_problem" | "grade_issue" | "general";
  subject: string;
  description: string;
  priority: Priority;
  status: "open" | "pending" | "resolved" | "escalated";
  assignee: string;
  createdAt: string;
  updatedAt: string;
  conversation: { author: string; role: "requester" | "support"; text: string; at: string; internal?: boolean }[];
}

// ---------------- Analytics ----------------

export interface SubmissionAnalytics {
  onTimeRate: number;
  lateRate: number;
  missingRate: number;
  avgCompletionHours: number;
  gradeDistribution: { grade: string; count: number }[];
  effortComparison: { week: string; estimated: number; actual: number }[];
  submissionTrend: { week: string; onTime: number; late: number; missing: number }[];
}

export interface ReportDefinition {
  id: string;
  name: string;
  description: string;
  icon: string;
  audience: Role[];
}

// ---------------- Time tracking ----------------

export interface TimerSession {
  id: string;
  taskId: string;
  taskTitle: string;
  courseCode: string;
  date: string;
  minutes: number;
  mode: "focus" | "break";
  completed: boolean;
}

// ---------------- Semester ----------------

export interface SemesterInfo {
  current: string;
  academicYear: string;
  weeksElapsed: number;
  weeksTotal: number;
}
