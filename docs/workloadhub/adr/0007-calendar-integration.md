# ADR-0007: Calendar integration

Status: Accepted — ICS export **real**; Google/Microsoft sync **Simulated**

The ICS export (RFC 5545 escaping and 75-octet folding, UTC times) is served only to the authenticated owner; no secret-URL feeds (they leak through logs and sharing). Two-way sync logic is real and tested against a simulated provider: one `calendar_sync_records` row per (connection, source item) prevents duplicates; content hashes drive updates; items that disappear or are canceled are canceled remotely; revocation calls the provider and erases the encrypted token. Real adapters need OAuth with offline access, token refresh, and webhook/incremental sync.
