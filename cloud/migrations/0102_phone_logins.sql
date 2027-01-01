-- Staff sign in on the phone with the same email and password as the program. Wrong tries are counted per person here (a cloud-only table, not shared with the program).
CREATE TABLE phone_logins (user_id TEXT PRIMARY KEY, failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT);
