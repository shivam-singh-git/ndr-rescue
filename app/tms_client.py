"""Client for the Dellivery TMS API: it paces itself, retries safely and never double books."""

import http.client
import json
import logging
import math
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
DEFAULT_RETRY_AFTER_SECONDS = 2.0
MAX_RETRY_AFTER_SECONDS = 30.0  # A bad header must not block a thread for minutes.
IDEMPOTENCY_KEY_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,80}")  # Others fail inside the HTTP library.

logger = logging.getLogger("tms")

_limiters = {}
_limiters_lock = threading.Lock()


class TmsError(Exception):
    """A TMS call that failed. It carries what a caller needs to decide what to do next."""

    def __init__(self, message, status=None, code=None, retryable=False):
        """Store the HTTP status, the TMS error code and whether trying again later can help."""
        super().__init__(message)
        self.status = status
        self.code = code
        self.retryable = retryable


class RateLimiter:
    """A sliding-window limiter. It keeps us under the TMS limit of requests per minute."""

    def __init__(self, limit=28, window_seconds=60.0, reserve=10, clock=time.monotonic, sleep=time.sleep):
        """Set up the window. `reserve` is the room that low-priority calls must leave free."""
        if reserve >= limit:
            # A low-priority call could then never be allowed and would wait forever.
            raise ValueError("reserve must be smaller than limit")
        self.limit = limit
        self.window_seconds = window_seconds
        self.reserve = reserve
        self._clock = clock
        self._sleep = sleep
        self._call_times = []
        self._lock = threading.Lock()

    def acquire(self, low_priority=False):
        """Wait until one more call is allowed, record it and return the seconds waited."""
        allowed_calls = self.limit - self.reserve if low_priority else self.limit
        total_waited = 0.0
        while True:
            wait_seconds = self._try_to_record(allowed_calls)
            if wait_seconds is None:
                return total_waited
            # The lock is already released, so other threads are not blocked while we wait.
            self._sleep(wait_seconds)
            total_waited += wait_seconds

    def _try_to_record(self, allowed_calls):
        """Record a call and return None, or return the seconds until there is room."""
        with self._lock:
            now = self._clock()
            while self._call_times and self._call_times[0] + self.window_seconds <= now:
                self._call_times.pop(0)
            if len(self._call_times) < allowed_calls:
                self._call_times.append(now)
                return None
            # Room appears when this call, and every older one, has left the window.
            blocking_call_time = self._call_times[len(self._call_times) - allowed_calls]
            return blocking_call_time + self.window_seconds - now


def limiter_for(api_key):
    """Return the one limiter of this API key, so that all threads share one budget."""
    with _limiters_lock:
        if api_key not in _limiters:
            _limiters[api_key] = RateLimiter()
        return _limiters[api_key]


def shipment_matches(shipment, kind, expected):
    """Tell whether a shipment already shows a write, to learn if a write with a lost answer landed."""
    if not isinstance(shipment, dict):
        return False
    if kind == "reattempt":
        if shipment.get("status") != "REATTEMPT_SCHEDULED":
            return False
        if "date" not in expected or "slot" not in expected:
            return False
        wanted = {"date": expected["date"], "slot": expected["slot"]}
        return shipment.get("next_attempt") == wanted
    if kind == "address":
        address = shipment.get("address")
        if not isinstance(address, dict):
            return False
        for field in ("line1", "landmark", "pincode"):
            if field not in address or field not in expected:
                return False
            if address[field] != expected[field]:
                return False
        city = expected.get("city")  # None keeps the old city, so there is nothing to compare.
        return city is None or address.get("city") == city
    if kind == "prepaid":
        return str(shipment.get("payment_mode", "")).startswith("PREPAID")
    if kind == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    if kind == "opt_out":
        return shipment.get("opted_out") is True
    return False


def _retry_after_seconds(header_value):
    """Read the Retry-After header, falling back to a default when it is unusable."""
    try:
        seconds = float(header_value)
    except (TypeError, ValueError):
        return DEFAULT_RETRY_AFTER_SECONDS
    if not math.isfinite(seconds) or seconds < 0:
        return DEFAULT_RETRY_AFTER_SECONDS
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


