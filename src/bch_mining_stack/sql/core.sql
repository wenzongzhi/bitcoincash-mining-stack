CREATE TABLE config_revisions(revision INTEGER PRIMARY KEY,status TEXT NOT NULL CHECK(status IN ('PENDING','COMMITTED','SUPERSEDED','FAILED')),config_json TEXT,created_at INTEGER,committed_at INTEGER);
CREATE TABLE engine_state(id INTEGER PRIMARY KEY CHECK(id=1),active_revision INTEGER REFERENCES config_revisions,desired_running INTEGER CHECK(desired_running IN (0,1)),updated_at INTEGER);
INSERT INTO engine_state VALUES(1,NULL,1,0);
CREATE TABLE operations(operation_id TEXT PRIMARY KEY,request_id TEXT UNIQUE,kind TEXT,state TEXT,from_revision INTEGER,candidate_revision INTEGER,request_fingerprint TEXT,created_at INTEGER,started_at INTEGER,completed_at INTEGER,error_code TEXT,active_revision INTEGER);
CREATE INDEX op_state ON operations(state,created_at);
CREATE TABLE core_audit(id INTEGER PRIMARY KEY,at INTEGER,action TEXT,operation_id TEXT,result TEXT);
