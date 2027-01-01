-- When a computer's licence was locked by hand: work created before that moment is still accepted afterwards (it was authorised when it was made).
ALTER TABLE licenses ADD COLUMN locked_at TEXT;
