CREATE TABLE IF NOT EXISTS study_spaces (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    location TEXT NOT NULL,
    description TEXT NOT NULL,
    study_type TEXT NOT NULL CHECK (study_type IN ('individual','group','both')),
    outlets INTEGER NOT NULL CHECK (outlets IN (0,1)),
    atmosphere TEXT NOT NULL CHECK (atmosphere IN ('quiet','moderate','lively'))
);
CREATE TABLE IF NOT EXISTS status_reports (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES study_spaces(id),
    crowd TEXT NOT NULL CHECK (crowd IN ('low','medium','high')),
    noise TEXT NOT NULL CHECK (noise IN ('quiet','moderate','loud')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_space_time ON status_reports(space_id, created_at DESC);
CREATE TABLE IF NOT EXISTS report_cooldowns (
    space_id INTEGER NOT NULL REFERENCES study_spaces(id),
    source TEXT NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY (space_id, source)
);
CREATE INDEX IF NOT EXISTS idx_cooldowns_expiry ON report_cooldowns(expires_at);
CREATE TABLE IF NOT EXISTS report_signins (
    token_digest TEXT PRIMARY KEY,
    reporter TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_report_signins_expiry ON report_signins(expires_at);
CREATE TABLE IF NOT EXISTS report_login_limits (
    source TEXT PRIMARY KEY,
    attempts INTEGER NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_report_login_limits_expiry ON report_login_limits(expires_at);
CREATE TABLE IF NOT EXISTS catalog_identity (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    dataset TEXT NOT NULL CHECK (dataset IN ('campus', 'sample'))
);
