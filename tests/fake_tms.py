"""A local stand-in for the Dellivery TMS, so that tests never touch the real one."""

import copy
import datetime
import http.server
import json
import re
import threading
import urllib.parse
import uuid

INDIA_TIME = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
SLOTS = ("morning", "afternoon", "evening")
CLOSED_STATUSES = ("REATTEMPT_SCHEDULED", "RTO_CONFIRMED")
WRITE_ANSWER_FIELDS = ("awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out")
WRITE_PATH = re.compile(r"/v1/shipments/([^/]+)/(reattempt|address|payment-mode|rto|opt-out)")


def _today_in_india():
    """Return today's date in IST, which is the calendar the TMS books by."""
    return datetime.datetime.now(INDIA_TIME).date()


def _timestamp():
    """Return the current UTC time in the format of the TMS."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _error(status, code, message):
    """Build an error answer in the one shape the TMS uses."""
    return status, {"error": {"code": code, "message": message}}


def _positive_number(query, name, default):
    """Read a positive whole number from the query string, or use the default."""
    text = query.get(name, "")
    if text.isdecimal() and int(text) > 0:
        return int(text)
    return default


class _Handler(http.server.BaseHTTPRequestHandler):
    """Turn HTTP requests into FakeTms calls and write the answers back."""

    def do_GET(self):
        """Serve a read. The name is required by http.server."""
        self._serve()

    def do_POST(self):
        """Serve a write. The name is required by http.server."""
        self._serve()

    def _serve(self):
        """Read the request, ask the fake for the answer and send it."""
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        status, answer, extra_headers = self.server.fake.handle(self.command, self.path, self.headers, body)
        payload = json.dumps(answer).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            for name, value in extra_headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(payload)
        except ConnectionError:
            # The client stopped waiting. There is nobody left to answer.
            pass

    def log_message(self, format, *arguments):
        """Stay silent, so that test output stays readable."""


class FakeTms:
    """An in-memory TMS with switches that inject the failures of the real one."""

    API_KEY = "test-key"

    def __init__(self, ndr_events=None, today=None, serviceable_pincodes=("600020", "400021", "560038")):
        """Load the NDR events and create one shipment for each."""
        self.requests = []
        self._today = today or _today_in_india
        self._serviceable_pincodes = set(serviceable_pincodes)
        self._lock = threading.Lock()
        self._ndr_events = []
        self._shipments = {}
        self._stored_answers = {}
        self._failures_left = 0
        self._failure_status = 500
        self._rate_limits_left = 0
        self._retry_after = 8
        self._lost_responses_left = 0
        self._server = None
        for event in ndr_events or []:
            self._add_ndr(copy.deepcopy(event))

    def start(self):
        """Start serving on a free local port and return the base URL."""
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.fake = self
        # A short poll interval makes stop() quick, which keeps the tests fast.
        thread = threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        return "http://127.0.0.1:%d" % self._server.server_address[1]

    def stop(self):
        """Stop the server and free its port."""
        self._server.shutdown()
        self._server.server_close()

    def fail_next(self, count, status=500):
        """Make the next requests fail without applying anything."""
        with self._lock:
            self._failures_left = count
            self._failure_status = status

    def lose_response_next(self, count):
        """Apply the next shipment writes but answer 500, as when the answer is lost."""
        with self._lock:
            self._lost_responses_left = count

    def rate_limit_next(self, count, retry_after=8):
        """Answer the next requests with 429."""
        with self._lock:
            self._rate_limits_left = count
            self._retry_after = retry_after

    def shipment(self, awb):
        """Return a copy of a stored shipment, for assertions."""
        with self._lock:
            return copy.deepcopy(self._shipments[awb])

    def handle(self, method, path, headers, body):
        """Record one request and return (status, answer, extra headers)."""
        with self._lock:
            key = headers.get("Idempotency-Key")
            self.requests.append({"method": method, "path": path, "idempotency_key": key})
            if self._rate_limits_left > 0:
                self._rate_limits_left -= 1
                status, answer = _error(429, "RATE_LIMITED", "Too many requests")
                return status, answer, {"Retry-After": str(self._retry_after)}
            if self._failures_left > 0:
                self._failures_left -= 1
                status, answer = _error(self._failure_status, "INTERNAL", "Upstream timeout")
                return status, answer, {}
            if headers.get("Authorization") != "Bearer " + self.API_KEY:
                status, answer = _error(401, "UNAUTHORIZED", "Missing or invalid API key")
                return status, answer, {}
            is_write = method == "POST" and WRITE_PATH.fullmatch(urllib.parse.urlsplit(path).path)
            replayed = bool(is_write) and key in self._stored_answers
            status, answer = self._route(method, path, key, body)
            extra_headers = {}
            # A lost answer is a 500 of its own, not the stored answer.
            if replayed and status != 500:
                extra_headers["Idempotent-Replay"] = "true"
            return status, copy.deepcopy(answer), extra_headers

    def _route(self, method, path, key, body):
        """Pick the endpoint that answers this request."""
        parts = urllib.parse.urlsplit(path)
        write = WRITE_PATH.fullmatch(parts.path)
        if method == "POST" and write:
            awb = urllib.parse.unquote(write.group(1))
            return self._shipment_write(awb, write.group(2), key, body)
        if method == "POST" and parts.path == "/v1/sandbox/ndr":
            return self._create_sandbox_ndr(body)
        if method == "POST" and parts.path == "/v1/webhooks":
            return 201, {"id": "wh_1", "url": body.get("url")}
        if method == "GET" and parts.path == "/v1/ndr":
            return self._list_ndr(dict(urllib.parse.parse_qsl(parts.query)))
        if method == "GET" and parts.path.startswith("/v1/shipments/"):
            return self._read_shipment(urllib.parse.unquote(parts.path[len("/v1/shipments/"):]))
        pincode = re.fullmatch(r"/v1/pincodes/([0-9]+)", parts.path)
        if method == "GET" and pincode:
            return self._pincode(pincode.group(1))
        return _error(404, "NOT_FOUND", "No such route")

    def _read_shipment(self, awb):
        """Answer a shipment read, which has no payment_link field until there is a link."""
        if awb not in self._shipments:
            return _error(404, "NOT_FOUND", "No such shipment")
        shipment = dict(self._shipments[awb])
        if shipment["payment_link"] is None:
            del shipment["payment_link"]
        return 200, shipment

    def _ndr_status(self, item):
        """Say whether an NDR is open or closed, which follows from its shipment."""
        if self._shipments[item["awb"]]["status"] in CLOSED_STATUSES:
            return "closed"
        return "open"

    def _find_ndr(self, awb):
        """Answer the NDR lookup of one AWB, open or closed, with the status in the item."""
        items = [dict(item, status=self._ndr_status(item)) for item in self._ndr_events if item["awb"] == awb]
        return 200, {"data": items[:1], "page": 1, "per_page": 1, "total": len(items), "next_page": None}

    def _list_ndr(self, query):
        """Answer the NDR list, by page or for one AWB."""
        if "awb" in query:
            return self._find_ndr(query["awb"])
        wanted = query.get("status", "open")
        items = [item for item in self._ndr_events if self._ndr_status(item) == wanted]
        page = _positive_number(query, "page", 1)
        per_page = min(_positive_number(query, "per_page", 50), 50)
        end = page * per_page
        next_page = None
        if end < len(items):
            next_page = page + 1
        data = items[end - per_page:end]
        return 200, {"data": data, "page": page, "per_page": per_page, "total": len(items), "next_page": next_page}

    def _pincode(self, pincode):
        """Say whether a string of digits is a pincode and whether it is served."""
        valid = len(pincode) == 6
        serviceable = valid and pincode in self._serviceable_pincodes
        return 200, {"pincode": pincode, "valid": valid, "serviceable": serviceable}

    def _shipment_write(self, awb, action, key, body):
        """Apply a write once per Idempotency-Key, and lose the answer when told to."""
        if key and key in self._stored_answers:
            status, answer = self._stored_answers[key]
        else:
            status, answer = self._apply_write(awb, action, body)
            if key:
                self._stored_answers[key] = (status, copy.deepcopy(answer))
        if status == 200 and self._lost_responses_left > 0:
            self._lost_responses_left -= 1
            return _error(500, "INTERNAL", "Upstream timeout")
        return status, answer

    def _apply_write(self, awb, action, body):
        """Change the shipment and return the write answer, or an error that changes nothing."""
        if awb not in self._shipments:
            return _error(404, "NOT_FOUND", "No such shipment")
        shipment = self._shipments[awb]
        if shipment["opted_out"] and action != "opt-out":
            return _error(409, "OPTED_OUT", "Customer opted out of messages")
        failure = None
        if action == "reattempt":
            failure = self._reattempt(shipment, body)
        elif action == "address":
            failure = self._change_address(shipment, body)
        elif action == "payment-mode":
            failure = self._change_payment_mode(shipment, body)
        elif action == "rto":
            shipment["status"] = "RTO_CONFIRMED"
            self._add_event(shipment, "RTO_CONFIRMED", body.get("reason", ""))
        else:
            shipment["opted_out"] = True
            self._add_event(shipment, "CUSTOMER_OPTED_OUT", "")
        if failure:
            return failure
        return 200, {field: shipment[field] for field in WRITE_ANSWER_FIELDS}

    def _add_event(self, shipment, event, detail):
        """Append one timeline event, so that tests can see every applied write."""
        shipment["timeline"].append({"at": _timestamp(), "event": event, "detail": detail})

    def _reattempt(self, shipment, body):
        """Book a re-attempt, following the date and slot rules of the TMS."""
        first_day = self._today()
        last_day = first_day + datetime.timedelta(days=3)
        text = str(body.get("date", ""))
        try:
            date = datetime.date.fromisoformat(text)
        except ValueError:
            date = None
        if date is None or not first_day <= date <= last_day:
            return _error(422, "BAD_DATE", "date must be between %s and %s" % (first_day, last_day))
        if date.weekday() == 6:
            return _error(422, "SUNDAY", "No deliveries on Sunday")
        slot = body.get("slot")
        if slot not in SLOTS:
            return _error(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
        shipment["status"] = "REATTEMPT_SCHEDULED"
        shipment["next_attempt"] = {"date": text, "slot": slot}
        detail = "%s %s: %s" % (text, slot, body.get("note", ""))
        self._add_event(shipment, "REATTEMPT_SCHEDULED", detail)
        return None

    def _change_address(self, shipment, body):
        """Replace the address when the new pincode is served."""
        pincode = str(body.get("pincode", ""))
        if not re.fullmatch(r"[0-9]{6}", pincode):
            return _error(422, "BAD_PINCODE", "pincode must be 6 digits")
        if pincode not in self._serviceable_pincodes:
            return _error(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
        line1 = body.get("line1", "")
        city = body.get("city", shipment["address"].get("city"))
        shipment["address"] = {"line1": line1, "landmark": body.get("landmark", ""), "city": city, "pincode": pincode}
        self._add_event(shipment, "ADDRESS_UPDATED", "%s, %s" % (line1, pincode))
        return None

    def _change_payment_mode(self, shipment, body):
        """Move the shipment to prepaid and create its payment link."""
        if body.get("mode") != "prepaid":
            return _error(422, "BAD_MODE", "Only prepaid is supported")
        link = "https://pay.dellivery.example/" + shipment["awb"]
        shipment["payment_mode"] = "PREPAID_PENDING"
        shipment["payment_link"] = link
        self._add_event(shipment, "PAYMENT_LINK_SENT", link)
        return None

    def _add_ndr(self, item):
        """Store an NDR item together with the shipment it belongs to."""
        self._ndr_events.append(item)
        failure = {"at": item["attempted_at"], "event": "DELIVERY_FAILED", "detail": item["reason_code"]}
        self._shipments[item["awb"]] = {
            "awb": item["awb"], "brand": item["brand"], "status": "NDR",
            "payment_mode": item["payment_mode"], "cod_amount": item["cod_amount"],
            "address": copy.deepcopy(item["address"]), "next_attempt": None,
            "opted_out": False, "payment_link": None, "timeline": [failure],
        }

    def _create_sandbox_ndr(self, body):
        """Create a made-up NDR item with the given reason, language and name."""
        suffix = uuid.uuid4().hex[:8].upper()
        item = {
            "ndr_id": "NDRS" + suffix, "awb": "DLVS" + suffix, "brand": "Wakefit",
            "reason_code": body.get("reason_code"), "courier_remark": "Phone switched off, no answer at door",
            "attempt_no": 2, "attempted_at": _timestamp(), "payment_mode": "COD", "cod_amount": 399,
            "customer": {"name": body.get("customer_name"), "phone": "9000000001",
                         "preferred_language": body.get("language")},
            "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400021"},
            "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
        }
        self._add_ndr(item)
        return 201, item
