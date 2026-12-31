# Google Ads Transparency scraper

Save the Google ads of a company or website as a CSV file, and see which ones started since last time.

One Python file, no packages to install. It reads the public [Google Ads Transparency Center](https://adstransparency.google.com) through the [ScrapingRabbit API](https://scrapingrabbit.com/apis/google-ads-transparency), so you need no browser and no proxies.

## Use it

1. Get a free API key at [scrapingrabbit.com](https://scrapingrabbit.com/login): 1,000 credits, no card.
2. Run it with a website or an advertiser id:

```bash
export SCRAPINGRABBIT_API_KEY=your_key

python google_ads.py nike.com
python google_ads.py nike.com --region us --format text --pages 10
python google_ads.py nike.com --format text --text
python google_ads.py AR16735076323512287233 --out nike.csv
```

In PowerShell on Windows, set the key with `$env:SCRAPINGRABBIT_API_KEY="your_key"`.

It needs Python 3.9 or newer. On many Macs the command is `python3`. The result goes to `ads.csv` unless you set `--out`. An existing file with that name is replaced.

## See which ads are new

Keep the file of each run and compare the next one with it:

```bash
python google_ads.py nike.com --pages 10 --out monday.csv
python google_ads.py nike.com --pages 10 --out friday.csv --compare monday.csv
```

The second command also prints the ads that started after Monday's run, with their first day and a link. It only counts other ads that are not in `monday.csv`: they are older. Use the same region and format both times.

Ads come in order of last shown, so a new ad can be on a page you did not read. More `--pages` find more of them.

## What you get

| Column | Meaning |
| --- | --- |
| `creative_id`, `advertiser_id` | Google's ids of the ad and the advertiser |
| `advertiser` | Name of the advertiser |
| `format` | `text`, `image` or `video` |
| `domain` | Website the ad belongs to |
| `first_shown`, `last_shown` | When Google first and last showed the ad (UTC) |
| `total_days_shown` | Number of days it was shown |
| `image` | Address of a picture of the ad. Often empty for image and video ads |
| `link` | The ad in the Transparency Center |
| `headline`, `description`, `display_url` | The words of a text ad, only with `--text` |
| `text_status` | Only with `--text`: `read`, `unreadable`, or `not_checked` when there was no time for it |

An ad that has run for months is often one the company is happy with, so sort by `total_days_shown` first.

## Good to know

- A website can have ads from several advertisers: its country companies, agencies or shops. The `advertiser` column tells them apart. An advertiser id gives you only one.
- One page is one API call: up to 40 ads, 10 credits. The free credits are enough for about 4,000 ads.
- The script stops after 3 pages unless you set `--pages`, so a large advertiser does not use up your credits by accident.
- The Transparency Center does not show spend, clicks or keywords, so this script cannot either.
- Many text ads come as a picture. With `--text` the API reads the words from it. That takes longer (12 seconds for one page of 40 ads in our test), costs the same, and does not work for every ad: in that test 32 of 40 were read. Words in another script than Latin are not read.
- When there are too many calls a minute, the script waits as long as the API asks, up to 2 minutes, and goes on. At your daily limit it stops.
- When a page fails, the script saves the pages before it and says that the file is incomplete. When there is already a file with that name, it stays, and the pages go to `ads.incomplete.csv`.

No key yet? Look up one advertiser in the browser with the [free tool](https://scrapingrabbit.com/free-tools/google-ads-transparency).

## Test

```bash
python -m unittest discover tests
```

The tests use a small local server. They need no key and no internet.

## Licence

MIT
