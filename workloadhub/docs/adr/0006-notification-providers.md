# ADR-0006: Email, SMS and push behind adapters

Status: Accepted — email/SMS **Simulated**; SMTP adapter **unverified**; push **not configured**

Providers implement `send(...) -> SendResult(provider, provider_message_id, status, simulated)`. Deliveries store provider name, message id, status, attempts, next attempt and last error, with a unique idempotency key passed to the provider. Simulated providers record `status="simulated"` and `simulated=true` — never "delivered" — and the UI labels them. Message bodies are retained only for simulated deliveries outside production (dev outbox) and scrubbed after 7 days. Security emails (OTP, password reset) bypass preferences and quiet hours but never create in-app copies of secrets.
