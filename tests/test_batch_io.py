"""Malformed input must be rejected with a reason, never crash the batch / CLI / web handler."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from bondengine.batch import price_csv
from bondengine.cli import main
from bondengine.webui import Handler

HEADER = "id,issue,maturity,coupon_pct,freq,day_count,settlement,quote_type,quote\n"
GOOD = "2020-01-15,2025-01-15,6,2,30/360,2021-01-15,ytm,6"


def test_short_and_bad_rows_are_rejected_and_the_batch_continues(tmp_path):
    """Regression: DictReader fills a short row with None -> TypeError aborted the whole batch."""
    src = tmp_path / "in.csv"
    src.write_text(HEADER + "\n".join([
        "SHORT,2020-01-15",                                  # truncated row
        f"OK,{GOOD}",
        "NOQUOTE,2020-01-15,2025-01-15,6,2,30/360,2021-01-15",
        "NANQUOTE,2020-01-15,2025-01-15,6,2,30/360,2021-01-15,ytm,nan",
        f"OK2,{GOOD}",
    ]) + "\n")
    rows = {r["id"]: r for r in price_csv(src, tmp_path / "out.csv")}
    assert rows["OK"]["clean"] == rows["OK2"]["clean"] == "100.00000000" and not rows["OK"]["error"]
    assert "missing value for maturity" in rows["SHORT"]["error"]
    assert "missing value for quote_type, quote" in rows["NOQUOTE"]["error"]
    assert rows["NANQUOTE"]["error"] and not rows["NANQUOTE"]["clean"]
    assert len((tmp_path / "out.csv").read_text().splitlines()) == 6     # header + every row


def test_cli_reports_bad_number_as_error_not_traceback(capsys):
    rc = main(["price", "--issue", "2020-01-15", "--maturity", "2025-01-15", "--coupon-pct", "abc",
               "--settlement", "2021-01-15", "--ytm-pct", "6"])
    assert rc == 2 and capsys.readouterr().err.startswith("error:")


def test_web_api_returns_400_on_malformed_json_body():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for body in (b'{"issue": null}', b"[1, 2]"):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/price", data=body)
            try:
                urllib.request.urlopen(req, timeout=5)
                raise AssertionError("expected HTTP 400")
            except urllib.error.HTTPError as e:
                assert e.code == 400 and "TypeError" in json.loads(e.read())["error"]
    finally:
        srv.shutdown()
        srv.server_close()
