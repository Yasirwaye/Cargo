-- Cloud-only tables and columns (the app never has these). Numbered from 0100 so they can never clash with a shared database upgrade.
ALTER TABLE tenants ADD COLUMN features TEXT NOT NULL DEFAULT '{"viewer":true,"reports":true}';   -- switches the owner can turn off per company
ALTER TABLE tenants ADD COLUMN note TEXT NOT NULL DEFAULT '';

CREATE TABLE releases (                                  -- signed descriptions of installer versions (the installer file itself is hosted elsewhere)
    id TEXT PRIMARY KEY, version TEXT NOT NULL, minimum_version TEXT NOT NULL, token TEXT NOT NULL, published_at TEXT NOT NULL);

CREATE TABLE platform_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);          -- for example minimum_version
