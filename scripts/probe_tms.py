"""Probe the Dellivery TMS sandbox and record what it really does.

Why: the docs are thin. Before writing the client we record real responses
(status, the headers that matter, body) for normal calls, bad input, replays
of the same Idempotency-Key, and the rate limit. The fake TMS used in the
tests is written from this recording.

Run:
    python3 scripts/probe_tms.py ~/.config/ndr-rescue/tms_api_key fixtures/tms_probe.jsonl

The API key is read from a file. It is never printed and never written.
Phone numbers in the recording are masked.
"""
import datetime
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE_URL = "https://d2fx6o52qv8n2b.cloudfront.net"
PACE_SECONDS = 2.3  # stay under 30 requests a minute
KEEP_HEADERS = (
    "retry-after", "content-type", "x-ratelimit-limit", "x-ratelimit-remaining",
    "x-ratelimit-reset", "idempotency-key", "idempotent-replayed", "x-idempotent-replay",
)
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def mask_phones(text):
    """Hide all but the last two digits of any 10-digit number."""
    return re.sub(r"\b(\d{8})(\d{2})\b", r"XXXXXXXX\2", text)


def find_key(value, name):
    """Return the first value stored under `name` anywhere inside nested JSON."""
    if isinstance(value, dict):
        if name in value:
            return value[name]
        for child in value.values():
            found = find_key(child, name)
            if found is not None:
                return found
    if isinstance(value, list):
        for child in value:
            found = find_key(child, name)
            if found is not None:
                return found
    return None


def call(key, out, label, method, path, body=None, idem=None, pace=True, auth="good"):
    """Send one request, record it, and return (status, parsed_body)."""
    if pace:
        time.sleep(PACE_SECONDS)
    headers = {"Accept": "application/json"}
    if auth == "good":
        headers["Authorization"] = "Bearer " + key
    elif auth == "bad":
        headers["Authorization"] = "Bearer wrong-key"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if idem:
        headers["Idempotency-Key"] = idem
    request = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    started = time.time()
    got = None
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status, raw, got = response.status, response.read().decode("utf-8"), response.headers
    except urllib.error.HTTPError as error:
        status, raw, got = error.code, error.read().decode("utf-8"), error.headers
    except Exception as error:  # timeout or connection problem
        status, raw = None, repr(error)
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = raw
    record = {
        "label": label,
        "method": method,
        "path": path,
        "request_body": body,
        "idempotency_key": idem,
        "status": status,
        "headers": {k: got.get(k) for k in KEEP_HEADERS if got is not None and got.get(k) is not None},
        "header_names": sorted(k.lower() for k in got.keys()) if got is not None else [],
        "elapsed_ms": int((time.time() - started) * 1000),
        "body": parsed,
    }
    out.write(mask_phones(json.dumps(record, ensure_ascii=False)) + "\n")
    out.flush()
    print(label, "->", status, mask_phones(json.dumps(parsed, ensure_ascii=False))[:160])
    return status, parsed


def call_until_ok(key, out, label, method, path, body=None, idem=None):
    """Like call(), but repeat up to 5 times while the sandbox answers 5xx or times out."""
    for attempt in range(1, 6):
        status, parsed = call(key, out, "%s (try %d)" % (label, attempt), method, path, body, idem)
        if status is not None and status < 500:
            return status, parsed
    return status, parsed


def new_ndr(key, out, reason_code, language):
    """Create a fresh test NDR and return its AWB."""
    status, parsed = call_until_ok(
        key, out, "create ndr " + reason_code, "POST", "/v1/sandbox/ndr",
        {"reason_code": reason_code, "language": language, "customer_name": "Probe Customer"},
    )
    return find_key(parsed, "awb")


