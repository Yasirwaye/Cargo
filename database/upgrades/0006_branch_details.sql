-- Company and branch details printed on receipts, invoices and notes. Managed by the owner or a manager, shared by every computer of the branch.
ALTER TABLE branches ADD COLUMN display_name TEXT NOT NULL DEFAULT '';
ALTER TABLE branches ADD COLUMN address TEXT NOT NULL DEFAULT '';
ALTER TABLE branches ADD COLUMN phone TEXT NOT NULL DEFAULT '';
ALTER TABLE branches ADD COLUMN email TEXT NOT NULL DEFAULT '';
ALTER TABLE branches ADD COLUMN footer_text TEXT NOT NULL DEFAULT '';
