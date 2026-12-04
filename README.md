# Squelch

A guide to independent, listener-supported shows: what's live, what's new and
where to tune in. This folder is the whole site.

## What's here

| Path | What it is |
|---|---|
| `site/` | The website. `index.html` is the page. |
| `site/data/shows.json` | **The list of shows.** The one file you edit by hand. |
| `site/data/feed-data.js` | The listings the page reads. Written by the updater; don't edit. |
| `site/data/report.json` | The updater's notes on what worked and what to check. |
| `site/squelch.ics` | The "add to my calendar" file. Written by the updater. |
| `tools/topics.py` | The Crosstalk topic finder, used by the updater. |
| `tools/update.py` | The updater. Reads every show's feed and rewrites the files above. |
| `tools/make_sample.py` | Fills the site with made-up episodes so you can preview it offline. |
| `.github/workflows/update.yml` | Tells GitHub to run the updater twice an hour and publish the site. |

## Refresh the listings on your Mac

Double-click `Update Squelch.command`. The first time, macOS may refuse because
the file was downloaded: right-click it, choose Open, then Open again. It reads
every show's feed, saves what happened to `update-log.txt`, rebuilds the
one-file `Squelch.html` and opens the site.

## Look at it now

Open `site/index.html` in a browser. It ships with **made-up sample episodes**
(marked "[sample]") and a test tone for audio, so every feature can be tried.
The yellow "sample data" label in the header disappears after the first real update.

## Put it online (about 20 minutes, free)

1. Create a free account at github.com and make a new **public** repository
   called `squelch`.
2. On the repository page choose "uploading an existing file" and drag in
   everything from this folder, including the hidden `.github` folder.
   (On a Mac, press Cmd+Shift+. in Finder to show hidden folders.)
3. Go to Settings, then Pages. Under "Build and deployment", set Source to
   **GitHub Actions**.
4. Go to the Actions tab, pick "Update listings and publish" and press
   "Run workflow". After a minute or two the site is live at the address shown.
5. To use squelch.guide: in Settings, then Pages, enter `squelch.guide` as the
   custom domain. Then, where you bought the domain, add the DNS records GitHub
   lists on that page (four A records for the bare domain and a CNAME for
   `www`). Tick "Enforce HTTPS" once it is offered.

From then on GitHub reruns the updater twice an hour. Scheduled runs can lag by
several minutes, and GitHub pauses them if the repository has no activity for
60 days; pressing "Run workflow" starts them again.

## After the first real run: check the report

Open `site/data/report.json` (or read the log of the run in the Actions tab).

- `"ok": false` means a show's feed could not be found or read. That show is left
  off the site entirely until its feed works, so visitors never see an empty listing.
- `"check": "matched by name..."` means the updater guessed the show from its
  name. Compare `matched_title` with the show you meant. If it's wrong, paste the
  correct feed address into that show's `"feed"` in `shows.json`.

Ten of the 22 shows are currently matched by name only and need this check.

## Add, change or remove a show

Edit `site/data/shows.json`. Each show looks like this:

    {
      "id": "party-line",
      "name": "Party Line Show",
      "website": "https://www.partylineshow.com/",
      "support": "https://www.partylineshow.com/donate",
      "apple_id": "6829865760",
      "schedule": [ { "day": "sun", "time": "14:00", "tz": "America/New_York", "hours": 3 } ]
    }

- Only `id` and `name` are required. `id` is a short unique nickname with no spaces.
- `feed` is the show's RSS address. If you leave it out, the updater finds it
  from `apple_id` (the number at the end of the show's Apple Podcasts link), or
  failing that by name.
- `schedule` is the weekly live slot in US Eastern time, 24-hour clock. The page
  converts it to each visitor's own time and handles daylight saving. Leave it
  as `[]` for a show with no fixed slot; the page then shows the usual release
  day worked out from past episodes.
- To remove a show, delete its entry. Do this promptly if a host asks.

A show can also announce a one-off live episode in its own feed (a
"live item"); those appear on the schedule automatically, tagged "announced".

## Settings

At the top of `shows.json`, under `"site"`:

- `support_url`: your own donation link. The "support squelch" button stays
  hidden until this is filled in.
- `stream_page`: where the "listen on voidzero" button goes.
- `stream_status`: the address the page asks for "what's playing now". This is a
  best guess at Voidzero's status address and is **unconfirmed**. If it's wrong
  the panel simply shows a general line. Ask the Voidzero team for the right one.

## How the features work

- **On air.** In order: a show whose feed says it is live right now; a show in
  its scheduled slot; otherwise what the stream reports as playing.
- **Crosstalk.** Finds the people, places and things two or more shows talked
  about in the last two weeks, and where. It uses, in order of trust: chapter
  titles (from a chapters file, or timestamps typed into the show notes); what
  was actually said, from the show's published transcript; and mentions in the
  written notes. "Play all takes" runs through each show's take in turn. The
  logic lives in `tools/topics.py`. It matches names and words, not meaning, so
  it cannot tell that "the hack" and "the cyberattack" are one story.
- **The dial.** Lands on a named segment where a show has them, on the start of
  a sentence where it has a transcript, and otherwise somewhere in the middle of
  the latest episode. It moves on after about two and a half minutes.
- **Calendar.** `squelch.ics` holds every weekly live slot as a repeating event
  with a link back to the site.

## What has and hasn't been tested

Tested: the updater against made-up feeds, and the page in a browser at desktop
and phone sizes (schedule times, dial, topics, audio, no errors).

Not tested, because the build environment had no internet access: reading the
real feeds, the Apple lookups, the Voidzero "now playing" address, and the
GitHub workflow itself. Expect to fix a few things on the first real run.

## Before you announce it

- Tell the Voidzero team and the hosts. Offer to remove or correct any listing.
- Swap in your final hero image at `site/assets/hero.jpg` (2000 px wide or more).
- Delete `site/assets/sample-tone.wav` once real data is flowing.
