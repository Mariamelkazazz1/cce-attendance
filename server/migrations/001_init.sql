-- C.C.E schema v1 (SQLite). Applied once by server/db.py; later changes go in 002_*.sql, 003_*.sql ...
CREATE TABLE departments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);

CREATE TABLE job_titles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

-- A shift ending at or before its start time is an overnight shift (ends next calendar day).
CREATE TABLE shifts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  start_time TEXT NOT NULL,
  end_time TEXT NOT NULL,
  grace_minutes INTEGER NOT NULL DEFAULT 15,
  early_departure_minutes INTEGER NOT NULL DEFAULT 15,   -- leaving earlier than end - this = early departure
  overtime_enabled INTEGER NOT NULL DEFAULT 1,
  overtime_after_minutes INTEGER NOT NULL DEFAULT 30,    -- minutes after end before overtime counts
  workdays TEXT NOT NULL DEFAULT '6,0,1,2,3',            -- Python weekday numbers: Mon=0 ... Sun=6
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  employee_code TEXT NOT NULL UNIQUE,
  username TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  email TEXT,
  phone TEXT,
  role TEXT NOT NULL CHECK (role IN ('employee','manager','admin')),
  department_id INTEGER REFERENCES departments(id),
  job_title TEXT,
  manager_id INTEGER REFERENCES users(id),               -- assigned manager (employees)
  permissions TEXT NOT NULL DEFAULT '[]',                -- JSON list of granted permissions (managers)
  scope_all INTEGER NOT NULL DEFAULT 0,                  -- manager explicitly authorised for every employee
  password_hash TEXT NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 1,
  active INTEGER NOT NULL DEFAULT 1,
  failed_logins INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX ux_users_email ON users(lower(email)) WHERE email IS NOT NULL;
CREATE INDEX ix_users_manager ON users(manager_id);
CREATE INDEX ix_users_dept ON users(department_id);

CREATE TABLE employee_shifts   (user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, shift_id INTEGER NOT NULL REFERENCES shifts(id), PRIMARY KEY (user_id, shift_id));
CREATE TABLE department_shifts (department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE, shift_id INTEGER NOT NULL REFERENCES shifts(id), PRIMARY KEY (department_id, shift_id));
CREATE TABLE manager_departments (manager_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, department_id INTEGER NOT NULL REFERENCES departments(id) ON DELETE CASCADE, PRIMARY KEY (manager_id, department_id));

CREATE TABLE user_photos (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  mime TEXT NOT NULL, data BLOB NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  portal TEXT NOT NULL,
  remember INTEGER NOT NULL DEFAULT 0,
  csrf TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  ip TEXT, user_agent TEXT
);
CREATE INDEX ix_sessions_user ON sessions(user_id);

CREATE TABLE password_resets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL, used_at TEXT,
  created_by INTEGER REFERENCES users(id), channel TEXT NOT NULL DEFAULT 'EMAIL',
  created_at TEXT NOT NULL, ip TEXT
);

CREATE TABLE biometric_consents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  policy_version TEXT NOT NULL,
  granted_at TEXT NOT NULL,
  withdrawn_at TEXT,
  method TEXT NOT NULL DEFAULT 'SELF',
  recorded_by INTEGER REFERENCES users(id),
  ip TEXT
);

CREATE TABLE face_templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  pose TEXT NOT NULL,
  engine TEXT NOT NULL,
  nonce BLOB NOT NULL,
  ciphertext BLOB NOT NULL,                              -- AES-256-GCM
  created_at TEXT NOT NULL
);
CREATE INDEX ix_templates_user ON face_templates(user_id);

-- Authorised attendance computers. The secret is shown once and stored only as a SHA-256 hash.
CREATE TABLE devices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  device_code TEXT NOT NULL UNIQUE,
  secret_hash TEXT NOT NULL,
  location TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  revoked_at TEXT,
  last_seen_at TEXT, last_ip TEXT,
  camera_config TEXT NOT NULL DEFAULT '{}',              -- {"device_id": "...", "width": 1280, "height": 720}
  cameras_json TEXT NOT NULL DEFAULT '[]',               -- cameras reported by the station itself
  camera_ok INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL
);

