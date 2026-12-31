#!/usr/bin/env python3
"""Find out which websites on a list have ads on Google: one line per website in a CSV file.

"yes" means that ads link to the website. They can come from others, so look at the advertisers too.

    export SCRAPINGRABBIT_API_KEY=...
    python who_advertises.py websites.txt
    python who_advertises.py websites.txt --region us --limit 500 --out us.csv

The file has one website per line. Needs Python 3.9 or newer, no packages, and google_ads.py in the same folder.
"""
import argparse
import csv
import io
import os
import re
import sys
import urllib.parse

from google_ads import ApiError, cell, check_out, checked_key, get

COLUMNS = ["website", "region", "has_ads", "ads_min", "ads_max", "last_shown", "advertisers", "link"]
WEBSITE = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
FAILURES_IN_A_ROW = 3
REFUSED_IN_A_ROW = 10
# "co" in example.co.uk: the name before it is the main website.
SHARED = {"ac", "asso", "co", "com", "edu", "go", "gob", "gouv", "gov", "govt", "ne", "net", "or", "org"}


def website_in(line):
    """ "https://www.Example.com/shop, Example Ltd" -> "example.com", or None when the line has no website. """
    text = re.split(r"[,;\t]", line, maxsplit=1)[0].strip().strip('"').lower()
    host = re.sub(r"^(?:https?://)?(?:www\.)?", "", text)
    host = re.split(r"[/?#:]", host, maxsplit=1)[0].rstrip(".")
    return host if WEBSITE.fullmatch(host) else None


def read_websites(path):
    websites, left_out = {}, 0  # A dict keeps the order and drops repeats.
    with open(path, encoding="utf-8-sig") as file:
        for line in file:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            website = website_in(line)
            if website:
                websites[website] = True
            else:
                left_out += 1
                print(f"Not a website, left out: {line.strip()[:80]}", file=sys.stderr)
    if left_out:
        print(f"{len(websites)} websites in the list, {left_out} lines left out.", file=sys.stderr)
    return list(websites)


