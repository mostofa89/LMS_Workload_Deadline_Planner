# DeadlineX authentication patch

Keep invitations and mail credentials off the frontend and out of version control.

## Isolated demo on your computer

Use a clean checkout without .env files, the project's backend Python dependencies and frontend npm dependencies. Do not use a terminal with production credentials. In backend run `python -m scripts.local_role_demo`. Paste the eleven-role JSON as one line at the hidden prompt. This imports one-use demo invitations into a temporary SQLite database. Blank input generates internal keys for role-button testing only. Restarting discards the accounts and resets demo invitations.

In frontend run `BACKEND_ORIGIN=http://127.0.0.1:8080 npm run dev -- --hostname 127.0.0.1`. Open http://localhost:3000/login. Each sample role has a button, including Parent. Use the student institution printed at startup for key-based student signup. Staff select the role matching the key. Parent signup requires a guardian invitation. Use invented addresses only. Email is simulated in the local terminal.

## Production

Keep ENV=production, DEMO_MODE=false, COOKIE_SECURE=true and REQUIRE_EMAIL_VERIFICATION=true. Keep the current database and TOKEN_PEPPER. Do not import demo keys, use the development launcher, or rerun bootstrap in production.

Set BREVO_API_KEY and EMAIL_FROM (a verified sender address) privately on the backend. A configured Brevo key takes precedence over Resend. Set PUBLIC_APP_URL to https://deadlinex-frontend.onrender.com and BACKEND_ORIGIN on the frontend to https://deadlinex-backend.onrender.com. Use a controlled recipient to verify delivery, email confirmation, sign-in, password reset and MFA. A successful provider submission does not prove inbox delivery.

For a one-time deployment import, PRIVATE_SIGNUP_BATCH accepts a JSON object with institution_id and keys (a map of all eleven signup roles to fresh private invitation strings). Clear this backend variable after successful provisioning. Replaying it skips existing digests including revoked keys. Use the authorized role manager to issue private invitations with a limit of one per person. Check role, institution and expiry. Do not replace active invitations without approval. Test mismatched role rejection, successful redemption, denial on reuse, and a protected URL from a signed-out browser. Confirm production demo mode returns disabled with no roles.
