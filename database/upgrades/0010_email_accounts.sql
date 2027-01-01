-- People sign in with an email address and a password. A person who creates their own account waits for approval (status 'disabled', approval 'pending') until an owner or manager switches them on.
ALTER TABLE users ADD COLUMN email TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN approval TEXT NOT NULL DEFAULT 'approved';
