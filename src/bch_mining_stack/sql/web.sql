CREATE TABLE admin_identity(id INTEGER PRIMARY KEY CHECK(id=1),username TEXT UNIQUE,password_hash TEXT,credential_epoch INTEGER,created_at INTEGER,updated_at INTEGER);
CREATE TABLE setup_state(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT,setup_request_id TEXT,core_operation_id TEXT,core_revision INTEGER,updated_at INTEGER,pending_web TEXT);
INSERT INTO setup_state VALUES(1,'UNINITIALIZED',NULL,NULL,NULL,0,NULL);
CREATE TABLE setup_codes(code_hash TEXT PRIMARY KEY,expires_at INTEGER,consumed_at INTEGER);
CREATE TABLE admin_sessions(session_hash TEXT PRIMARY KEY,credential_epoch INTEGER,issued_at INTEGER,expires_at INTEGER,last_seen_at INTEGER,csrf TEXT,session_scope TEXT);
CREATE TABLE web_config(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER,public_host TEXT,public_port INTEGER,advertised_stratum_endpoint TEXT,updated_at INTEGER);
INSERT INTO web_config VALUES(1,1,'0.0.0.0',8000,NULL,0);
CREATE TABLE web_operations(operation_id TEXT PRIMARY KEY,request_id TEXT UNIQUE,state TEXT,expected_revision INTEGER,candidate_json TEXT,error_code TEXT,created_at INTEGER,completed_at INTEGER);
CREATE TABLE web_audit(id INTEGER PRIMARY KEY,at INTEGER,action TEXT,result TEXT);
