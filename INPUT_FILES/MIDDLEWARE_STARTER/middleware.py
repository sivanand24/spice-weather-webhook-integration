
from __future__ import annotations

import csv
import json
import logging
import math
import os
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
STATE_FILE = BASE_DIR / "processed_events.json"
MAX_BODY_BYTES = 64 * 1024
STATE_LOCK = threading.Lock()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
LOG = logging.getLogger("spice.middleware")


def load_dotenv(path: Path = BASE_DIR / ".env") -> None:
    """Load simple KEY=VALUE lines without overriding explicitly exported vars."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def config() -> dict:
    load_dotenv()
    timeout = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "1.5"))
    if not math.isfinite(timeout) or timeout <= 0:
        timeout = 1.5
    timeout = min(timeout, 2.0)
    csv_setting = os.getenv("TRANSACTION_CSV", "../REFERENCE/transaction_reference.csv")
    csv_path = Path(csv_setting)
    if not csv_path.is_absolute():
        csv_path = (BASE_DIR / csv_path).resolve()
    return {
        "weather_url": os.getenv("WEATHER_API_URL", "http://127.0.0.1:8766/weather"),
        "weather_key": os.getenv("WEATHER_API_KEY", ""),
        "notify_url": os.getenv("NOTIFICATION_URL", "http://127.0.0.1:8767/notify"),
        "receiver_token": os.getenv("RECEIVER_TOKEN", ""),
        "timeout": timeout,
        "csv_path": csv_path,
    }


def load_transactions(path: Path) -> dict[str, dict]:
    if not path.is_file():
        raise RuntimeError(f"Transaction reference CSV not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = csv.DictReader(handle)
        required = {"transaction_id", "order_id", "amount", "currency", "status", "city", "latitude", "longitude"}
        if not rows.fieldnames or not required.issubset(set(rows.fieldnames)):
            raise RuntimeError("Transaction reference CSV is missing required columns")
        return {row["transaction_id"]: row for row in rows}


def read_state() -> set[str]:
    try:
        value = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if isinstance(value, list) and all(isinstance(x, str) for x in value):
            return set(value)
    except FileNotFoundError:
        return set()
    except (json.JSONDecodeError, OSError):
        LOG.error("Dedupe state file is unreadable; refusing to assume events were not processed")
        raise RuntimeError("Dedupe state unavailable")
    raise RuntimeError("Dedupe state has an invalid format")


def write_state(event_ids: set[str]) -> None:
    temp = STATE_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(sorted(event_ids), indent=2), encoding="utf-8")
    os.replace(temp, STATE_FILE)


def json_request(url: str, *, method: str = "GET", payload: dict | None = None,
                 headers: dict | None = None, timeout: float = 1.5):
    data = None if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request_headers = {"Accept": "application/json"}
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    request = Request(url, data=data, headers=request_headers, method=method)
    with urlopen(request, timeout=min(timeout, 2.0)) as response:
        raw = response.read(128 * 1024)
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Upstream returned invalid JSON")
        return response.status, parsed


def require_object(value, name: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def validate_event(event: object) -> dict:
    event = require_object(event, "event")
    if not isinstance(event.get("event_id"), str) or not event["event_id"].strip():
        raise ValueError("event_id is required")
    if event.get("event_type") != "transaction.logged":
        raise ValueError("event_type must be transaction.logged")
    transaction = require_object(event.get("transaction"), "transaction")
    for key in ("transaction_id", "order_id", "currency", "status"):
        if not isinstance(transaction.get(key), str) or not transaction[key].strip():
            raise ValueError(f"transaction.{key} is required")
    amount = transaction.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
        raise ValueError("transaction.amount must be a non-negative integer")
    location = require_object(transaction.get("location"), "transaction.location")
    if not isinstance(location.get("city"), str) or not location["city"].strip():
        raise ValueError("transaction.location.city is required")
    for key in ("latitude", "longitude"):
        value = location.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"transaction.location.{key} must be numeric")
    if not isinstance(event.get("occurred_at"), str):
        raise ValueError("occurred_at is required")
    try:
        datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("occurred_at must be an ISO-8601 timestamp")
    return event


def matches_reference(tx: dict, row: dict) -> bool:
    try:
        return (
            tx["transaction_id"] == row["transaction_id"]
            and tx["order_id"] == row["order_id"]
            and tx["amount"] == int(row["amount"])
            and tx["currency"] == row["currency"]
            and tx["status"] == row["status"]
            and tx["location"]["city"] == row["city"]
            and abs(float(tx["location"]["latitude"]) - float(row["latitude"])) < 0.0001
            and abs(float(tx["location"]["longitude"]) - float(row["longitude"])) < 0.0001
        )
    except (KeyError, TypeError, ValueError):
        return False


class IntegrationError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)


def process_event(event: dict, settings: dict) -> tuple[int, dict]:
    event = validate_event(event)
    event_id = event["event_id"]
    tx = event["transaction"]

    with STATE_LOCK:
        processed = read_state()
        if event_id in processed:
            return 200, {"ok": True, "status": "duplicate", "event_id": event_id}

        if tx["status"].lower() != "success":
            return 200, {"ok": True, "status": "ignored", "reason": "transaction_not_successful", "event_id": event_id}

        transactions = load_transactions(settings["csv_path"])
        reference = transactions.get(tx["transaction_id"])
        if reference is None or not matches_reference(tx, reference):
            raise IntegrationError(409, "transaction_reference_conflict")

        if not settings["weather_key"] or not settings["receiver_token"]:
            raise IntegrationError(503, "middleware_credentials_not_configured")

        query = urlencode({"latitude": tx["location"]["latitude"], "longitude": tx["location"]["longitude"]})
        weather_url = settings["weather_url"] + ("&" if "?" in settings["weather_url"] else "?") + query
        try:
            weather_status, weather = json_request(
                weather_url, headers={"X-API-Key": settings["weather_key"]}, timeout=settings["timeout"]
            )
        except HTTPError as exc:
            if exc.code == 404:
                raise IntegrationError(502, "weather_location_not_found")
            if exc.code == 429:
                raise IntegrationError(503, "weather_rate_limited")
            if exc.code == 401:
                raise IntegrationError(502, "weather_authentication_failed")
            if exc.code >= 500:
                raise IntegrationError(503, "weather_service_unavailable")
            raise IntegrationError(502, "weather_request_rejected")
        except (TimeoutError, URLError) as exc:
            if isinstance(exc, TimeoutError) or (isinstance(exc, URLError) and (isinstance(exc.reason, TimeoutError) or "timed out" in str(exc.reason).lower())):
                raise IntegrationError(504, "weather_timeout")
            raise IntegrationError(502, "weather_connection_failed")
        except (ValueError, OSError):
            raise IntegrationError(502, "weather_response_invalid")

        if weather_status != 200 or not isinstance(weather, dict):
            raise IntegrationError(502, "weather_response_invalid")
        expected_weather = {"city", "latitude", "longitude", "temperature_c", "condition_code", "description", "observed_at"}
        if not expected_weather.issubset(weather):
            raise IntegrationError(502, "weather_response_incomplete")
        if weather["city"] != tx["location"]["city"]:
            raise IntegrationError(502, "weather_city_mismatch")

        notification = {
            "event_id": event_id,
            "transaction_id": tx["transaction_id"],
            "order_id": tx["order_id"],
            "amount": tx["amount"],
            "currency": tx["currency"],
            "transaction_status": tx["status"],
            "location": {
                "city": tx["location"]["city"],
                "latitude": tx["location"]["latitude"],
                "longitude": tx["location"]["longitude"],
            },
            "weather": {key: weather[key] for key in ("temperature_c", "condition_code", "description", "observed_at")},
            "occurred_at": event["occurred_at"],
        }
        try:
            receiver_status, receiver_reply = json_request(
                settings["notify_url"], method="POST", payload=notification,
                headers={"X-Receiver-Token": settings["receiver_token"]}, timeout=settings["timeout"]
            )
        except HTTPError as exc:
            if exc.code == 401:
                raise IntegrationError(502, "receiver_authentication_failed")
            if exc.code >= 500:
                raise IntegrationError(503, "receiver_service_unavailable")
            raise IntegrationError(502, "receiver_rejected_notification")
        except (TimeoutError, URLError) as exc:
            if isinstance(exc, TimeoutError) or (isinstance(exc, URLError) and (isinstance(exc.reason, TimeoutError) or "timed out" in str(exc.reason).lower())):
                raise IntegrationError(504, "receiver_timeout")
            raise IntegrationError(502, "receiver_connection_failed")
        except (ValueError, OSError):
            raise IntegrationError(502, "receiver_response_invalid")

        if receiver_status != 202 or receiver_reply.get("accepted") is not True or receiver_reply.get("receipt_id") != event_id:
            raise IntegrationError(502, "receiver_acknowledgment_invalid")

        processed.add(event_id)
        try:
            write_state(processed)
        except OSError:
            LOG.exception("Notification accepted but dedupe state persistence failed for event_id=%s", event_id)
            raise IntegrationError(503, "dedupe_state_persistence_failed")
        return 202, {"ok": True, "status": "delivered", "event_id": event_id, "receipt_id": event_id}


class Handler(BaseHTTPRequestHandler):
    server_version = "SpiceMiddleware/1.0"

    def send_json(self, code: int, value: dict) -> None:
        data = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.send_json(200, {"ok": True, "service": "middleware"})
        return self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/events":
            return self.send_json(404, {"error": "not_found"})
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            return self.send_json(400, {"error": "content_type_must_be_application_json"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_json(400, {"error": "invalid_content_length"})
        if size <= 0 or size > MAX_BODY_BYTES:
            return self.send_json(400, {"error": "invalid_body_size"})
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.send_json(400, {"error": "incomplete_request_body"})
            event = json.loads(raw.decode("utf-8"))
            status, result = process_event(event, config())
            LOG.info("event_id=%s result=%s http_status=%s", result.get("event_id", "unknown"), result.get("status", "error"), status)
            return self.send_json(status, result)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self.send_json(400, {"error": "invalid_json"})
        except ValueError as exc:
            return self.send_json(400, {"error": str(exc)})
        except IntegrationError as exc:
            LOG.warning("integration_error=%s http_status=%s", exc.message, exc.status)
            return self.send_json(exc.status, {"error": exc.message})
        except RuntimeError as exc:
            LOG.error("middleware_configuration_or_state_error=%s", str(exc))
            return self.send_json(503, {"error": "middleware_state_or_reference_unavailable"})
        except Exception:
            LOG.exception("unexpected middleware failure")
            return self.send_json(500, {"error": "internal_error"})

    def log_message(self, fmt, *args):
        LOG.info("http %s", fmt % args)


if __name__ == "__main__":
    settings = config()
    if not settings["csv_path"].is_file():
        raise SystemExit(f"Transaction CSV not found: {settings['csv_path']}")
    print("middleware at http://127.0.0.1:8765", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
