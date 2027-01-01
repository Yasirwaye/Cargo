# Runbook: running the platform (for you, the owner)

All commands run on your Mac in the project folder with the virtual environment active (`cd ~/labuuh_cargo && source .venv/bin/activate`).

## Your secrets (three files in your home folder, never in the repository)

`~/.labuuh_cargo_license_server.key` (signs licences and releases), `~/.labuuh_cargo_owner_token` (opens the dashboard and the tools), `~/.labuuh_cargo_viewer_secret` (keys the phone PINs).
- Back up: `python tools/backup_keys.py backup` then `python tools/backup_keys.py check FILE`. Keep the passphrase on paper. Copy the file to a USB stick or another account. **Without the licence key every computer would have to be enrolled again.**
- Never paste them into chats, emails or this repository.

## Every day / week

| What | How |
|---|---|
| See the state of everything | dashboard `https://YOUR-SERVER/admin` (paste the owner token): computers, last seen, versions, who is unpaid |
| Extend after a payment | dashboard > Company controls > **Extend all** (+30 days) |
| Lock / unlock | dashboard > **Lock all** / **Unlock all**; level A = read-only, B = export only; the phone and every app follow within a minute |
| Reset a forgotten PIN | dashboard > Staff accounts > **Reset PIN** (only with the owner on the phone); the person chooses a new one at next sign-in |
| Switch off a lost or stolen computer | dashboard > Computers > **Switch off** (takes effect within 30 seconds) |
| Watch the free limit | Cloudflare dashboard > Workers > your Worker > Metrics: keep requests under ~60,000/day (the account is shared with Laundry POS; limit 100,000) |

## Backups

| What | Command | How often |
|---|---|---|
| Server database (everything, all companies) | `python tools/d1_backup.py https://YOUR-SERVER` | **nightly** (see `docs/PRODUCTION-SETUP.md` for the schedule), keep the last 30, copy weekly to another place |
| The keys | `python tools/backup_keys.py backup` | after any change |
| Each computer's own data | automatic hourly and daily encrypted backups on the computer; Management > Back up now | automatic |

## Restore drills (do one before go-live and every quarter)

**A. A computer died.** Install the program on the replacement, enrol it with a NEW one-time code (dashboard > Register a new computer) from the same branch: it takes over the identity and downloads everything. If the dead computer had unsent work and its disk is readable: on the dead one, Management > Save unsent changes (file + passphrase); on the replacement, Management > Load unsent changes.
**B. A computer's data is damaged.** Management > **Restore a backup...** (type RESTORE); a safety copy is taken first.
**C. The server database is lost or damaged.**
1. Make a new empty database and apply the migrations in `cloud/migrations` in order (`npx wrangler d1 execute NAME --remote --file cloud/migrations/0001_init.sql -y`, then 0002, 0003 ...).
2. `python tools/d1_restore.py backup.json restore.sql`
3. `cd cloud && npx wrangler d1 execute NAME --remote --file ../restore.sql -y`
4. `npx wrangler deploy --config wrangler.deploy.jsonc`
5. Dashboard > Data export and backup > **Open recovery window (72 h)**.
6. On each computer a manager presses Management > **Re-send all my data to the server**. The server only adds what it lacks and never changes a row it has.
7. Dashboard > **Close recovery window**.
The restore gives the database a new "epoch": every computer notices at its next sync and fetches everything again, so none is left with a history that no longer exists. This drill is automated in `tests/test_recovery.py`.

## Changing the system

| Change | Steps |
|---|---|
| Database change (new table/column) | add `database/upgrades/000N_name.sql` (or a cloud-only file `cloud/migrations/01NN_...sql`), `python tools/build_cloud_schema.py`, run the tests, apply to the server: `npx wrangler d1 execute NAME --remote --file cloud/migrations/000N_name.sql -y`, then `npx wrangler deploy --config wrangler.deploy.jsonc`, then `python tools/cloud_measure.py URL --smoke` |
| New program version | push to GitHub (tests + installer build run); download the installer artifact; put it somewhere public (a GitHub release); `python tools/release.py sign Setup.exe --version X --url URL --notes "..."`; `python tools/release.py publish Setup.exe.release --server URL`; computers see it under Management > Check for updates |
| Force everyone onto a version | `python tools/release.py minimum X --server URL`: older programs stop sending (data safe) until updated. Use only after the new version is published and tested |
| Rotate the owner token | generate a new random token, put its SHA-256 in the Worker secret `ADMIN_TOKEN_HASH` (`npx wrangler secret put ADMIN_TOKEN_HASH`), replace the file, re-run `backup_keys.py` |
| Rotate the viewer secret | changes every viewer PIN hash: all viewers must be re-made; do it only if leaked |
| Rotate the licence key | a new key needs every computer re-enrolled: avoid; protect the key instead |

## Photos and files: how much space

Files live in the server database (`attachment_files`). Each is at most 350 KB (about 120 KB for a typical photo); a company is stopped at 200 MB and a shipment at 10 files. To see the use: `cd cloud && npx wrangler d1 execute NAME --remote --config wrangler.deploy.jsonc --command "SELECT tenant_id, count(*) AS files, sum(length(data))/1000000 AS mb FROM attachment_files GROUP BY tenant_id"`. The server backup (`tools/d1_backup.py`) lists the files but does not carry their bytes; after a restore the computers send the bytes again (recovery window + "Re-send all my data"). The copies on the computers are in each computer's own backups.

## Something is wrong: quick guide

| Symptom | Likely cause / action |
|---|---|
| A computer says "Offline" for long | check its internet; its work is safe; Management > Save unsent changes if the computer is failing |
| "N change(s) refused" in the header | Management shows each reason (a permission, a lock, a duplicate); nothing is silently lost |
| A computer is locked but the company paid | dashboard > Unlock all (and Extend all); the app unlocks at its next check (a minute online) |
| Everything is slow or failing with errors 1015/429 | Cloudflare free limit reached (shared with Laundry POS); see Metrics; wait for the daily reset or move to the paid plan |
| You think a key leaked | rotate the owner token and viewer secret at once; the licence key only if really leaked (see above) |
