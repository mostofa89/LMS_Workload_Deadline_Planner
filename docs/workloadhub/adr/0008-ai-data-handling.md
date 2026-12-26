# ADR-0008: AI utilities and data handling

Status: Accepted — default provider `none` (rule-based only); Anthropic adapter **unverified**

- AI only produces suggestions (workload summary). It cannot approve, grade, change dates, message or act; nothing is saved automatically. Output is labeled "Suggestion. Review it before acting; it isn't a statistical finding."
- Triple opt-in: `LMS_AI_PROVIDER`, the institution setting `ai.enabled`, and the user's `ai_opt_in`.
- Data sent: only the requester's own week level, hours, available hours, and up to 10 upcoming items (title, course code, due date, effort). No names, emails or ids (tested).
- Output is validated against a Pydantic schema; timeouts, malformed output and outages fall back to a rule-based generator (tested). Usage metadata (feature, provider, fallback reason, field list) is logged; prompt and response content are not retained.
- Retention by the provider is governed by the institution's agreement with that provider; confirm before enabling (Assumption A-12).
