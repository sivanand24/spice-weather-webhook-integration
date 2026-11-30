# Spice Transaction–Weather Webhook Middleware

Python standard-library middleware that accepts transaction webhook events, validates them against the supplied transaction reference CSV, retrieves the matching fixed weather scenario, and forwards successful transactions to the local notification receiver.

## Requirements

- Python 3.10+ (no third-party Python packages required)
- Windows PowerShell, macOS Terminal, or Linux shell

## Project layout

- `INPUT_FILES/MIDDLEWARE_STARTER/middleware.py` — completed middleware implementation
- `INPUT_FILES/MIDDLEWARE_STARTER/.env.example` — local configuration template
- `INPUT_FILES/REFERENCE/transaction_reference.csv` — authoritative transaction records
- `INPUT_FILES/REFERENCE/weather_scenarios.json` — fixed local weather scenarios (not live weather)
- `INPUT_FILES/EVENT_FIXTURES/` — supplied webhook fixtures
- `INPUT_FILES/LOCAL_SERVICES/reference_services.py` — local weather and receiver test services
- `Spice_Weather_Integration.postman_collection.json` — Postman requests
- `INTEGRATION_TEST_LOG.csv` — observed integration test results

## Setup (PowerShell)

Open PowerShell in the repository root (the folder containing this README):

```powershell
Copy-Item .\INPUT_FILES\MIDDLEWARE_STARTER\.env.example .\INPUT_FILES\MIDDLEWARE_STARTER\.env
```

The example values are credentials for the local mock services only. For another environment, edit the private `.env` file. Never commit `.env`.

## Run the three local services

Open three separate PowerShell terminals, all starting from the repository root.

**Terminal 1 — weather service:**

```powershell
python .\INPUT_FILES\LOCAL_SERVICES\reference_services.py weather
```

**Terminal 2 — notification receiver:**

```powershell
python .\INPUT_FILES\LOCAL_SERVICES\reference_services.py receiver
```

**Terminal 3 — middleware:**

```powershell
python .\INPUT_FILES\MIDDLEWARE_STARTER\middleware.py
```

The middleware listens on `http://127.0.0.1:8765`.

## Verify and send a sample event

In another PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/health
Invoke-RestMethod http://127.0.0.1:8766/health
Invoke-RestMethod http://127.0.0.1:8767/health

Invoke-RestMethod -Uri http://127.0.0.1:8765/events `
  -Method Post `
  -ContentType 'application/json' `
  -InFile .\INPUT_FILES\EVENT_FIXTURES\event_01.json

Invoke-RestMethod http://127.0.0.1:8767/receipts
```

Expected first delivery response: HTTP `202`. Re-sending the same event ID returns HTTP `200` with `status=duplicate`, without a second receiver receipt. Failed and pending transactions return HTTP `200` with `status=ignored`.

Import `Spice_Weather_Integration.postman_collection.json` into Postman for the included requests.

## Configuration

The private `.env` file supports:

- `WEATHER_API_KEY`
- `WEATHER_API_URL`
- `NOTIFICATION_URL`
- `RECEIVER_TOKEN`
- `TRANSACTION_CSV`
- `REQUEST_TIMEOUT_SECONDS` (clamped by the middleware to a maximum of 2 seconds)

## Behavior and safeguards

- Only `transaction.logged` events with `status=success` are eligible for delivery.
- Successful events must match transaction ID, order ID, amount, currency, status, city, and coordinates in the reference CSV.
- The weather lookup uses the event coordinates and configured API key. The returned city is checked before forwarding.
- The receiver payload follows the exact contract and contains no extra top-level fields.
- Persistent event IDs are stored in `processed_events.json` after a verified receiver `202` acknowledgment.
- Request bodies are size-limited; malformed JSON/schema is rejected; upstream timeouts are bounded; logs do not print credentials or request bodies.
- Weather scenarios and receiver are local fixtures. No external message delivery or live-weather claim is made.

## Test evidence

`INTEGRATION_TEST_LOG.csv` records the 12 executed scenarios, UTC timestamps, observed HTTP status, measured latency, and response. The local receiver recorded exactly three successful notification receipts in the test run; failed, pending, duplicate, invalid, and upstream-failure scenarios did not create additional receipts.

## Security / Git

`.env`, persistent dedupe state, receiver receipts, Python cache files, and logs are excluded by `.gitignore`. Commit `.env.example`, never `.env`.
