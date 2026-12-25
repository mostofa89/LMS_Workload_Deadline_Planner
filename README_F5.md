# F5 implementation: Assessment and Deadline Creation

This patch is based on the Joy branch snapshot (`24fd1b00f07d246f00669ca666c88dbfac48c30`) and is intended to be overlaid onto the user's `feature/fahim` branch, which already contains the Joy merge.

## Included scope

- Minimal F4 foundation required by F5: Course, Section, Enrollment.
- F5 Assessment model and CRUD API.
- Pydantic validation for assignment, quiz, and exam data.
- Institution boundary checks, role checks, instructor assignment checks, enrollment checks for students, and audit events.
- Alembic migration `c3d4e5f6a7b8` after current head `b2c3d4e5f6a7`.

## Apply

Extract this archive into the repository root and allow files to merge/overwrite only the listed files. Do not replace `docker-compose.yml` or `dockerfile`; this patch does not include them.

## Migration and run (PowerShell)

```powershell
docker compose run --rm api alembic upgrade head
docker compose up -d api
Invoke-RestMethod http://localhost:8080/api/health
```

## API endpoints

All endpoints require the existing Bearer access token.

- `POST /api/v1/academics/courses` — create a course (authorized staff)
- `GET /api/v1/academics/courses` — list active institution courses
- `POST /api/v1/academics/courses/{course_id}/sections` — create a section
- `POST /api/v1/academics/sections/{section_id}/enrollments` — enroll a student
- `POST /api/v1/academics/sections/{section_id}/assessments` — create assignment/quiz/exam
- `GET /api/v1/academics/sections/{section_id}/assessments` — list assessments (students see published items only and must be enrolled)
- `PATCH /api/v1/academics/assessments/{assessment_id}` — update an assessment
- `DELETE /api/v1/academics/assessments/{assessment_id}` — delete an assessment

## Assessment request example

```json
{
  "title": "Data Structures Assignment 1",
  "description": "Implement a linked list and document the complexity.",
  "assessment_type": "assignment",
  "available_from": "2026-12-20T08:00:00+06:00",
  "available_until": "2026-12-27T23:59:00+06:00",
  "due_at": "2026-12-28T23:59:00+06:00",
  "submission_instructions": "Upload a PDF report and source code archive.",
  "max_score": 100,
  "estimated_effort_hours": 5,
  "status": "published"
}
```

## Notes

- The SRS calls out an Exam Controller actor; the current Joy RBAC catalog does not define an `exam_controller` role. This first pass maps that authority to the existing `registrar` role rather than silently inventing a new role.
- This patch is the first implementation increment, not a claim that all six assigned features are complete.
- Run the migration and endpoint tests on the user's Docker-backed local environment before committing. The temporary build environment used to prepare this patch does not have the project's Python dependencies installed, so an application import/integration test could not be completed here.
