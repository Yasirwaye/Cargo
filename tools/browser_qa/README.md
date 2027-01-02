# Real-browser checks (optional, not part of check_all)

Needs Playwright once: `cd tools/browser_qa && npm i playwright && npx playwright install webkit chromium` (about 900 MB; delete `~/Library/Caches/ms-playwright` afterwards to get the space back).

    mkdir -p /tmp/labuuh-qa
    BASE=https://YOUR-SERVER PHONE_EMAIL=... PHONE_PASSWORD=... node phone.js          # the phone page in iPhone, iPad and Android engines
    BASE=https://YOUR-SERVER TOKEN_FILE=~/.labuuh_cargo_owner_token MODE=readonly node admin.js       # the owner console, read only
    BASE=http://127.0.0.1:8788 TOKEN=<the test token> MODE=full node admin.js     # against a LOCAL test server (tests/cloud_fixture): creates a client, sets passwords, makes codes

Nothing personal (addresses, passwords) is kept in these files.
