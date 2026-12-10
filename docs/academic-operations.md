# Institutional Academic Operations

The `academic_operations` app provides tenant-scoped timetable and attendance workflows using the existing institution, academic session, period, class, subject, enrolment, teacher-assignment, and membership records.

## Access and roles

Every request requires an authenticated user and a validated active institution context (`X-Institution-ID` or `?institution=`). The backend verifies active memberships, role scope, and the institution capability; client-side navigation is only a usability layer. A requested plan does not grant access. Managed Examination remains a separate workspace and does not receive timetable or attendance capabilities.

- Institution and platform administrators can create and update timetables and scheduled lessons, and review institution-wide attendance.
- Teachers can read schedules for assigned classes and are the only institution role that can record attendance; the class, session, and period must match an active teaching assignment.
- Attendance history and operations summaries are scoped to the selected institution and to the caller's assigned classes and academic session where applicable. Students and accounts without an active staff membership cannot read these endpoints.
- Administrators have read-only attendance oversight. No administrator correction or delegation endpoint is implemented; teacher saves are recorded in the existing audit log.
- Administrator attendance overview filters by academic session, date, class, teacher assignment, and subject assignment. Teacher/subject filters identify classes with the selected active assignment; attendance records themselves remain class-and-date records and are not attributed to an individual lesson or subject.

## API

All endpoints are mounted under `/api/v1/academic-operations/`.

- `GET /options/?module=timetable|attendance&session=<id>` returns the active academic choices visible to the caller.
- `GET|POST|PATCH /timetables/` manages class timetables.
- `GET|POST|PATCH /slots/` manages scheduled lessons. Edit an active lesson with `PATCH`; cancel a lesson with `PATCH` and `{"status":"cancelled"}`.
- `GET /attendance/register/?group=<id>&session=<id>&period=<id>&date=YYYY-MM-DD` reads a class register.
- `POST /attendance/register/` saves the supplied learner statuses for a class/date. Only submitted rows are changed; omitted learners remain unrecorded.
- `GET /attendance/history/?group=<id>&page=<number>` reads paginated attendance history.
- `GET /attendance/overview/?session=<id>&date=YYYY-MM-DD&group=<id>&teacher=<membership-id>&subject=<id>` returns read-only class completion and absence summaries for administrators.
- `GET /dashboard/` returns role-scoped operational counts, today's lessons and attendance, and upcoming scheduled assessments.

Timetable weekdays use Monday `0` through Sunday `6`. Lessons must have valid time ranges, active teacher assignments, and no overlapping teacher, class, or room bookings across overlapping academic dates. Attendance statuses are `present`, `late`, `absent`, and `excused`; unrecorded learners are counted separately, and the attendance rate is based on present plus late over present, late, and absent.

## Record lifecycle

Timetables may be renamed or deactivated/reactivated; scheduled lessons may be edited or cancelled. These records are retained for academic history and do not expose permanent-delete endpoints. Attendance is also retained: teachers correct a register by saving updated statuses, while administrators have read-only oversight. Attendance saves continue to append the existing audit event. The UI explains these retention rules rather than presenting a non-functional Delete action.

## Local database

Apply the app migrations with the repository's normal Django migration workflow. `python manage.py makemigrations --check --dry-run --settings=institutions.test_settings` should report no model changes after migrations are current.
