# ADR 0066: The full landing page, its photos and the first load

- Status: accepted
- Date: 2026-12-26
- Related: blueprint §15 S1, §8.6 (launch destinations), DISC-01, DISC-02, DATA-11,
  NFR-001; task T-411; ADRs 0024 (minimal landing page), 0039 (security headers),
  0049 (descriptions and photos), 0064 (motion)

## Context

S1 in full is "Full-bleed destination image with serif headline; compact search
(where, when, who, budget); How it works (3 steps); feature strip; destination grid;
'Try the demo' button; footer." DISC-02 asks for curated destination cards for the
launch destinations, with licensed images. DATA-11 allows Wikimedia Commons images only
when the file's licence is on the allowlist, with the attribution stored and shown.
NFR-001 asks for lazy-loaded images and route-level code splitting. T-411's check:
"Lighthouse mobile performance measured and recorded".

Before T-411 the whole app was one script, 972 KB (298 KB compressed), and Lighthouse
mobile gave the landing page 74.

## Decision

- **Photos are copies of Commons files, cropped and resized, served with the app.**
  Stop photos (ADR 0049) are linked from `upload.wikimedia.org` because they change
  with every plan. The landing page's four photos never change, so the build carries
  them: cropped to their frames, as WebP at the widths the layout uses, and cached for a
  year with the other built files. The first page a visitor sees asks no other site for
  anything.
  - Each file was checked through the Commons API (`extmetadata`), and its licence
    passes the same allowlist as stop photos (`allowedLicence`, ADR 0049). All four
    are CC BY-SA, 3.0 or 4.0.
  - The credit is stored with the photo in `features/landing/destinations.ts`: author,
    licence, licence address and Commons page. It is shown beside the photo as "Photo
    (cropped): author, licence", with the author linked to the Commons page and the
    licence to its text. "Cropped" names the change, as CC BY-SA asks. The crops are
    adaptations, so they keep the original's licence. The About page names Commons.
  - The landscape crops are 16:9 for the hero (768, 1280 and 1920 px wide) and 4:3
    for the cards (400 and 800 px). The hero also has a 3:4 crop for phones (480 and
    720 px), centred on the towers. WebP quality is 58 for the hero, which sits under
    a dark gradient, and 66 for the cards. No EXIF is kept. The 11 files come to 604 KB.
- **The hero is the Helix Bridge and Marina Bay at night** (Diego Delso, CC BY-SA 4.0).
  Its dark sky and water keep the white headline and the search form readable without
  a heavy overlay, and the place is one of the launch destinations. The Kolkata and
  Jaipur photos are bright daytime facades under a pale sky, which white text would
  need a dark overlay to sit on.
- **The destination grid is the three launch destinations**, in §8.6's order: Kolkata,
  Jaipur, Singapore. Each card shows the Curated badge (the coverage tier's own label),
  and the whole card links to Create Trip with the destination filled in, as the search
  hand-off does (ADR 0024). The credit sits above that link, so its own links stay
  clickable.
- **Signed-in pages load when first opened** (NFR-001). They are `React.lazy` in
  `app/lazy-pages.tsx`. The landing, sign-in and footer pages stay in the first script,
  because visitors arrive there. One `Suspense` boundary, inside `MotionRoot`, shows
  the page-loading state.
- **The calendar loads when the date field is first pointed at or focused.** Until a
  traveller opens it, the field needs none of its code.
- **The hero photo is fetched first and the card photos when needed.** The hero `<img>`
  has `fetchpriority="high"` and is not lazy, because it is the page's largest element.
  The cards' photos are `loading="lazy"`.
- **No preload of the hero in `index.html`.** A preload would let the browser start the
  photo before the script runs. But one `index.html` serves every route, so a deep link
  (a shared trip opened on a phone) would download the hero for nothing. And the CSP's
  `script-src 'self'` rules out an inline script that could limit it to `/`. The cost
  is in the measurement: the browser finds the photo only after the script has run.
- **nginx compresses the built scripts and styles** (`gzip` in `location /assets/`).
  Measuring found that the web image compressed nothing, while `vite preview`, where
  Lighthouse ran, compresses everything. API answers stay uncompressed. A compressed
  answer that holds a secret next to text someone else chose can give the secret away
  by its length (BREACH), and API answers hold tokens. CI's header check
  (`scripts/check-headers.mjs`) confirms that nginx sends the script compressed.

## Consequences

- Lighthouse mobile performance went from 74 to 87, the median of three runs.
  `docs/performance.md` has the figures, the environment and how to repeat the runs.
  Lighthouse runs through `npx`, so nothing is added to `package.json`.
- The first script is 624 KB (196 KB compressed), down from 972 KB (298 KB). The
  calendar, the itinerary workspace and the map each load with the page that uses them.
- The photos add 237 KB on a phone, 54 KB of it the hero. The cards' photos are lazy,
  but on a phone they sit close enough to the first screen that Chrome fetches them
  at once.
- Opening a signed-in page for the first time waits for its script, with the loading
  state showing. Later visits use the cached copy.
- A new launch destination needs its card photo picked, checked and credited by hand,
  like these four. The landing test checks every credit against the allowlist and the
  Commons address.
- The largest remaining delay is the hero photo, found only after the script runs.
  Server-side rendering of the landing page, or a preload limited to `/` that the CSP
  allows (for example, set by nginx in a `Link` header for `/` only), would shorten it.
  Neither is done.
