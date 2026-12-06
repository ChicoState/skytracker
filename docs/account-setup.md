# Account setup

## Run locally

Copy .env.example to .env on first setup and replace the example credentials.
Run from the repository root.

```bash
docker compose up -d --build
docker compose exec server python manage.py migrate
docker compose exec server python manage.py check
docker compose exec server python manage.py makemigrations --check --dry-run
docker compose exec server python manage.py test accounts
docker compose exec server python manage.py test
```

Visit http://localhost:8000 and choose **Create account**. For local admin access,
run `docker compose exec server python manage.py createsuperuser`.

## Authentication and security

- Email is the case-insensitive login identifier. Users can see their email in
  account settings. Changing it requires a verified delivery workflow, which is
  unavailable in the current deployment.
- **Remember me** uses Django's configured persistent session age, which defaults
  to two weeks. Otherwise the session cookie expires when the browser closes.
- Use **Account → Security → Change password** with the current password and a
  matching new password. Django keeps this session signed in after the change.
  Other sessions become invalid after a password change or recovery.
- Login, signup, recovery, and sensitive current-password checks share one
  PostgreSQL throttling implementation. Each action has a 15-minute window
  allowing up to five attempts per account identifier and 30 per client IP.
  A successful login, recovery, or current-password check returns its reserved
  slot. Signup counts every submission. Account and IP limits apply independently
  across workers. Identifiers are stored as keyed digests and denied attempts skip
  password verification. A full window expires without being extended by a denial.
- Security settings shows the latest 50 actions from the past 90 days. Entries
  contain only the action and timestamp. Run
  `python manage.py clearaccountsecurity` regularly in production to remove
  expired activity and rate-limit rows for inactive accounts.
- The authentication backend path changes with this release. Existing Django
  sessions require one fresh login after deployment.

## Recovery codes

SkyTracker issues ten recovery codes at signup. The codes are shown in the
one response that issues them. Save them in a private location such as a password
manager. SkyTracker stores hashes for the issued codes.

To recover an account, open **Forgot your password?** on the login page and
enter your login email, one unused code, and a new password. Consuming the code
and updating the password succeed together. Entering a wrong, used, or foreign
code gives the same credential error as an unknown email.

**Account → Security** shows the number of codes remaining. If you are still
signed in and know your current password, you can create a new set. This also
works for older accounts with zero codes. A new set invalidates every previous
code. Existing code hashes remain usable until consumed or replaced. Legacy
security-answer records remain attached to the account for compatibility. They
no longer authorize recovery. A user who loses both the password and all recovery
codes has no self-service recovery option.

## Profile, preferences, and privacy

- Profile settings include name, ZIP code, and birth date. ZIP code accepts US
  five-digit ZIP or ZIP+4. Birth date stays required for compatibility and cannot
  be in the future. Timezone uses an IANA identifier such as
  `America/Los_Angeles`.
- System, light, and dark appearance apply to account pages and the sky search.
  The existing email notification preference is stored. Notification delivery
  is unavailable.
- Saved locations accept manual coordinates or a US ZIP lookup through the
  existing geocoder. If lookup is unavailable, enter coordinates manually. A
  default saved location takes priority over the profile ZIP in the event API
  and is selected in the home page's saved-location picker.
- **Account → Privacy** downloads profile data, preferences, locations, events,
  and recent activity as JSON. The export excludes credentials, hashes, and
  session information.
- Permanent deletion requires the current password and explicit confirmation.
  It deletes the profile, saved locations, saved events, recovery credentials,
  and account activity, then signs the user out.

## Production configuration

Set `DJANGO_DEBUG=false`, explicit `DJANGO_ALLOWED_HOSTS`, and a long,
deployment-specific `DJANGO_SECRET_KEY`. Serve the app over HTTPS and set
`DJANGO_HTTPS=true` to redirect HTTP and require secure session and CSRF cookies.
After verifying HTTPS, set `DJANGO_HSTS_SECONDS` to the deployment's chosen
policy. Docker's local HTTP defaults need no production flags.

Set `DJANGO_HSTS_INCLUDE_SUBDOMAINS=true` only when every subdomain uses HTTPS.
Set `DJANGO_HSTS_PRELOAD=true` only if the domain is ready for browser preload.

Only set `DJANGO_TRUST_PROXY_HTTPS=true` behind a trusted TLS-terminating proxy
that overwrites `X-Forwarded-Proto` and is the only path to the application.
Set `DJANGO_TRUSTED_PROXY_IPS` to the proxy addresses that Django sees as its
direct peers and configure those proxies to overwrite `X-Real-IP` from the
actual client connection. Otherwise SkyTracker uses the direct peer IP.

Run `python manage.py check --deploy` with production settings, collect static
files for the production web server, and schedule Django's `clearsessions` and
`clearaccountsecurity` commands. PostgreSQL is required. There are no new
third-party Python dependencies.

TOTP and per-device session management require protected secret storage and a
maintainable way to associate sessions with users. They are deferred along with
passkeys, OAuth, and email-based security features.
