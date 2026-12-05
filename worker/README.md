# Voice notes ("Break squelch") — shelved

Status: built and tested locally on 5 December 2026, never published. Shelved by choice because the idea sits
too close to another show's format. Nothing here is live and the site does not show any of it.

## What exists

- `src/index.js` — the program that would run on Cloudflare. It receives a listener's recording, keeps it private,
  makes a rough transcript, and serves the review page's data to whoever holds the review password.
- `src/review.html` — the private review page: listen, approve or reject, and set the running order.
- `wrangler.toml` — its settings. Storage is the Cloudflare KV namespace `squelch-voice-notes`
  (id `81379f3de81c4e8cb434ad1ef8d8a7e2`), which exists in the Cloudflare account and is empty.
- `../.github/workflows/notes.yml` — publishes the program to Cloudflare. It does nothing without its secrets.
- On the site: the "open mic" section in `site/index.html`, its script in `site/assets/app.js` and styles in
  `site/assets/style.css`. It stays hidden while `notes_url` in `site/data/shows.json` is empty.

## Not built

- The "publish edition" step that joins approved notes into one episode with its own podcast feed.
- Any test on Cloudflare itself. The transcript step in particular has only been tested with a stand-in.

## To pick it up again

1. Add two repository secrets on GitHub: `CLOUDFLARE_API_TOKEN` (Cloudflare template "Edit Cloudflare Workers")
   and `REVIEW_PASSWORD` (any long password).
2. Run the "Publish the voice-notes program" workflow. Its log prints the program's address.
3. Put that address in `notes_url` in `site/data/shows.json`. The recorder then appears on the site.
4. The review page is that address followed by `/review`.

## To remove it for good

Delete this folder, `notes.yml`, the "open mic" section and its script and styles, and the KV namespace in Cloudflare.
