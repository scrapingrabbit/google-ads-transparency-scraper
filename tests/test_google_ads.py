"""Runs the script against a small local server. No key and no internet needed: python -m unittest discover tests"""
import csv
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "google_ads.py")
CUT = 200, {"Content-Length": "1000"}, b'{"data": {"ads": ['


def ad(number, name="Example Ltd", first="2026-12-01", last="2026-12-20"):
    return {"creative_id": f"CR{number}", "advertiser_id": "AR1", "advertiser": name, "format": "text", "domain": "example.com",
            "first_shown": f"{first}T00:00:00.000Z", "last_shown": f"{last}T00:00:00.000Z", "total_days_shown": 3, "image": None, "link": f"https://example.com/{number}"}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        self.server.calls.append((query, self.headers.get("x-api-key")))
        status, headers, body = self.server.answer(query, len(self.server.calls))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def log_message(self, *_):
        pass


def page(ads, token=None):
    return 200, {}, {"success": True, "data": {"ads": ads, "next_page_token": token}}


class GoogleAds(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = os.path.join(self.folder.name, "ads.csv")

    def serve(self, answer):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.calls, server.answer = [], answer
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def run_script(self, answer, *arguments, key="test-key", target="example.com"):
        self.server = self.serve(answer)
        env = {**os.environ, "SCRAPINGRABBIT_API_URL": f"http://127.0.0.1:{self.server.server_port}", "SCRAPINGRABBIT_API_KEY": key}
        return subprocess.run([sys.executable, SCRIPT, target, "--out", self.out, *arguments], env=env, capture_output=True, text=True, timeout=15)

    def write(self, text, name="ads.csv"):
        path = os.path.join(self.folder.name, name)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return path

    def rows(self):
        with open(self.out, newline="", encoding="utf-8-sig") as file:
            return list(csv.DictReader(file))

    def test_reads_all_pages_and_saves_an_ad_once(self):
        result = self.run_script(lambda q, _: page([ad(2), ad(3)]) if q.get("page_token") == "next" else page([ad(1), ad(2)], "next"), "--region", "us")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([row["creative_id"] for row in self.rows()], ["CR1", "CR2", "CR3"])
        self.assertEqual(self.server.calls[1], ({"domain": "example.com", "region": "us", "page_token": "next"}, "test-key"))

    def test_stops_at_the_page_limit_and_says_so(self):
        result = self.run_script(lambda _, n: page([ad(n)], f"token{n}"), "--pages", "2")
        self.assertEqual(len(self.server.calls), 2)
        self.assertIn("there are more", result.stderr)

    def test_an_advertiser_id_is_sent_as_one(self):
        for target, name in (("AR16735076323512287233", "advertiser_id"), ("AR12345678901234", "domain")):
            self.run_script(lambda *_: page([ad(1)]), target=target)
            self.assertEqual(self.server.calls[0][0], {name: target})

    def test_adds_the_words_of_the_ads_when_asked(self):
        words = {"headline": "=Shoes", "description": "Free returns", "display_url": None, "source": "image"}
        ads = [{**ad(1), "text": words, "text_status": "read"}, {**ad(2), "text": None, "text_status": "unreadable"}, ad(3)]
        result = self.run_script(lambda query, _: page(ads), "--text")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.server.calls[0][0]["text"], "true")
        with open(self.out, newline="", encoding="utf-8-sig") as file:
            rows = [[row[name] for name in ("headline", "description", "display_url", "text_status")] for row in csv.DictReader(file)]
        self.assertEqual(rows, [["'=Shoes", "Free returns", "", "read"], ["", "", "", "unreadable"], ["", "", "", ""]])

    def test_without_text_the_file_and_the_call_stay_as_they_were(self):
        self.run_script(lambda query, _: page([ad(1)]))
        self.assertNotIn("text", self.server.calls[0][0])
        with open(self.out, encoding="utf-8-sig") as file:
            self.assertNotIn("headline", file.readline())

    def test_waits_when_told_to(self):
        result = self.run_script(lambda _, n: (429, {"Retry-After": "1"}, {"message": "Too many"}) if n == 1 else page([ad(1)]))
        self.assertEqual((result.returncode, len(self.rows())), (0, 1), result.stderr)

    def test_does_not_wait_until_tomorrow(self):
        result = self.run_script(lambda *_: (429, {"Retry-After": "40000"}, {"message": "Your daily credit limit is reached."}))
        self.assertEqual((result.returncode, len(self.server.calls)), (1, 1))
        self.assertIn("Your daily credit limit is reached.", result.stderr)

    def test_a_redirect_does_not_take_the_key_along(self):
        other = self.serve(lambda *_: page([ad(1)]))
        result = self.run_script(lambda *_: (302, {"Location": f"http://127.0.0.1:{other.server_port}/"}, {}))
        self.assertEqual((result.returncode, other.calls), (1, []))
        self.assertIn("HTTP 302", result.stderr)

    def test_a_bad_key_is_refused_and_not_shown(self):
        result = self.run_script(lambda *_: page([ad(1)]), key="secret\nkey")
        self.assertEqual((result.returncode, self.server.calls), (1, []))
        self.assertIn("API key", result.stderr)
        self.assertNotIn("secret", result.stderr + result.stdout)
        self.assertEqual(self.run_script(lambda *_: page([ad(1)]), key=" test-key\n").returncode, 0)
        self.assertEqual(self.server.calls[0][1], "test-key")

    def test_a_failed_page_does_not_lose_the_ones_before(self):
        for bad in (CUT, (200, {}, b"<html>"), (200, {}, {"data": None}), page(None), page([None]), (502, {}, {"message": "No answer from Google"})):
            result = self.run_script(lambda _, n: page([ad(1)], "next") if n == 1 else bad)
            self.assertEqual(result.returncode, 1)
            self.assertIn("incomplete, 1 pages read", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual([row["creative_id"] for row in self.rows()], ["CR1"])
            os.remove(self.out)

    def test_half_a_run_does_not_replace_the_old_file(self):
        self.write("yesterday")
        result = self.run_script(lambda _, n: page([ad(1)], "next") if n == 1 else CUT)
        self.assertEqual(result.returncode, 1)
        self.assertIn("stays as it was", result.stderr)
        with open(self.out) as file:
            self.assertEqual(file.read(), "yesterday")
        self.out = self.out.replace(".csv", ".incomplete.csv")
        self.assertEqual([row["creative_id"] for row in self.rows()], ["CR1"])

    def test_an_error_shows_the_message_and_writes_no_file(self):
        result = self.run_script(lambda *_: (401, {}, {"message": "Unknown API key"}))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown API key", result.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_nothing_found_leaves_the_old_file(self):
        self.write("yesterday")
        result = self.run_script(lambda *_: page([]))
        self.assertIn("No ads found. Check the spelling or the region.", result.stderr)
        with open(self.out) as file:
            self.assertEqual(file.read(), "yesterday")

    def test_new_is_what_started_after_the_old_file(self):
        old = self.write("creative_id,last_shown\nCR1,2026-12-19T00:00:00.000Z\nCR9,2026-12-05T00:00:00.000Z\n", "old.csv")
        result = self.run_script(lambda *_: page([ad(1), ad(2, first="2026-12-20"), ad(3, first="2026-12-10")]), "--compare", old)
        self.assertEqual(result.stdout.splitlines()[1:], [f"1 new since {old}", "  2026-12-20  text  https://example.com/2", "1 not in the old file, but older"])

    def test_the_file_opens_in_excel_and_can_be_compared(self):
        self.run_script(lambda *_: page([ad(1, "=HYPERLINK(1)")]))
        with open(self.out, "rb") as file:
            self.assertEqual(file.read(3), b"\xef\xbb\xbf")
        self.assertEqual(self.rows()[0]["advertiser"], "'=HYPERLINK(1)")
        self.assertIn("0 new since", self.run_script(lambda *_: page([ad(1)]), "--compare", self.out).stdout)

    def test_says_what_is_wrong_before_a_call(self):
        other = self.write("id;name\n1;2\n", "other.csv")
        for arguments, key, message in (((), "", "SCRAPINGRABBIT_API_KEY"), (("--compare", other), "k", "other.csv has no creative_id column"),
                                        (("--out", os.path.join(self.folder.name, "no", "ads.csv")), "k", "There is no folder")):
            result = self.run_script(lambda *_: page([ad(1)]), *arguments, key=key)
            self.assertIn(message, result.stderr)
            self.assertEqual((result.returncode, self.server.calls), (1, []))


if __name__ == "__main__":
    unittest.main()
