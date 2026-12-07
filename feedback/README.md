# The feedback box

A small program on Cloudflare that receives notes from the Feedback box on squelch.guide and stores them in a
private database (`squelch-feedback`). It can only take notes in. Nothing can be read back through it.

- **Switching it on:** add a `CLOUDFLARE_API_TOKEN` secret to this repository (Cloudflare dashboard > My Profile >
  API Tokens > Create Token > "Edit Cloudflare Workers"), then run the "Turn on the feedback box" job under Actions.
  The job publishes the program, checks it answers and writes its address into `site/data/shows.json`
  (`site.feedback_url`). The box on the site stays hidden until that address is set.
- **Switching it off:** set `site.feedback_url` to `""` in `site/data/shows.json`.
- **What is kept for each note:** when it was sent, what it's about, the note, a contact if the sender gave one,
  and a scrambled code for the sender that changes daily (used only to cap one sender at 5 notes a day).
- **Limits:** 5 notes a day from one sender, 400 a day in all, 2,000 characters a note.
