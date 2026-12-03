-- 0002: 新增审计日志表（幂等可重放）。
-- 记录 annotation / relation 的 create / update / delete / restore 的 before / after 快照。
CREATE TABLE IF NOT EXISTS audit_log (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id   TEXT NOT NULL,
  action      TEXT NOT NULL,
  before      TEXT,
  after       TEXT,
  actor       TEXT NOT NULL DEFAULT 'local'
);
CREATE INDEX IF NOT EXISTS idx_audit_log_entity ON audit_log(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_audit_log_ts ON audit_log(ts);
