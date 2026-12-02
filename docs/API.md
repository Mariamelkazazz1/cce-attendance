# C.C.E Attendance - HTTP API

All endpoints are JSON under `/api`. Authentication is an opaque session cookie (`cce_session`); state-changing requests need the CSRF header returned by `/api/me` (`X-CSRF-Token`). Attendance scan endpoints (`/api/station/*`) additionally require the device credential cookie `cce_device` issued by the activation code and send `X-Station: 1`. Errors are `{"error": {"code": "...", "message": "..."}}`.

Roles: `employee`, `manager` (scoped to assigned employees/departments and granted permissions), `admin` (super admin). Role/permission checks are enforced on the server for every endpoint.

| Path | Methods | Summary |
|---|---|---|
| `/api/admin/audit` | GET |  |
| `/api/admin/backups` | GET |  |
| `/api/admin/backups` | POST |  |
| `/api/admin/backups/<name>` | DELETE |  |
| `/api/admin/backups/<name>` | GET |  |
| `/api/admin/devices` | GET |  |
| `/api/admin/devices` | POST |  |
| `/api/admin/devices/<int:did>` | PUT |  |
| `/api/admin/devices/<int:did>/activity` | GET |  |
| `/api/admin/devices/<int:did>/revoke` | POST |  |
| `/api/admin/devices/<int:did>/rotate` | POST |  |
| `/api/admin/networks` | GET |  |
| `/api/admin/networks` | POST |  |
| `/api/admin/networks/<int:nid>` | DELETE |  |
| `/api/admin/networks/<int:nid>` | PUT |  |
| `/api/admin/overview` | GET |  |
| `/api/admin/recognition` | GET |  |
| `/api/admin/retention/run` | POST |  |
| `/api/admin/security-events` | GET |  |
| `/api/admin/settings` | GET |  |
| `/api/admin/settings` | PUT |  |
| `/api/admin/users` | GET |  |
| `/api/attendance` | GET |  |
| `/api/attendance/<int:aid>/history` | GET |  |
| `/api/attendance/correct` | POST | Direct correction by an authorised manager. Always needs a reason; the original is preserved in attendance_corrections. |
| `/api/change-password` | POST |  |
| `/api/correction-requests` | GET |  |
| `/api/correction-requests/<int:rid>/decide` | POST |  |
| `/api/correction-requests/<int:rid>/evidence` | GET |  |
| `/api/dashboard` | GET |  |
| `/api/departments` | GET |  |
| `/api/departments` | POST |  |
| `/api/departments/<int:did>` | DELETE |  |
| `/api/departments/<int:did>` | PUT |  |
| `/api/employees` | GET |  |
| `/api/employees` | POST |  |
| `/api/employees/<int:uid>` | GET |  |
| `/api/employees/<int:uid>` | PUT |  |
| `/api/employees/<int:uid>/consent` | POST | Written/in-person consent recorded by the person doing the enrolment. |
| `/api/employees/<int:uid>/enroll` | POST |  |
| `/api/employees/<int:uid>/enroll/challenge` | POST |  |
| `/api/employees/<int:uid>/face` | DELETE |  |
| `/api/employees/<int:uid>/photo` | PUT |  |
| `/api/employees/<int:uid>/shifts` | PUT |  |
| `/api/face/analyze` | POST |  |
| `/api/health` | GET | Public readiness probe used by the splash screen: server, database, face engine (boolean only). |
| `/api/job-titles` | GET |  |
| `/api/job-titles` | POST |  |
| `/api/job-titles/<int:jid>` | PUT |  |
| `/api/leave-requests` | GET |  |
| `/api/leave-requests/<int:rid>/decide` | POST |  |
| `/api/leave-requests/<int:rid>/document` | GET |  |
| `/api/leave-types` | GET |  |
| `/api/leave-types` | POST |  |
| `/api/leave-types/<int:tid>` | PUT |  |
| `/api/login` | POST |  |
| `/api/logout` | POST |  |
| `/api/managers` | GET |  |
| `/api/managers` | POST |  |
| `/api/managers/<int:uid>` | PUT |  |
| `/api/me` | GET |  |
| `/api/me/consent` | POST |  |
| `/api/me/photo` | PUT |  |
| `/api/me/prefs` | GET |  |
| `/api/me/prefs` | PUT |  |
| `/api/me/profile` | PUT |  |
| `/api/me/sessions` | GET |  |
| `/api/me/sessions/revoke-others` | POST |  |
| `/api/my/corrections` | GET |  |
| `/api/my/corrections` | POST |  |
| `/api/my/corrections/<int:rid>/cancel` | POST |  |
| `/api/my/history` | GET |  |
| `/api/my/leave` | GET |  |
| `/api/my/leave` | POST |  |
| `/api/my/leave/<int:rid>/cancel` | POST |  |
| `/api/my/overview` | GET |  |
| `/api/my/today` | GET |  |
| `/api/notifications` | GET |  |
| `/api/notifications/read` | POST |  |
| `/api/notifications/stream` | GET |  |
| `/api/password/forgot` | POST | Always answers the same way, so it cannot be used to discover which accounts exist. |
| `/api/password/reset` | POST |  |
| `/api/password/reset-check` | GET |  |
| `/api/reports/<rtype>` | GET |  |
| `/api/reports/types` | GET |  |
| `/api/shifts` | GET |  |
| `/api/shifts` | POST |  |
| `/api/shifts/<int:sid>` | DELETE |  |
| `/api/shifts/<int:sid>` | PUT |  |
| `/api/station/activate` | POST | One-time setup on the company computer: the administrator's activation code is exchanged for a device cookie. |
| `/api/station/analyze` | POST |  |
| `/api/station/challenge` | POST |  |
| `/api/station/config` | GET | Tells the page whether this browser is an authorised station (without leaking why not). |
| `/api/station/deactivate` | POST |  |
| `/api/station/heartbeat` | POST |  |
| `/api/station/scan` | POST | Identify who is in front of the camera (1:N) after the liveness challenge, then record attendance on the server clock. |
| `/api/users/<int:uid>/photo` | GET |  |
| `/api/users/<int:uid>/reset-link` | POST | For staff without a working inbox: generate a one-time link to hand over in person. |
| `/api/users/<int:uid>/reset-password` | POST |  |