def _error_code(http_error):
    """Return the TMS error code from an error answer, or None when there is none."""
    try:
        answer = json.loads(http_error.read().decode("utf-8"))
        return answer["error"]["code"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        # A proxy may answer with a body that is not ours. The status still counts.
        return None


class TmsClient:
    """The one way to talk to the TMS, so that pacing and retry rules apply to every call."""

    def __init__(self, api_key, base_url=DEFAULT_BASE_URL, limiter=None, max_attempts=5,
                 timeout_seconds=10.0, sleep=time.sleep, random_fraction=random.random):
        """Keep the settings. Without a limiter, the shared one of this API key is used."""
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if not re.fullmatch(r"[!-~]*", api_key):  # An HTTP library error would quote, and leak, a bad key.
            raise ValueError("api_key must be printable ASCII without spaces")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter if limiter is not None else limiter_for(api_key)
        self.max_attempts = max_attempts
        self.timeout_seconds = timeout_seconds
        self._sleep = sleep
        self._random_fraction = random_fraction

    def request(self, method, path, body=None, idempotency_key=None, low_priority=False):
        """Send one call with pacing and retries. Return the parsed answer or raise TmsError."""
        if method == "POST" and path.startswith("/v1/shipments/") and not idempotency_key:
            raise ValueError("a shipment write needs an idempotency_key")
        if idempotency_key is not None and not IDEMPOTENCY_KEY_PATTERN.fullmatch(idempotency_key):
            raise ValueError("idempotency_key must be 1 to 80 characters out of A-Z a-z 0-9 . _ : -")
        for attempt in range(1, self.max_attempts + 1):
            self.limiter.acquire(low_priority)
            status, answer, retry_after, outcome = self._send_once(method, path, body, idempotency_key)
            logger.info("%s %s %s attempt %d", method, path, outcome, attempt)
            if status is not None and 200 <= status < 300:
                return answer
            if status == 429:
                wait_seconds = _retry_after_seconds(retry_after)
            elif status is None or status >= 500:
                wait_seconds = self._backoff_seconds(attempt)
            else:
                message = "%s %s was refused with %s %s" % (method, path, status, answer)
                raise TmsError(message, status=status, code=answer, retryable=False)
            if attempt < self.max_attempts:
                self._sleep(wait_seconds)
        message = "%s %s failed after %d attempts (%s)" % (method, path, self.max_attempts, outcome)
        raise TmsError(message, status=status, code=answer, retryable=True)

    def _send_once(self, method, path, body, idempotency_key):
        """Do one HTTP request and return (status, answer or error code, Retry-After, outcome for the log)."""
        headers = {"Authorization": "Bearer " + self.api_key, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                status = response.status
                payload = response.read()
        except urllib.error.HTTPError as error:
            retry_after = error.headers.get("Retry-After")
            code = _error_code(error)
            error.close()
            return error.code, code, retry_after, error.code
        except http.client.InvalidURL:
            raise  # The path is wrong, so sending it again cannot help.
        except (OSError, http.client.HTTPException) as error:
            # No usable answer arrived: a timeout, a dropped connection or a cut-off body.
            return None, None, None, type(error).__name__
        if method == "POST" and not payload:  # Done, with nothing to say. A resend could repeat the write.
            return status, {}, None, status
        try:
            answer = json.loads(payload.decode("utf-8"))
        except ValueError as error:
            return None, None, None, type(error).__name__
        return status, answer, None, status

    def _backoff_seconds(self, failed_attempts):
        """Return a doubling wait with jitter, so that many threads do not retry at the same moment."""
        longest_wait = min(8.0, 0.5 * 2 ** (failed_attempts - 1))
        return longest_wait * (0.5 + 0.5 * self._random_fraction())

    def get_ndr(self, awb):
        """Return the NDR item of one AWB, or None when there is none."""
        if awb == "":  # The TMS might ignore an empty filter and hand out another customer's NDR.
            return None
        answer = self.request("GET", "/v1/ndr?awb=" + urllib.parse.quote(awb, safe=""))
        if not answer["data"]:
            return None
        return answer["data"][0]

    def iter_ndr(self, status="open", max_pages=None, low_priority=True):
        """Yield NDR items page by page. Low priority by default because the background poller uses it."""
        page = 1
        pages_read = 0
        while page is not None:
            if max_pages is not None and pages_read >= max_pages:
                return
            query = urllib.parse.urlencode({"status": status, "page": page, "per_page": 50})
            answer = self.request("GET", "/v1/ndr?" + query, low_priority=low_priority)
            pages_read += 1
            yield from answer["data"]
            page = answer["next_page"]

    def get_shipment(self, awb):
        """Return the current state of one shipment."""
        return self.request("GET", "/v1/shipments/" + urllib.parse.quote(awb, safe=""))

    def check_pincode(self, pincode):
        """Tell whether a pincode is valid and served, also for text that is not a pincode."""
        try:
            return self.request("GET", "/v1/pincodes/" + urllib.parse.quote(pincode, safe=""))
        except TmsError as error:
            if error.status != 404:
                raise
            return {"pincode": pincode, "valid": False, "serviceable": False}

    def schedule_reattempt(self, awb, date, slot, note, idempotency_key):
        """Book another delivery attempt."""
        body = {"date": date, "slot": slot, "note": note}
        return self._write_shipment(awb, "reattempt", body, idempotency_key, "reattempt")

    def update_address(self, awb, line1, landmark, city, pincode, idempotency_key):
        """Replace the delivery address. A city of None keeps the old city."""
        body = {"line1": line1, "landmark": landmark, "pincode": pincode}
        if city is not None:
            body["city"] = city
        return self._write_shipment(awb, "address", body, idempotency_key, "address")

    def set_prepaid(self, awb, idempotency_key):
        """Switch the shipment to prepaid, which sends the customer a payment link."""
        return self._write_shipment(awb, "payment-mode", {"mode": "prepaid"}, idempotency_key, "prepaid")

    def confirm_rto(self, awb, reason, idempotency_key):
        """Confirm that the shipment goes back to the seller."""
        return self._write_shipment(awb, "rto", {"reason": reason}, idempotency_key, "rto")

    def opt_out(self, awb, idempotency_key):
        """Record that the customer wants no more messages."""
        return self._write_shipment(awb, "opt-out", {}, idempotency_key, "opt_out")

    def _write_shipment(self, awb, action, body, idempotency_key, kind):
        """Send a shipment write. If every attempt fails, read the shipment to see whether it landed."""
        path = "/v1/shipments/%s/%s" % (urllib.parse.quote(awb, safe=""), action)
        try:
            return self.request("POST", path, body, idempotency_key=idempotency_key)
        except TmsError as write_error:
            if not write_error.retryable:
                raise
            try:
                shipment = self.get_shipment(awb)
            except TmsError:
                raise write_error  # The caller needs this one, not the error of the failed check.
            if shipment_matches(shipment, kind, body):
                return shipment
            raise

    def register_webhook(self, url):
        """Ask the TMS to call this URL about events."""
        return self.request("POST", "/v1/webhooks", {"url": url})

    def create_test_ndr(self, reason_code, language, customer_name):
        """Create a sandbox NDR item, for demos and tests."""
        return self.request("POST", "/v1/sandbox/ndr",
                            {"reason_code": reason_code, "language": language, "customer_name": customer_name})
