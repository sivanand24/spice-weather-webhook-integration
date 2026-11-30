# Transaction–Weather Webhook Contract

Local services: `http://127.0.0.1:8766` (weather), `http://127.0.0.1:8767` (receiver), middleware `http://127.0.0.1:8765`.

Incoming `POST /events`: application/json. Required: `event_id`, `event_type=transaction.logged`, `transaction.transaction_id`, `order_id`, `amount` (integer INR), `currency`, `status`, `location.city`, `latitude`, `longitude`, `occurred_at`. Process only `status=success` matched exactly to `transaction_reference.csv`. Respond `202` only after receiver acknowledgment; non-success is ignored (200), duplicates return 200 without second delivery. Invalid events 400, transaction conflicts 409, upstream failure 502/503 or 504 as appropriate.

Weather `GET /weather?latitude=<num>&longitude=<num>` needs header `X-API-Key` matching WEATHER_API_KEY (configured in `.env`). Exact coordinates matching the supplied city reference return 200 JSON with `city`, `latitude`, `longitude`, `temperature_c`, `condition_code`, `description`, `observed_at`; unknown location 404, absent/invalid token 401, `?simulate=429` 429, `?simulate=timeout` delays 3 seconds. Do not invent live weather claims: values are fixed reference scenarios.

Receiver `POST /notify` needs header `X-Receiver-Token` matching RECEIVER_TOKEN. Payload must have exactly `event_id`, `transaction_id`, `order_id`, `amount`, `currency`, `transaction_status`, `location`, `weather` and `occurred_at`. `location`: exactly `city`, `latitude`, `longitude`; `weather`: exactly `temperature_c`, `condition_code`, `description`, `observed_at`. Responds 202 and stores event in `receiver_receipts.jsonl` outside version control. `GET /receipts` returns recorded notifications. `GET /health` for each service.

Middleware requirements: bounded timeouts <=2 seconds, handle weather 401/404/429/5xx/timeouts, receiver 401/5xx/timeouts, invalid JSON/schema, duplicates using persistent event IDs, redacted logs (no secrets). Use environment variables WEATHER_API_URL, WEATHER_API_KEY, NOTIFICATION_URL, RECEIVER_TOKEN. No external communication.
