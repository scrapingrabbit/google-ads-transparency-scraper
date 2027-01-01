#!/usr/bin/env python3
"""Save the Google ads of a company or website from the Google Ads Transparency Center as a CSV file.

    export SCRAPINGRABBIT_API_KEY=...
    python google_ads.py nike.com
    python google_ads.py nike.com --region us --format text --pages 10
    python google_ads.py nike.com --format text --text
    python google_ads.py nike.com --out today.csv --compare last-week.csv

Needs Python 3.9 or newer and no packages.
"""
import argparse
import csv
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "google-ads-transparency-example"
COLUMNS = ["creative_id", "advertiser_id", "advertiser", "format", "domain", "first_shown", "last_shown", "total_days_shown", "image", "link"]
TEXT_COLUMNS = ["headline", "description", "display_url", "text_status"]

# ---- Calling the API: this part is the same in all our examples. ----
# The variable is only for the tests. Your key is sent to the address in it, so do not set it.
API = os.environ.get("SCRAPINGRABBIT_API_URL", "https://api.scrapingrabbit.com/v1")
MAX_WAITS = 5
LONGEST_WAIT = 120  # seconds


class ApiError(Exception):
    """The API could not answer. The text says why."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib follows a redirect and sends the key along. This stops it: a redirect is an error."""

    def redirect_request(self, *_):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def checked_key(key):
    key = (key or "").strip()
    if not key:
        raise ApiError("Set SCRAPINGRABBIT_API_KEY first. A free key: https://scrapingrabbit.com/login")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        raise ApiError("The API key contains a character that no key has. Copy it again.")
    return key


def get(path, params, key, field):
    """One API call. `field` has to be in the answer. When the API asks for a short wait, it waits and tries again."""
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    waits = 0
    while True:
        request = urllib.request.Request(url, headers={"x-api-key": key, "User-Agent": USER_AGENT})
        try:
            with OPENER.open(request, timeout=90) as response:
                data = json.load(response)["data"]
            if None in data[field]:  # This is a TypeError by itself when the field is null.
                raise TypeError(field)
            return data
        except urllib.error.HTTPError as error:
            wait = error.headers.get("Retry-After", "")
            # After the daily limit the wait lasts until midnight UTC. Then the message helps more.
            if error.code in (429, 503) and wait.isdecimal() and int(wait) <= LONGEST_WAIT and waits < MAX_WAITS:
                waits += 1
                print(f"Waiting {wait} s, as the API asks.", file=sys.stderr)
                time.sleep(int(wait))
                continue
            raise ApiError(message_of(error)) from error
        except (OSError, http.client.HTTPException) as error:
            raise ApiError(f"The connection failed: {error}") from error
        except (ValueError, KeyError, TypeError) as error:
            raise ApiError("The answer is not the JSON that was expected.") from error


def message_of(error):
    try:
        return json.load(error)["message"]
    except Exception:  # Whatever is wrong with the text of an error, its number is enough.
        return f"HTTP {error.code}"


# ---- End of the part that is the same. ----


def pages_of(target, key, region=None, ad_format=None, pages=3, text=False):
    """Yields the ads of a domain or an advertiser id as lists of up to 40. One page is one API call."""
    params = {"advertiser_id" if re.fullmatch(r"AR[0-9]{15,25}", target) else "domain": target}
    if region:
        params["region"] = region
    if ad_format:
        params["format"] = ad_format
    if text:
        params["text"] = "true"
    for page in range(1, pages + 1):
        data = get("/google/ads-transparency/ads", params, key, "ads")
        yield data["ads"]
        token = data.get("next_page_token")
        if not token:
            return
        if page == pages:
            print(f"Stopped after {pages} page{'' if pages == 1 else 's'}, there are more. Use --pages to read further.", file=sys.stderr)
            return
        params["page_token"] = token


def cell(value):
    """Advertisers write their own names. A leading = + - @ would run as a formula in a spreadsheet."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def check_out(path):
    """Calls cost credits, so find out before the first one whether the file can be written."""
    folder = os.path.dirname(path) or "."
    if not os.path.isdir(folder):
        sys.exit(f"There is no folder {folder}")
    if os.path.exists(path):
        open(path, "a").close()


def with_words(ad):
    """The words of an ad come as one object, or null when they could not be read. In the file they are columns."""
    return {**(ad.get("text") or {}), **ad}


def write_csv(path, ads, columns):
    # Excel needs the mark that utf-8-sig puts at the start, or it shows é as Ã©.
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows([cell(ad.get(column)) for column in columns] for ad in map(with_words, ads))


def read_old(path):
    """The ids in an earlier file, and the last moment it knows about."""
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        for column in ("creative_id", "last_shown"):
            if column not in (reader.fieldnames or []):
                sys.exit(f"{path} has no {column} column")
        rows = list(reader)
    return {row["creative_id"] for row in rows}, max((row["last_shown"] or "" for row in rows), default="")


def main():
    parser = argparse.ArgumentParser(description="Save the Google ads of a company or website as a CSV file.")
    parser.add_argument("target", help="a domain like nike.com, or an advertiser id like AR16735076323512287233")
    parser.add_argument("--region", help="two-letter country code: only ads shown there, for example us")
    parser.add_argument("--format", choices=["text", "image", "video"], help="only this kind of ad")
    parser.add_argument("--text", action="store_true", help="also save the words of text ads (slower)")
    parser.add_argument("--pages", type=int, default=3, help="most pages to read, 40 ads each (default 3)")
    parser.add_argument("--out", default="ads.csv", help="file to write, an existing one is replaced (default ads.csv)")
    parser.add_argument("--compare", metavar="OLD.csv", help="an earlier file: print the ads that started after it")
    options = parser.parse_args()
    if options.pages < 1:
        sys.exit("--pages has to be 1 or more.")
    try:
        key = checked_key(os.environ.get("SCRAPINGRABBIT_API_KEY"))
        check_out(options.out)
        # Read before writing: --out may be the same file.
        old_ids, old_end = read_old(options.compare) if options.compare else (set(), "")
    except (ApiError, OSError, ValueError) as error:
        sys.exit(f"Failed: {error}")

    ads, pages_read, failure = {}, 0, None
    try:
        for page in pages_of(options.target, key, options.region, options.format, options.pages, options.text):
            pages_read += 1
            # Ads can move between pages while we read, so an ad may come twice.
            ads.update((ad["creative_id"], ad) for ad in page)
    except (ApiError, KeyError) as error:
        failure = f"Failed: {error}"
    if not ads:
        sys.exit(failure or "No ads found. Check the spelling or the region.")
    out = options.out
    if failure and os.path.exists(out):
        # Half a run must not replace a whole one.
        out = os.path.splitext(out)[0] + ".incomplete.csv"
        failure += f"\n{options.out} stays as it was."
    try:
        write_csv(out, ads.values(), COLUMNS + TEXT_COLUMNS if options.text else COLUMNS)
    except OSError as error:
        sys.exit(f"Failed: {error}")
    print(f"{len(ads)} ads saved to {out}")

    if options.compare:
        unknown = [ad for number, ad in ads.items() if number not in old_ids]
        new = [ad for ad in unknown if (ad.get("first_shown") or "") > old_end]
        print(f"{len(new)} new since {options.compare}")
        for ad in new:
            print(f"  {ad['first_shown'][:10]}  {ad.get('format')}  {ad.get('link')}")
        print(f"{len(unknown) - len(new)} not in the old file, but older")
    if failure:
        sys.exit(f"{failure}\n{out} is incomplete, {pages_read} pages read.")


if __name__ == "__main__":
    main()
