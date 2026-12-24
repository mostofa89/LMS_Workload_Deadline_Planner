# WorkloadHub design review

## Screenshot set

This folder contains 129 full-page captures: the public sign-in, registration and verification flows, one mobile sign-in view, and the pages exposed in each of the 11 demo roles’ sidebars. The captures cover 37 distinct route paths. `manifest.json` lists each image, role, route and HTTP status; every captured route loaded without an HTTP error.

The app was run locally against a newly created, isolated demo database. The images show seeded demo records and are not production data. Route screenshots use a 1440 × 1000 desktop viewport; `public-login-mobile.png` uses a 390 × 844 viewport.

| Area | Sample |
|---|---|
| Public sign-in | [public-login.png](public-login.png) |
| Registration | [public-register.png](public-register.png) |
| Mobile sign-in | [public-login-mobile.png](public-login-mobile.png) |
| Student dashboard | [student--dashboard.png](student--dashboard.png) |
| Instructor workspace | [instructor--instructor.png](instructor--instructor.png) |
| Coordinator workload | [coordinator--workload.png](coordinator--workload.png) |
| Department overview | [department head dashboard](department_head--department-head.png) |
| Advisor workspace | [advisor--advisor.png](advisor--advisor.png) |
| Guardian view | [parent--parent.png](parent--parent.png) |
| Registrar workspace | [registrar--registrar.png](registrar--registrar.png) |
| System administration | [admin--admin.png](admin--admin.png) |
| Super administration | [superadmin--super-admin.png](superadmin--super-admin.png) |
| Support workspace | [support--support.png](support--support.png) |

The remaining images follow `role--route.png`; examples include `student--planner.png`, `instructor--analytics.png`, `registrar--examinations.png`, and `admin--roles-permissions.png`.

## Design overview

WorkloadHub uses a consistent application shell across role workspaces: a fixed top bar for the institution term, search and account actions, a collapsible left navigation grouped by task, and a pale neutral canvas for page content. Navy anchors the brand and text; teal marks active navigation and primary actions. Cards, fine borders, rounded corners and restrained status colors organize the data without changing the shell between roles.

The public sign-in page uses a split layout. A dark branded panel explains the product and its benefits, while the light panel holds institutional sign-in, SSO choices and the development-only persona shortcuts. Registration follows the same restrained palette and presents the account setup as a focused form flow.

The product’s information architecture is permission based. Each persona gets a different home screen and set of sidebar groups, while common pages such as courses, calendar, messages, notifications and settings use the same visual language. This makes the broad feature set feel like one product rather than separate applications.

Workspaces rely on a repeatable dashboard vocabulary: KPI cards for quick status, charts for trends, tables for detail, and colored badges for workload, risk and state. Student views prioritize deadlines, study time and course progress. Teaching views emphasize assessment and grading operations. Coordinators and department leaders get cross-course workload and analytics. Advisor and guardian views center student progress. Registrar tools focus on exams and terms; administration and support screens expose controls, audit information and system status.

## What works well

- The role-specific menus keep a large feature set navigable and make each account’s responsibilities visible.
- Reused cards, headings, status badges and table treatments provide a clear visual rhythm from screen to screen.
- The student dashboard puts urgent risk, pending work and weekly effort near the top, then provides course and activity detail below.
- The admin dashboard combines platform health, account totals, role distribution and recent activity in one overview.
- Important states are generally named in text as well as indicated by color, which helps users scan tables and badges.

## Areas to refine

- Several dashboards are long and information dense. Keep the first viewport focused on decisions users need to make today, and consider collapsing secondary charts or activity panels behind sections.
- Supporting text and table metadata are quite small in full-page views. Check readability at common laptop widths and browser zoom, especially in dense navigation, labels, and chart axes.
- The shell is shared across many roles, so repeated sidebar links can accumulate. Review the most-used routes for each persona and keep lower-frequency destinations grouped or searchable.
- The mobile capture covers sign-in only. Capture and review the student, instructor and admin shells at phone widths before treating the responsive design as fully assessed.
- Dashboard data includes live dates, semester labels and generated demo events. A stable presentation dataset would make future visual comparisons easier.

## Coverage limits

The set captures the public flows and each role’s sidebar routes. It does not enumerate every record-specific detail URL, dialog state, error state, or interaction state. The desktop screenshots include the Next.js development indicator; it is part of the local development server chrome, not the application shell.
