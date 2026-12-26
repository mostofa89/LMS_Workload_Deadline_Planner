"""F03 sidebar presentation only. Authorization stays in the destination role system."""


from typing import Any

from app.controllers.roles import SYSTEM_ROLES

ROLE_LABELS = {key: role["name"] for key, role in SYSTEM_ROLES.items()}
ROLE_PRECEDENCE = [
    "superadmin",
    "admin",
    "registrar",
    "department_head",
    "coordinator",
    "instructor",
    "teaching_assistant",
    "advisor",
    "support",
    "parent",
    "student",
]

UI_PERMISSIONS: dict[str, dict[str, Any]] = {
    "dashboard.access": {"always": True},
    "notifications.access": {"always": True},
    "settings.access": {"always": True},
    "support.access": {"always": True},
    "courses.access": {"any": ["self.read", "course.read"], "grants": ["course.read"]},
    "calendar.access": {
        "any": ["self.read", "course.read", "exam.read", "guardian.read_linked"],
        "grants": ["course.read"],
    },
    "workload.access": {
        "any": ["self.read", "workload.read"],
        "grants": ["workload.read"],
    },
    "planner.access": {"any": ["studyplan.manage"], "grants": ["studyplan.manage"]},
    "analytics.access": {
        "any": ["analytics.read", "risk.read"],
        "grants": ["analytics.read"],
    },
    "assessments.access": {
        "any": ["self.read", "assessment.read"],
        "grants": ["assessment.read"],
    },
    "extensions.access": {
        "any": ["extension.request", "extension.read"],
        "grants": ["extension.read"],
    },
    "projects.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["board.manage"],
    },
    "messages.access": {
        "any": ["self.read", "course.read", "student.read_assigned", "board.manage"],
        "grants": ["course.read"],
    },
    "announcements.access": {
        "any": ["self.read", "course.read", "announcement.manage"],
        "grants": ["course.read"],
    },
    "advisees.access": {
        "any": ["student.read_assigned"],
        "grants": ["student.read_assigned"],
    },
    "exams.access": {"any": ["exam.read"], "grants": ["exam.read"]},
    "terms.access": {"any": ["term.manage"], "grants": ["term.manage"]},
    "courses.manage": {
        "any": ["course.manage", "enrollment.manage"],
        "grants": ["enrollment.manage"],
    },
    "admins.manage": {"any": ["admin.manage"], "grants": ["admin.manage"]},
    "users.access": {"any": ["user.manage"], "grants": ["user.manage"]},
    "regkeys.access": {"any": ["regkeys.manage"], "grants": ["regkeys.manage"]},
    "roles.access": {"any": ["role.manage"], "grants": ["role.manage"]},
    "settings.manage": {"any": ["config.manage"], "grants": ["config.manage"]},
    "ml.access": {"any": ["ml.read"], "grants": ["ml.read"]},
    "audit.access": {
        "any": ["audit.read", "audit.read_minimal"],
        "grants": ["audit.read_minimal"],
    },
    "grading.grade": {"any": ["submission.grade"], "grants": ["submission.grade"]},
    "extensions.review": {
        "any": ["extension.approve", "extension.coordinate"],
        "grants": ["extension.approve"],
    },
    "exams.publish": {"any": ["exam.manage"], "grants": ["exam.manage"]},
    "report_export": {
        "any": ["report.export", "report.export_student"],
        "grants": ["report.export"],
    },
    "extensions.advise": {"any": ["extension.review"], "grants": ["extension.review"]},
    "latepolicy.manage": {
        "any": ["latepolicy.manage", "assessment.update"],
        "grants": ["latepolicy.manage"],
    },
    "timelogs.advisee": {
        "any": ["timelog.read_assigned"],
        "grants": ["timelog.read_assigned"],
    },
}

