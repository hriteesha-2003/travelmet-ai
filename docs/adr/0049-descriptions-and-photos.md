# ADR 0049: Descriptions and photos

- Status: accepted
- Date: 2026-12-24
- Related: blueprint DATA-03, DATA-11, §8, §8.9, §16.7; task T-207; ADR 0039

## Context

DATA-03 asks for a short description of each stop from Wikidata and Wikipedia, with
attribution and licence. DATA-11 asks for Commons photos, but only when the file's
licence is on the allowlist, and with the credit kept and shown. T-207's check is
that a photo whose licence isn't on the allowlist is never shown.

## Decision

- **Where it comes from.** `app/integrations/wiki.py` (`WikiSource.about(qid)`) takes
  the place's OSM `wikidata` tag. It reads the entity from Wikidata (the English
  Wikipedia title and the `P18` image), the article summary from Wikipedia's REST API,
  and the image's licence and author from Commons' `imageinfo` with `extmetadata`.
  - The excerpt is at most 600 characters, cut at the end of a sentence.
  - Results are cached for 30 days, and calls are spaced 0.2 s apart.
  - A place with no tag, or a lookup that fails, gets nothing: never a written blurb.
- **One allowlist, applied twice** (`app/core/licences.py`). It allows public domain,
  PD-\*, CC0, CC BY and CC BY-SA, any version. It refuses NC, ND, fair use, non-free,
  and anything blank or unrecognised.
  - The adapter drops a photo that fails it, or that has no author.
  - The `Photo` schema refuses it as well, so a stored version can't carry one. The
    schema also needs the URL on `upload.wikimedia.org` and the file page on
    `commons.wikimedia.org`.
  - The web page checks the licence and host again before it renders an `<img>`
    (defence in depth; `photos.ts`).
- **When.** The save step adds the facts to the stops it is saving. On a regeneration
  that means the target days only; kept days keep what they had. Nothing here reaches
  the Planner.
- **Shown.** The excerpt reads "Excerpt from Wikipedia · CC BY-SA 4.0", with a link to
  the article. The photo loads lazily, has alt text, and is credited with its author,
  its licence and a link to its Commons page.
- **CSP.** `img-src` gains `https://upload.wikimedia.org` (ADR 0039's process).

## Consequences

- Stops without a `wikidata` tag show no description or photo. That is honest, but
  many smaller places will have neither.
- Hotlinking from `upload.wikimedia.org` follows Wikimedia's guidance for reusers. The
  browser sends the origin only as the Referer.
- Wikimedia asks automated clients to identify themselves. The User-Agent names the
  app and, only if the operator sets one, a `CONTACT_EMAIL`.
- Not yet run against the live Wikimedia APIs. The tests mock them with respx.
