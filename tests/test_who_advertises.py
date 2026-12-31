"""Runs the list script against a small local server. No key and no internet needed: python -m unittest discover tests"""
import csv
import os
import subprocess
import sys
import unittest

import test_google_ads as single

ad, page = single.ad, single.page

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "who_advertises.py")


def found(ads, low=None, high=None):
    status, headers, body = page(ads)
    body["data"].update(total_ads_min=low, total_ads_max=high)
    return status, headers, body


BUSY = 503, {}, {"success": False, "message": "Google did not answer."}


class WhoAdvertises(unittest.TestCase):
    setUp, serve, write = single.GoogleAds.setUp, single.GoogleAds.serve, single.GoogleAds.write

    def run_list(self, answer, lines, *arguments):
        self.server = self.serve(answer)
        path = self.write("\n".join(lines), "websites.txt")
        env = {**os.environ, "SCRAPINGRABBIT_API_URL": f"http://127.0.0.1:{self.server.server_port}", "SCRAPINGRABBIT_API_KEY": "test-key"}
        return subprocess.run([sys.executable, SCRIPT, path, "--out", self.out, *arguments], env=env, capture_output=True, text=True, timeout=15)

    def rows(self):
        with open(self.out, newline="", encoding="utf-8-sig") as file:
            return list(csv.DictReader(file))

    def asked(self):
        return [query["domain"] for query, _ in self.server.calls]

    def test_one_line_per_website_with_and_without_ads(self):
        ads = [ad(1, "Shop Ltd", last="2026-12-20"), ad(2, "Agency Inc", last="2026-12-29"), ad(3, "Shop Ltd", last="2026-11-01")]
        result = self.run_list(lambda q, _: found(ads, 100, 200) if q["domain"] == "shop.example" else found([]), ["shop.example", "quiet.example"])
        self.assertEqual(result.returncode, 0, result.stderr)
        shop, quiet = self.rows()
        self.assertEqual([shop[name] for name in ("website", "has_ads", "ads_min", "ads_max", "last_shown", "advertisers")],
                         ["shop.example", "yes", "100", "200", "2026-12-29", "Shop Ltd; Agency Inc"])
        self.assertIn("domain=shop.example", shop["link"])
        self.assertEqual([quiet[name] for name in ("website", "has_ads", "ads_min", "last_shown", "advertisers")], ["quiet.example", "no", "", "", ""])
        self.assertIn("1 of 2 websites have ads", result.stdout)

    def test_cleans_the_list_and_asks_for_each_website_once(self):
        lines = ["\ufeffhttps://www.Shop.example/about?x=1", "shop.example", "", "# a note", "two.example,Second Ltd", "not a website", "10.0.0.1", "http://three.example:8080"]
        result = self.run_list(lambda *_: found([]), lines)
        self.assertEqual(self.asked(), ["shop.example", "two.example", "three.example"])
        self.assertIn("not a website", result.stderr)
        self.assertIn("10.0.0.1", result.stderr)

    def test_a_second_run_asks_only_for_what_is_missing(self):
        self.run_list(lambda q, _: BUSY if q["domain"] == "two.example" else found([]), ["one.example", "two.example", "three.example"])
        self.assertEqual([row["website"] for row in self.rows()], ["one.example", "three.example"])
        result = self.run_list(lambda *_: found([ad(1)]), ["one.example", "two.example", "three.example"])
        self.assertEqual(self.asked(), ["two.example"])
        self.assertEqual([row["website"] for row in self.rows()], ["one.example", "three.example", "two.example"])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_failed_website_is_named_and_the_run_is_not_a_success(self):
        result = self.run_list(lambda q, _: BUSY if q["domain"] == "two.example" else found([]), ["one.example", "two.example"])
        self.assertEqual(result.returncode, 1)
        self.assertIn("two.example: Google did not answer.", result.stderr)
        self.assertIn("Run the same command again", result.stderr)

    def test_stops_after_three_failures_in_a_row(self):
        result = self.run_list(lambda *_: BUSY, [f"site{n}.example" for n in range(9)])
        self.assertEqual(len(self.server.calls), 3)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.rows(), [])

    def test_websites_that_the_api_refuses_do_not_stop_the_run(self):
        refused = 400, {}, {"success": False, "message": "domain is not valid"}
        self.run_list(lambda q, _: found([]) if q["domain"] == "good.example" else refused, ["a1.example", "a2.example", "a3.example", "a4.example", "good.example"])
        self.assertEqual([row["website"] for row in self.rows()], ["good.example"])

    def test_stops_when_the_api_refuses_every_website(self):
        self.run_list(lambda *_: (400, {}, {"success": False, "message": "region is not valid"}), [f"site{n}.example" for n in range(30)])
        self.assertEqual(len(self.server.calls), 10)

    def test_a_missing_line_end_does_not_cost_the_next_answer(self):
        self.run_list(lambda *_: found([]), ["one.example"])
        with open(self.out, "rb") as file:
            whole = file.read()
        with open(self.out, "wb") as file:
            file.write(whole.rstrip(b"\r\n"))
        self.run_list(lambda *_: found([]), ["one.example", "two.example"])
        self.assertEqual([row["website"] for row in self.rows()], ["one.example", "two.example"])
        self.run_list(lambda *_: found([]), ["one.example", "two.example"])
        self.assertEqual(self.server.calls, [])

    def test_a_damaged_line_stops_the_run_before_the_first_call(self):
        self.run_list(lambda *_: found([ad(1, "Shop, Ltd")]), ["one.example"])
        with open(self.out, "rb") as file:
            whole = file.read()
        for cut in (b"Shop, L", b"yes", b"one.exam"):
            with open(self.out, "wb") as file:
                file.write(whole[: whole.index(cut) + len(cut)])
            result = self.run_list(lambda *_: found([]), ["one.example", "two.example"])
            self.assertEqual((result.returncode, self.server.calls), (1, []), cut)
            self.assertIn("Row 2", result.stderr)

    def test_an_empty_list_with_a_total_is_not_a_no(self):
        result = self.run_list(lambda *_: found([], 100, 200), ["one.example"])
        self.assertEqual((result.returncode, self.rows()), (1, []))

    def test_points_out_a_subdomain_without_ads(self):
        subdomains = ["shop.brand.example", "shop.ibm.com", "shop.bmw.de", "shop.nike.co.uk", "blog.example.com.au"]
        others = ["brand.co.uk", "brand.com.au", "brand.example", "ibm.com"]
        result = self.run_list(lambda q, _: found([ad(1)]) if q["domain"] == "blog.other.example" else found([]), subdomains + others + ["blog.other.example"])
        self.assertEqual([line.split()[3] for line in result.stdout.splitlines() if "main website" in line], [f"{name}" for name in subdomains])

    def test_an_empty_row_is_not_damage(self):
        self.run_list(lambda *_: found([]), ["one.example"])
        with open(self.out, "a", encoding="utf-8") as file:
            file.write("\n,,,,,,,\n")
        self.assertEqual(self.run_list(lambda *_: found([]), ["one.example", "two.example"]).returncode, 0)
        self.assertEqual([query["domain"] for query, _ in self.server.calls], ["two.example"])

    def test_says_what_to_do_after_each_kind_of_stop(self):
        lines = [f"site{n}.example" for n in range(12)]
        self.assertIn("Check --region", self.run_list(lambda *_: (400, {}, {"message": "region is not valid"}), lines).stderr)
        self.assertNotIn("Check --region", self.run_list(lambda *_: (401, {}, {"message": "The key is wrong."}), lines).stderr)

    def test_leaves_out_an_ending_that_the_api_refuses(self):
        self.run_list(lambda *_: found([]), ["one.xn--p1ai", "two.example"])
        self.assertEqual(self.asked(), ["two.example"])

    def test_a_folder_that_cannot_be_written_is_a_sentence(self):
        folder = os.path.join(self.folder.name, "closed")
        os.mkdir(folder, 0o500)
        self.addCleanup(os.chmod, folder, 0o700)
        result = self.run_list(lambda *_: found([]), ["one.example"], "--out", os.path.join(folder, "a.csv"))
        self.assertEqual(self.server.calls, [])
        self.assertTrue(result.stderr.startswith("Failed: "), result.stderr)

    def test_a_finished_list_is_a_success(self):
        self.run_list(lambda *_: found([]), ["one.example"])
        self.assertEqual(self.run_list(lambda *_: found([]), ["one.example"]).returncode, 0)

    def test_asks_for_no_more_than_the_limit(self):
        result = self.run_list(lambda *_: found([]), [f"site{n}.example" for n in range(5)], "--limit", "2")
        self.assertEqual(len(self.server.calls), 2)
        self.assertIn("3 websites are left", result.stderr)

    def test_another_country_is_another_question(self):
        self.run_list(lambda *_: found([]), ["one.example"])
        self.run_list(lambda *_: found([]), ["one.example"], "--region", "US")
        self.assertEqual(self.server.calls[0][0], {"domain": "one.example", "region": "us"})
        self.assertEqual([row["region"] for row in self.rows()], ["", "us"])

    def test_does_not_add_to_a_file_that_is_something_else(self):
        self.write("name,phone\nA,1\n")
        result = self.run_list(lambda *_: found([]), ["one.example"])
        self.assertEqual(self.server.calls, [])
        self.assertEqual(result.returncode, 1)
        with open(self.out, encoding="utf-8") as file:
            self.assertEqual(file.read(), "name,phone\nA,1\n")

    def test_a_name_cannot_run_as_a_formula(self):
        self.run_list(lambda *_: found([ad(1, "=1+1")]), ["one.example"])
        self.assertEqual(self.rows()[0]["advertisers"], "'=1+1")


if __name__ == "__main__":
    unittest.main()