def main():
    key = open(sys.argv[1], encoding="utf-8").read().strip()
    out = open(sys.argv[2], "w", encoding="utf-8")
    today = datetime.datetime.now(IST).date()
    day = lambda offset: (today + datetime.timedelta(days=offset)).isoformat()
    sunday_offset = next(o for o in range(0, 7) if (today + datetime.timedelta(days=o)).weekday() == 6)
    good_offset = next(o for o in range(1, 4) if (today + datetime.timedelta(days=o)).weekday() != 6)
    k = lambda: "probe-" + uuid.uuid4().hex[:12]

    # 1. Reading the NDR feed.
    call_until_ok(key, out, "ndr open page 1 per_page 2", "GET", "/v1/ndr?status=open&page=1&per_page=2")
    call_until_ok(key, out, "ndr closed page 1 per_page 2", "GET", "/v1/ndr?status=closed&page=1&per_page=2")
    call_until_ok(key, out, "ndr open page 9999", "GET", "/v1/ndr?status=open&page=9999&per_page=50")
    call_until_ok(key, out, "ndr per_page 500", "GET", "/v1/ndr?status=open&page=1&per_page=500")
    call(key, out, "ndr bad key", "GET", "/v1/ndr?status=open&page=1&per_page=1", auth="bad")
    call(key, out, "ndr no auth header", "GET", "/v1/ndr?status=open&page=1&per_page=1", auth="none")

    # 2. A fresh NDR, read back three ways.
    awb_a = new_ndr(key, out, "CUSTOMER_NOT_REACHABLE", "hi")
    call_until_ok(key, out, "ndr by awb", "GET", "/v1/ndr?awb=%s" % awb_a)
    call_until_ok(key, out, "shipment fresh", "GET", "/v1/shipments/%s" % awb_a)
    call(key, out, "shipment unknown awb", "GET", "/v1/shipments/NOSUCHAWB")
    call(key, out, "ndr unknown awb", "GET", "/v1/ndr?awb=NOSUCHAWB")
    call(key, out, "create ndr bad reason", "POST", "/v1/sandbox/ndr",
         {"reason_code": "NOT_A_REASON", "language": "hi", "customer_name": "Probe Customer"})
    call(key, out, "create ndr language hinglish", "POST", "/v1/sandbox/ndr",
         {"reason_code": "FUTURE_DELIVERY_REQUESTED", "language": "hinglish", "customer_name": "Probe Customer"})

    # 3. Pincodes.
    for pincode in ("110001", "600020", "40002", "999999", "abcdef"):
        call(key, out, "pincode " + pincode, "GET", "/v1/pincodes/" + pincode)

    # 4. Re-attempt: a good write, then replays and rule breaks.
    good = {"date": day(good_offset), "slot": "evening", "note": "probe"}
    k1 = k()
    call_until_ok(key, out, "reattempt good", "POST", "/v1/shipments/%s/reattempt" % awb_a, good, k1)
    call(key, out, "reattempt replay same key same body", "POST", "/v1/shipments/%s/reattempt" % awb_a, good, k1)
    call(key, out, "reattempt same key different body", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(good_offset), "slot": "morning", "note": "probe"}, k1)
    call(key, out, "reattempt new key same body", "POST", "/v1/shipments/%s/reattempt" % awb_a, good, k())
    call_until_ok(key, out, "shipment after reattempts", "GET", "/v1/shipments/%s" % awb_a)
    call(key, out, "reattempt on sunday", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(sunday_offset), "slot": "evening", "note": "probe"}, k())
    call(key, out, "reattempt 4 days ahead", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(4 if sunday_offset != 4 else 5), "slot": "evening", "note": "probe"}, k())
    call(key, out, "reattempt yesterday", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(-1), "slot": "evening", "note": "probe"}, k())
    call(key, out, "reattempt bad slot", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(good_offset), "slot": "night", "note": "probe"}, k())
    call(key, out, "reattempt today", "POST", "/v1/shipments/%s/reattempt" % awb_a,
         {"date": day(0), "slot": "evening", "note": "probe"}, k())

    # 5. Address.
    awb_b = new_ndr(key, out, "ADDRESS_ISSUE", "ta")
    address = {"line1": "Flat 1, Probe Apartments", "landmark": "SBI ATM", "city": "Chennai", "pincode": "600020"}
    call(key, out, "address 5 digit pincode", "POST", "/v1/shipments/%s/address" % awb_b, dict(address, pincode="40002"), k())
    call(key, out, "address pincode 999999", "POST", "/v1/shipments/%s/address" % awb_b, dict(address, pincode="999999"), k())
    call(key, out, "address without city", "POST", "/v1/shipments/%s/address" % awb_b,
         {"line1": address["line1"], "landmark": address["landmark"], "pincode": address["pincode"]}, k())
    call_until_ok(key, out, "address good", "POST", "/v1/shipments/%s/address" % awb_b, address, k())
    call_until_ok(key, out, "shipment after address", "GET", "/v1/shipments/%s" % awb_b)

    # 6. Prepaid, RTO, opt-out.
    awb_c = new_ndr(key, out, "COD_NOT_READY", "en")
    k2 = k()
    call_until_ok(key, out, "prepaid good", "POST", "/v1/shipments/%s/payment-mode" % awb_c, {"mode": "prepaid"}, k2)
    call(key, out, "prepaid replay", "POST", "/v1/shipments/%s/payment-mode" % awb_c, {"mode": "prepaid"}, k2)
    call(key, out, "payment mode cod", "POST", "/v1/shipments/%s/payment-mode" % awb_c, {"mode": "cod"}, k())
    awb_d = new_ndr(key, out, "CUSTOMER_REFUSED", "en")
    call_until_ok(key, out, "rto good", "POST", "/v1/shipments/%s/rto" % awb_d, {"reason": "customer_refused"}, k())
    call(key, out, "reattempt after rto", "POST", "/v1/shipments/%s/reattempt" % awb_d, good, k())
    call_until_ok(key, out, "shipment after rto", "GET", "/v1/shipments/%s" % awb_d)
    awb_e = new_ndr(key, out, "CUSTOMER_NOT_REACHABLE", "ta")
    call_until_ok(key, out, "opt-out good", "POST", "/v1/shipments/%s/opt-out" % awb_e, {}, k())
    call(key, out, "reattempt after opt-out", "POST", "/v1/shipments/%s/reattempt" % awb_e, good, k())
    call_until_ok(key, out, "shipment after opt-out", "GET", "/v1/shipments/%s" % awb_e)
    call(key, out, "write without idempotency key", "POST", "/v1/shipments/%s/opt-out" % awb_e, {})

    # 7. The rate limit: a short burst until the first 429.
    for i in range(1, 31):
        status, _ = call(key, out, "burst %d" % i, "GET", "/v1/pincodes/110001", pace=False)
        if status == 429:
            break
    out.close()
    print("done")


if __name__ == "__main__":
    main()