NAV_TREE: list[dict[str, Any]] = [
    {
        "title": "Overview",
        "items": [
            {
                "label": "Dashboard",
                "href": "/dashboard",
                "icon": "LayoutDashboard",
                "permission": "dashboard.access",
                "roleHome": True,
            },
            {
                "label": "Courses",
                "href": "/courses",
                "icon": "BookOpen",
                "permission": "courses.access",
            },
            {
                "label": "Calendar",
                "href": "/calendar",
                "icon": "CalendarDays",
                "permission": "calendar.access",
            },
            {
                "label": "Workload",
                "href": "/workload",
                "icon": "Gauge",
                "permission": "workload.access",
            },
            {
                "label": "Planner",
                "href": "/planner",
                "icon": "GanttChartSquare",
                "permission": "planner.access",
            },
            {
                "label": "Analytics",
                "href": "/analytics",
                "icon": "ChartColumnBig",
                "permission": "analytics.access",
            },
            {
                "label": "Reports",
                "href": "/reports",
                "icon": "FileBarChart",
                "permission": "report_export",
            },
            {
                "label": "Notifications",
                "href": "/notifications",
                "icon": "Bell",
                "permission": "notifications.access",
                "badge": "notifications",
            },
        ],
    },
    {
        "title": "Teaching & learning",
        "items": [
            {
                "label": "Assessments",
                "href": "/assessments",
                "icon": "ClipboardList",
                "permission": "assessments.access",
                "badge": "grading",
            },
            {
                "label": "Extensions",
                "href": "/extensions",
                "icon": "FileClock",
                "permission": "extensions.access",
            },
            {
                "label": "Project boards",
                "href": "/projects",
                "icon": "KanbanSquare",
                "permission": "projects.access",
            },
            {
                "label": "Groups",
                "href": "/projects",
                "icon": "Users",
                "permission": "projects.access",
            },
            {
                "label": "Messages",
                "href": "/messages",
                "icon": "Mail",
                "permission": "messages.access",
            },
            {
                "label": "Advisees",
                "href": "/advisees",
                "icon": "Users",
                "permission": "advisees.access",
            },
            {
                "label": "Announcements",
                "href": "/announcements",
                "icon": "Megaphone",
                "permission": "announcements.access",
            },
        ],
    },
    {
        "title": "Administration",
        "items": [
            {
                "label": "Examinations",
                "href": "/examinations",
                "icon": "FileSpreadsheet",
                "permission": "exams.access",
            },
            {
                "label": "Super admin",
                "href": "/super-admin",
                "icon": "Crown",
                "permission": "admins.manage",
            },
            {
                "label": "Course management",
                "href": "/course-management",
                "icon": "LibraryBig",
                "permission": "courses.manage",
            },
            {
                "label": "Terms & holidays",
                "href": "/terms",
                "icon": "CalendarRange",
                "permission": "terms.access",
            },
            {
                "label": "Users",
                "href": "/users",
                "icon": "Users",
                "permission": "users.access",
            },
            {
                "label": "Registration keys",
                "href": "/registration-keys",
                "icon": "KeyRound",
                "permission": "regkeys.access",
            },
            {
                "label": "Roles & permissions",
                "href": "/roles-permissions",
                "icon": "ShieldCheck",
                "permission": "roles.access",
            },
            {
                "label": "System settings",
                "href": "/settings?tab=system",
                "icon": "Settings",
                "permission": "settings.manage",
            },
            {
                "label": "ML models",
                "href": "/ml-models",
                "icon": "BrainCircuit",
                "permission": "ml.access",
            },
            {
                "label": "Audit log",
                "href": "/audit-log",
                "icon": "ScrollText",
                "permission": "audit.access",
            },
            {
                "label": "Support",
                "href": "/support",
                "icon": "LifeBuoy",
                "permission": "support.access",
                "badge": "tickets",
            },
        ],
    },
]

ROLE_HOME = {
    "student": "/dashboard",
    "instructor": "/instructor",
    "teaching_assistant": "/teaching-assistant",
    "coordinator": "/coordinator",
    "department_head": "/department-head",
    "advisor": "/advisor",
    "parent": "/parent",
    "registrar": "/registrar",
    "admin": "/admin",
    "superadmin": "/super-admin",
    "support": "/support",
}


def ui_flags(capabilities: set[str]) -> dict[str, bool]:
    return {
        key: bool(rule.get("always"))
        or bool(capabilities.intersection(rule.get("any", [])))
        for key, rule in UI_PERMISSIONS.items()
    }


def nav_for(role: str, flags: dict[str, bool]) -> list[dict[str, Any]]:
    home = ROLE_HOME.get(role, "/dashboard")
    groups = []
    for group in NAV_TREE:
        items = []
        for item in group["items"]:
            if not flags.get(item["permission"]):
                continue
            entry = {k: v for k, v in item.items() if k != "roleHome"}
            if item.get("roleHome"):
                entry["href"] = home
            items.append(entry)
        if items:
            groups.append({"title": group["title"], "items": items})
    return groups



