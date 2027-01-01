# Production setup (needs your Cloudflare account and a domain)

The test server (`labuuh-cargo-test.*.workers.dev`) is for trying things. Before the trial, make a **separate production Worker and database**, on your own domain, so a test can never touch real data.

## 0. The plan agreed: free address now, own domain and paid plan after the first one or two clients
- **Now:** production runs on its own free `workers.dev` address (for example `https://labuuh-cargo-prod.YOUR-NAME.workers.dev`), on the free plan. Skip the "custom domain" parts below (the `routes` line in the config and step 6b).
- **After the first one or two paying clients:** (1) add your own domain to the SAME Worker (Workers > your Worker > Settings > Domains and routes > Add custom domain): the `workers.dev` address keeps working at the same time, so **no computer needs to be enrolled again**; (2) switch the Worker to the Workers Paid plan ($5/month, about KES 650): 10 million requests a month, no daily request cap, 30 seconds of CPU instead of 10 ms, and D1 on higher limits; (3) only when you are ready, rebuild the installer with the new address as its default (`config.py`, or the `LBC_SERVER` setting) and publish it as a normal update; computers keep using the address they were enrolled with until then. Keep the `workers.dev` address switched on for at least a month after moving.
- **Photos and files:** they are stored inside the database (each one shrunk to at most 350 KB). The free database is 500 MB and the app stops accepting more attachments for a company at 200 MB: that is roughly 1,000 to 2,000 photos. If a company approaches it (`docs/RUNBOOK.md` says how to look), that is the moment for the paid plan or for moving files to R2 storage.

## 1. Decisions you need to make
- The name of the production database (for example `labuuh-cargo-prod`).
- Later (see above): the domain or sub-domain (for example `cargo.yourdomain.com`), which must be on Cloudflare (DNS).
- Where the nightly database backup goes (a folder on your Mac that is itself backed up, plus a weekly copy elsewhere).

## 2. Create it (about 20 minutes)
1. `cd cloud && npx wrangler login` (once).
2. `npx wrangler d1 create labuuh-cargo-prod` (choose the region closest to Nairobi you are offered). Note the database id.
3. Copy `cloud/wrangler.production.example.jsonc` to `cloud/wrangler.deploy.prod.jsonc` (this file is ignored by git), put the id and your domain in it.
4. Apply every migration in order: `for f in migrations/*.sql; do npx wrangler d1 execute labuuh-cargo-prod --remote --config wrangler.deploy.prod.jsonc --file $f -y; done`
5. Secrets (new values for production, never the test ones): 
   - `npx wrangler secret put LICENSE_KEY --config wrangler.deploy.prod.jsonc` (your licence signing key: the SAME key as the test server is simplest, because it lets you reuse `tools/release.py` and the public key inside the program; use a different key only if you also rebuild the program with its public key)
   - `npx wrangler secret put VIEWER_SECRET ...` (a new random string)
   - `npx wrangler secret put ADMIN_TOKEN_HASH ...` (the SHA-256 of a NEW random owner token). Save the token itself in a separate file, for example `~/.labuuh_cargo_owner_token_prod` (mode 600), and tell the tools to use it with `export LBC_OWNER_TOKEN_FILE=~/.labuuh_cargo_owner_token_prod` (`release.py`, `d1_backup.py`, `setup_company.py` and `cloud_measure.py` all honour it). Back the file up with your other keys.
6. `npx wrangler deploy --config wrangler.deploy.prod.jsonc` (it prints the free `workers.dev` address). Later, when you have your own domain, add it as a custom domain of this same Worker (Workers > your Worker > Settings > Domains and routes).
7. `python tools/cloud_measure.py https://YOUR-PROD-ADDRESS --smoke` (makes and deletes a throw-away company) must print only PASS.
8. Set `LBC_SERVER` for the program build (`config.py` default server) to the production address (the free `workers.dev` one for now); rebuild the installer.

## 3. Nightly off-site backup
On your Mac (or any always-on computer), a scheduled job that runs `python tools/d1_backup.py https://YOUR-PROD-ADDRESS ~/labuuh-backups/prod-$(date +%F).json` and deletes files older than 30 days. With cron: `crontab -e` and add
`30 1 * * * cd ~/labuuh_cargo && .venv/bin/python tools/d1_backup.py https://YOUR-PROD-ADDRESS ~/labuuh-backups/prod-$(date +\%F).json >> ~/labuuh-backups/log.txt 2>&1`
(The Mac must be awake then; on macOS you can also use a launchd job.) Test it once by hand and do the restore drill from `docs/RUNBOOK.md` with one of these files. The files contain real company data: keep the folder on an encrypted disk.

## 4. Watching the limits
Free plan: 100,000 Worker requests a day for the WHOLE account (shared with Laundry POS), D1 5 million reads and 100,000 writes a day, 500 MB per database. A branch with 3 computers syncing once a minute uses about 13,000 requests a day; downloading photos adds a few. In the Cloudflare dashboard open Workers > your Worker > Metrics and check once a week. **Upgrade to the paid plan ($5/month) when the first one or two clients are paying, and at once if the account gets near 60,000 requests a day**, rather than risk locking Laundry POS out.

## 5. Before the first real company
Run `tools/setup_company.py` against production (first with `--dry-run`), install following `docs/INSTALLATION-GUIDE.md`, and run the restore drill once.
