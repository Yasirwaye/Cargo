# The test server: what exists and how to run it

Address: `https://labuuh-cargo-test.yasirwaye.workers.dev`   Owner dashboard: the same address plus `/admin`
Worker `labuuh-cargo-test` and database `labuuh-cargo-test` on your Cloudflare account (free plan, separate from Laundry POS).

## Secrets (all outside the project, in your home folder, readable only by you)

| File | What it is | If lost |
|---|---|---|
| `~/.labuuh_cargo_owner_token` | The password for the owner dashboard (only its hash is on the server) | Make a new one and set `ADMIN_TOKEN_HASH` again |
| `~/.labuuh_cargo_license_server.key` | Signs every licence | **Every computer would have to be enrolled again** |
| `~/.labuuh_cargo_viewer_secret` | Protects the phone viewer's sessions | Phone viewers sign in again |

**Back them up now:** `python tools/backup_keys.py backup`, then `python tools/backup_keys.py check ~/Desktop/labuuh-cargo-keys.lbckeys`. Keep the passphrase apart from the file.
The files and the deploy config `cloud/wrangler.deploy.jsonc` are never committed to git.

## Using it

1. Open `<address>/admin`, paste the owner token (`cat ~/.labuuh_cargo_owner_token`).
2. Companies and branches, staff accounts, one-time codes, licences (extend / lock / unlock / level / grace), Reset PIN, phone viewers: all on that page.
3. A new computer: install the app, type the address and a one-time code from the dashboard, then sign in with a staff name. A new staff account has no PIN: its first sign-in asks the person to choose one.

## Commands (run in `cloud/`)

    npx wrangler deploy --config wrangler.deploy.jsonc                                    # publish a new version of the Worker
    npx wrangler d1 execute labuuh-cargo-test --remote --config wrangler.deploy.jsonc --file migrations/000N_name.sql -y    # a database change
    npx wrangler tail labuuh-cargo-test --config wrangler.deploy.jsonc --format json      # watch live requests
    npx wrangler d1 export labuuh-cargo-test --remote --config wrangler.deploy.jsonc --output backup.sql     # BACKUP the whole database

Make a database backup regularly (it is not automatic yet) and keep the file private: it holds customers' names and phone numbers.
Restore: create an empty database, `d1 execute ... --file backup.sql`.

## Measured on the real server (2027-01-01)

Fake data in a throw-away company, purged afterwards: a push of 50 changes (customers + shipments, about 350 database statements in one batch) took **6 ms of CPU** and about 0.9 s; other pushes 2 to 5 ms; pulls 1 to 2 ms. The free plan allows 10 ms. Every row was stored correctly.
Run it again any time: `python tools/cloud_measure.py https://labuuh-cargo-test.yasirwaye.workers.dev`.

## Not set up yet

- `SUPPORT_PHONE`: the number shown on the lock screen. Set it in `wrangler.deploy.jsonc` (`vars`) and deploy.
- Your own domain (the `workers.dev` address works but a name you keep is better for the production server).
- Automatic nightly backups of the database.
