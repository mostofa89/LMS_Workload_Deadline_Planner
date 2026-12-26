# Google and Apple sign-in, and Google Calendar sync

WorkloadHub can sign people in (and sign them up) with Google or Apple, and can push a student's
deadlines to their real Google Calendar. All three are **off until you add credentials**: without
them the Google and Apple buttons show "Not set up" and Google Calendar stays simulated.

> **Verification status.** The flows are covered by automated tests that stand in for Google and
> Apple (`backend/tests/test_oauth.py`), and the browser wiring was checked up to the providers'
> boundary. They have **not** been run against the live providers with real credentials yet. After
> adding your keys, do the "Check it works" steps below once before relying on them.

## How it behaves

- **Sign in.** An existing account is matched by the provider's verified email and signed in. The
  same two-step verification rules apply as for a password sign-in.
- **Sign up.** A person with no account is sent to the sign-up form with their email fixed and no
  password to choose. They still enter their **signup key** (students, staff) or **guardian code**
  (parents). Google or Apple only replaces the password and the email confirmation.
- **Google Calendar.** Students connect from *Settings → Calendar Integrations*. WorkloadHub creates
  a separate calendar named "WorkloadHub deadlines" in their Google account and keeps their deadlines
  and study blocks in it. It asks only for the `calendar.app.created` permission, so it cannot read
  or change their other calendars. Only an encrypted refresh token is stored.

In the steps below, `APP_URL` is the address people open in the browser: `LMS_PUBLIC_APP_URL`, for
example `http://localhost:3001` in development or `https://workloadhub.example.edu` in production.

## Google (sign-in and calendar use the same keys)

1. Open <https://console.cloud.google.com/>, create a project (or pick one).
2. **APIs & Services → Library**: enable **Google Calendar API** (needed only for calendar sync).
3. **APIs & Services → OAuth consent screen**: choose *External* (or *Internal* for a Google
   Workspace school), fill in the app name and support email. Add these scopes:
   `openid`, `email`, `profile`, and `https://www.googleapis.com/auth/calendar.app.created`.
   While the app is in *Testing*, add the Google accounts that may use it under *Test users*.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**, type **Web application**.
   Under **Authorized redirect URIs** add both (exactly, no trailing slash):
   - `APP_URL/sso/callback/google` (sign-in)
   - `APP_URL/settings/calendar-callback` (calendar)
5. Copy the client ID and secret into the backend's environment (`.env`, never into source control):

   ```
   LMS_GOOGLE_CLIENT_ID=1234567890-abc.apps.googleusercontent.com
   LMS_GOOGLE_CLIENT_SECRET=GOCSPX-...
   ```

6. Restart the backend.

**Check it works**

- The login page shows an enabled **Continue with Google** button. Sign in with a Google account
  whose email matches an existing WorkloadHub account: you should land on your dashboard.
- Sign in with a Google account that has no WorkloadHub account: you should reach the sign-up form
  with the email fixed, and creating the account should need a signup key.
- As a student, open *Settings → Calendar Integrations → Connect* for Google Calendar. After
  approving, a "WorkloadHub deadlines" calendar should appear in Google Calendar with your deadlines.

Common errors: `redirect_uri_mismatch` means a redirect URI in step 4 doesn't match `APP_URL`
exactly; `access_denied` in Testing mode means the account isn't listed as a test user.

## Apple

Apple requires a paid Apple Developer account and **only redirects to HTTPS domains** (no
`localhost`), so this can only be checked on a deployed site or through an HTTPS tunnel.

1. At <https://developer.apple.com/account/resources/identifiers>, create an **App ID** with the
   *Sign in with Apple* capability (if you don't have one).
2. Create a **Services ID** (this is the web client id, for example `edu.example.workloadhub.web`).
   Enable *Sign in with Apple*, choose the App ID, and configure:
   - **Domains**: the host of `APP_URL` (for example `workloadhub.example.edu`)
   - **Return URLs**: `APP_URL/api/v1/auth/sso/apple/return`
3. Under **Keys**, create a key with *Sign in with Apple* enabled. Download the `AuthKey_XXXXXXXXXX.p8`
   file (it can be downloaded only once) and note its **Key ID**.
4. Note your **Team ID** (top right of the developer site, or under Membership).
5. Set the backend's environment. Put the `.p8` file's contents on one line, with `\n` where the
   line breaks were:

   ```
   LMS_APPLE_TEAM_ID=ABCDE12345
   LMS_APPLE_CLIENT_ID=edu.example.workloadhub.web
   LMS_APPLE_KEY_ID=XXXXXXXXXX
   LMS_APPLE_PRIVATE_KEY=-----BEGIN PRIVATE KEY-----\nMIGT...\n-----END PRIVATE KEY-----
   ```

6. Restart the backend. The login page shows an enabled **Continue with Apple** button.

Notes: Apple lets people hide their email. They then get a private relay address
(`…@privaterelay.appleid.com`), which becomes the account's email and won't match an existing
account made with their real address. Apple sends the person's name only the first time they
approve the app; it is offered as a suggestion on the sign-up form.

## Security notes

- Each sign-in or calendar connection attempt is bound to the browser that started it (a signed
  `state` plus an HttpOnly cookie), and the provider's ID token is checked for signature, audience,
  issuer, expiry and nonce.
- Client secrets and the Apple key live only in the backend environment. Calendar refresh tokens are
  encrypted at rest with `LMS_ENCRYPTION_KEY` and are deleted (and revoked at Google) on disconnect.
- In production, serve the site over HTTPS and keep `LMS_COOKIE_SECURE=true`.

## API routes

| Route | Purpose |
|---|---|
| `GET /api/v1/auth/sso/providers` | Providers and their status (`configured`, `not_configured`, `simulated`) |
| `GET /api/v1/auth/sso/{provider}/start` | Consent URL to send the browser to (501 until configured) |
| `POST /api/v1/auth/sso/apple/return` | Apple's form-post return; relays to `/sso/callback/apple` |
| `POST /api/v1/auth/sso/{provider}/callback?code=&state=` | Completes sign-in; may answer `signup_required` |
| `POST /api/v1/auth/signup/sso` | Finishes sign-up for a verified provider identity (key or code required) |
| `GET /api/v1/calendar-providers` | Which calendars are live or simulated |
| `POST /api/v1/calendar-connections/{provider}/start` | Calendar consent URL (students) |
| `POST /api/v1/calendar-connections` | Completes a connection (`authorization_code`, `state`) |
| `POST /api/v1/calendar-connections/{id}/sync` | Pushes deadlines; a provider failure is returned in `error` |
| `POST /api/v1/calendar-connections/{id}/revoke` | Disconnects and revokes the grant at Google |