CREATE TABLE company_networks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  cidr TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE attendance (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  shift_id INTEGER NOT NULL DEFAULT 0,                   -- 0 = scan outside any assigned shift
  work_date TEXT NOT NULL,                               -- local company date the shift STARTED
  check_in_at TEXT, check_out_at TEXT,                   -- UTC, server generated
  check_in_method TEXT, check_out_method TEXT,           -- FACE / MANUAL
  check_in_score REAL, check_out_score REAL,
  check_in_device_id INTEGER REFERENCES devices(id),
  check_out_device_id INTEGER REFERENCES devices(id),
  status TEXT NOT NULL,                                  -- PRESENT / LATE / ABSENT / ON_LEAVE
  late_minutes INTEGER NOT NULL DEFAULT 0,
  early_leave_minutes INTEGER NOT NULL DEFAULT 0,
  worked_minutes INTEGER NOT NULL DEFAULT 0,
  overtime_minutes INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE (user_id, shift_id, work_date)
);
CREATE INDEX ix_att_date ON attendance(work_date);
CREATE INDEX ix_att_user ON attendance(user_id, work_date);

CREATE TABLE attendance_corrections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  attendance_id INTEGER NOT NULL REFERENCES attendance(id),
  corrected_by INTEGER NOT NULL REFERENCES users(id),
  request_id INTEGER,
  reason TEXT NOT NULL,
  original_json TEXT NOT NULL,
  new_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE correction_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  attendance_id INTEGER REFERENCES attendance(id),
  shift_id INTEGER NOT NULL DEFAULT 0,
  work_date TEXT NOT NULL,
  requested_json TEXT NOT NULL,                          -- {"check_in":"HH:MM","check_out":"HH:MM","status":"PRESENT"}
  reason TEXT NOT NULL,
  evidence_name TEXT, evidence_mime TEXT, evidence_data BLOB,
  original_json TEXT,                                    -- snapshot of the attendance record when requested
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
  final_json TEXT,                                       -- what was actually approved
  decided_by INTEGER REFERENCES users(id), decided_at TEXT, decision_note TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_corr_status ON correction_requests(status);

CREATE TABLE leave_types (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  paid INTEGER NOT NULL DEFAULT 1,
  annual_days REAL,                                      -- NULL = no balance limit
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE leave_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  leave_type_id INTEGER NOT NULL REFERENCES leave_types(id),
  start_date TEXT NOT NULL, end_date TEXT NOT NULL,
  days REAL NOT NULL,
  reason TEXT NOT NULL,
  doc_name TEXT, doc_mime TEXT, doc_data BLOB,
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
  decided_by INTEGER REFERENCES users(id), decided_at TEXT, decision_note TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_leave_user ON leave_requests(user_id, status);

CREATE TABLE notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  subject_user_id INTEGER REFERENCES users(id),
  attendance_id INTEGER REFERENCES attendance(id),
  ref_type TEXT, ref_id INTEGER,                         -- e.g. leave_request / correction_request
  title TEXT NOT NULL,
  body_json TEXT NOT NULL,
  read_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_notif_recipient ON notifications(recipient_id, read_at);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_by INTEGER REFERENCES users(id), updated_at TEXT NOT NULL);

CREATE TABLE user_prefs (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  sound_enabled INTEGER NOT NULL DEFAULT 1,
  email_enabled INTEGER NOT NULL DEFAULT 0,
  notify_checkin INTEGER NOT NULL DEFAULT 1,
  notify_checkout INTEGER NOT NULL DEFAULT 1,
  notify_late INTEGER NOT NULL DEFAULT 1,
  notify_failed INTEGER NOT NULL DEFAULT 1,
  notify_requests INTEGER NOT NULL DEFAULT 1
);

-- Liveness challenge for supervised enrolment (bound to the employee being enrolled)
CREATE TABLE liveness_challenges (
  id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  purpose TEXT NOT NULL,
  steps_json TEXT NOT NULL,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT
);

-- Liveness challenge for attendance stations (not bound to anyone: the face identifies the employee)
CREATE TABLE station_challenges (
  id TEXT PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES devices(id),
  steps_json TEXT NOT NULL,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT
);

-- One row per station recognition attempt: feeds the performance monitoring screen
CREATE TABLE recognition_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER REFERENCES devices(id),
  outcome TEXT NOT NULL,                                 -- SUCCESS / NOT_RECOGNIZED / LIVENESS_FAILED / SPOOF / NO_FACE / REJECTED / ERROR
  reason TEXT,
  user_id INTEGER REFERENCES users(id),
  score REAL, second_score REAL,
  duration_ms INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_recog_created ON recognition_events(created_at);

CREATE TABLE audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id INTEGER REFERENCES users(id),
  action TEXT NOT NULL,
  target_type TEXT, target_id TEXT,
  detail_json TEXT, ip TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_audit_created ON audit_logs(created_at);

CREATE TABLE security_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id),
  device_id INTEGER REFERENCES devices(id),
  detail_json TEXT, ip TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX ix_sec_created ON security_events(created_at);