def already_done(path):
    """The websites and regions that an earlier run saved in this file."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return set()
    with open(path, newline="", encoding="utf-8-sig") as file:
        text = file.read()
    first, *rows = csv.reader(io.StringIO(text, newline=""))
    if first != COLUMNS:
        sys.exit(f"{path} is not a file of this script. Choose another name with --out.")
    # A new line after half a line would be lost, and its website charged again in the next run.
    for number, row in enumerate(rows, 2):
        if not any(row):
            continue
        if len(row) != len(COLUMNS) or row[COLUMNS.index("has_ads")] not in ("yes", "no"):
            sys.exit(f"Row {number} of {path} is damaged. Delete it in a text editor and start again. Nothing was charged.")
    if not text.endswith("\n"):
        with open(path, "a", newline="", encoding="utf-8") as file:
            file.write("\r\n")
    return {(row[0], row[1]) for row in rows if any(row)}


def may_be_subdomain(website):
    """shop.nike.com and shop.nike.co.uk, but not nike.co.uk. Google lists the ads of nike.com only under nike.com."""
    parts = website.split(".")
    return len(parts) > (3 if len(parts[-1]) == 2 and parts[-2] in SHARED else 2)


def look_up(website, region, key):
    params = {"domain": website, **({"region": region} if region else {})}
    data = get("/google/ads-transparency/ads", params, key, "ads")
    ads = data["ads"]
    if not isinstance(ads, list) or (not ads and (data.get("total_ads_min") or data.get("next_page_token"))):
        raise ApiError("The answer has no ads but says that there are some. Try again later.")
    names = dict.fromkeys(str(ad["advertiser"]) for ad in ads if ad.get("advertiser"))
    return {
        "website": website,
        "region": region,
        "has_ads": "yes" if ads else "no",
        "ads_min": data.get("total_ads_min"),
        "ads_max": data.get("total_ads_max"),
        "last_shown": max((str(ad.get("last_shown") or "") for ad in ads), default="")[:10],
        "advertisers": "; ".join(names),
        "link": "https://adstransparency.google.com/?" + urllib.parse.urlencode({"region": region.upper() or "anywhere", "domain": website}),
    }


def main():
    parser = argparse.ArgumentParser(description="Find out which websites on a list have ads on Google.")
    parser.add_argument("file", help="a text or CSV file with one website per line")
    parser.add_argument("--region", default="", help="two-letter country code: only ads shown there, for example us")
    parser.add_argument("--limit", type=int, default=50, help="most websites to look up in this run, 10 credits each (default 50)")
    parser.add_argument("--out", default="advertisers.csv", help="file to write. Websites that are in it already are skipped (default advertisers.csv)")
    options = parser.parse_args()
    if options.limit < 1:
        sys.exit("--limit has to be 1 or more.")
    region = options.region.lower()
    try:
        key = checked_key(os.environ.get("SCRAPINGRABBIT_API_KEY"))
        websites = read_websites(options.file)
        check_out(options.out)
        done = already_done(options.out)
    except UnicodeDecodeError as error:
        sys.exit(f'Failed: a file is not saved as UTF-8. In Excel choose "CSV UTF-8". ({error})')
    except (ApiError, OSError, ValueError, csv.Error) as error:
        sys.exit(f"Failed: {error}")
    if not websites:
        sys.exit("No website found in the file.")
    missing = [website for website in websites if (website, region) not in done]
    if not missing:
        print(f"All {len(websites)} websites are in {options.out} already.")
        return

    now, failed, in_a_row, refused_in_a_row, answered, with_ads = missing[: options.limit], [], 0, 0, 0, 0
    is_new = not os.path.exists(options.out) or os.path.getsize(options.out) == 0
    # Each answer is saved at once, so a run that stops half way loses nothing.
    try:
        file = open(options.out, "a", newline="", encoding="utf-8-sig" if is_new else "utf-8")
    except OSError as error:
        sys.exit(f"Failed: {error}")
    with file:
        writer = csv.writer(file)
        if is_new:
            writer.writerow(COLUMNS)
        for number, website in enumerate(now, 1):
            try:
                row = look_up(website, region, key)
            except ApiError as error:
                failed.append(website)
                # One address that the API refuses says nothing about the next. Many in a row do: then the region is wrong.
                refused = getattr(error.__cause__, "code", None) in (400, 404, 422)
                refused_in_a_row = refused_in_a_row + 1 if refused else 0
                in_a_row += not refused
                print(f"{website}: {error}", file=sys.stderr)
                if refused_in_a_row == REFUSED_IN_A_ROW:
                    print(f"Stopped: the API refused {REFUSED_IN_A_ROW} in a row. Check --region, or take these websites off your list.", file=sys.stderr)
                    break
                if in_a_row == FAILURES_IN_A_ROW:
                    print(f"Stopped after {FAILURES_IN_A_ROW} failures in a row.", file=sys.stderr)
                    break
                continue
            in_a_row = refused_in_a_row = 0
            answered += 1
            with_ads += row["has_ads"] == "yes"
            writer.writerow([cell(row[column]) for column in COLUMNS])
            file.flush()
            hint = "  (look up the main website too)" if row["has_ads"] == "no" and may_be_subdomain(website) else ""
            print(f"{number} of {len(now)}  {website}  {row['has_ads']}{hint}", flush=True)

    print(f"{with_ads} of {answered} websites have ads. Saved to {options.out}")
    left = len(missing) - answered
    if left and not failed:
        print(f"{left} websites are left. Run the same command again, or set a higher --limit.", file=sys.stderr)
    if failed:
        sys.exit(f"{left} websites have no answer yet. Run the same command again: it asks only for those.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Every finished website is saved. Run the same command again for the rest.")
