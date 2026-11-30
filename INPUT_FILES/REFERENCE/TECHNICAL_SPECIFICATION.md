# Spice Software Studio India — Transaction Status Alert

Deliver an auditable Python middleware that reconciles 12 recorded transactions to a fixed city-weather service and notifies the local receiver only for successful events. Never notify on pending/failed status. Match transaction ID, order ID, status, amount, currency and city/coordinates to reference; never substitute an unmatched city's forecast. Allow sender retries without duplicate delivered notifications. Protect all credentials via `.env` excluded from repository. Document actual HTTP tests, timestamps, latency, errors and receiver receipts. Record NOT_RUN rather than inventing outcomes. No active external account or message delivery is expected.

Success expected schema and HTTP behavior: see API_CONTRACT.md. All final outputs must be the freelancer's work; inputs intentionally omit the event-handling implementation.
