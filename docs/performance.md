# Performance

T-411's check is "Lighthouse mobile performance measured and recorded" (DISC-01,
DISC-02, NFR-001). This page records the measurements and how to repeat them. The
decisions behind the numbers are in [ADR 0066](adr/0066-landing-page-photos-and-first-load.md).

## The landing page, Lighthouse mobile

| | Before T-411 | After T-411 |
| --- | --- | --- |
| Performance score | 74 | **87** (runs: 87, 88, 87) |
| First Contentful Paint | 0.9 s | 0.9 s |
| Largest Contentful Paint | 4.2 s | 3.5 s |
| Total Blocking Time | 465 ms | 216 ms |
| Cumulative Layout Shift | 0.024 | 0.005 |
| Speed Index | 1.1 s | 1.1 s |
| Bytes transferred | 447 KB | 588 KB |
| Largest element | the headline | the hero photo |

- **Before** is the minimal landing page (T-132), built at commit `d76cd97` (T-408).
  It was measured once.
- **After** is T-411's build, measured three times. Each figure is the median of the
  three runs.

What changed:

- **Less script to run.** The first script went from 972 KB (298 KB compressed) to
  624 KB (196 KB). Every signed-in page, and the date picker's calendar, now load when
  first needed. Total Blocking Time halved.
- **A different largest element.** Before, it was the headline, drawn once the whole
  script had run. Now it is the hero photo: 54 KB, the 720 px portrait WebP. The photo
  is drawn sooner than the old headline was, because the script it waits for is smaller.
- **More bytes, from the photos.** The hero and the three card photos add 237 KB.
  The scripts are 97 KB smaller. (A KB here is 1,000 bytes, as Vite counts them.)

Where the time goes now, from the insights of the median run:

- **The browser finds the hero photo only after the script runs.** Lighthouse's
  "LCP request discovery" fails on "discoverable in the initial document". Before
  the request starts, the load waits 231 ms (unthrottled trace). ADR 0066 says why the
  photo isn't preloaded.
- **The stylesheet blocks the first paint.** Lighthouse estimates the saving at 290 ms.

### With a slow API

No API runs on the machine that measured. The page's two API calls (the session
refresh and the trip limits) failed at once with 502, and the page showed what a
signed-out visitor sees. A second test used a stand-in API that answered every call
after 400 ms, the refresh with 401. One run gave:

- score 88;
- Largest Contentful Paint 3.4 s;
- Cumulative Layout Shift 0.006.

"Try the demo" appears when the refresh answers, and it moves the section below it
down. That shift is the 0.006.

## Environment

- **Lighthouse 13.9.1**, run through `npx`, so it isn't a dependency.
  - Mobile form factor: a 412 × 823 screen at 1.75× density.
  - Simulated throttling: 150 ms round trip, 1.6 Mbit/s, CPU 4× slower.
  - Headless Chrome 159 on Linux.
  - Lighthouse's benchmark index was 1473 to 1523 on the measuring machine.
- **The production build, served by `vite preview`.**
  - It sends the web image's security headers, CSP included (`vite.config.ts`).
  - It compresses the scripts and styles. Since T-411 the web image does too (nginx,
    `location /assets/`). Before that, nginx compressed nothing, and a deployment
    would have sent the 624 KB script whole. CI's header check
    (`scripts/check-headers.mjs`) now fails if nginx sends the script uncompressed.
- **When:** measured on 2026-12-26.

## How to repeat

```sh
cd apps/web
npm run build
npx vite preview --port 4180 --strictPort --host 127.0.0.1 &
for n in 1 2 3; do
  npx --yes lighthouse@13.9.1 http://127.0.0.1:4180/ --only-categories=performance \
    --chrome-flags="--headless=new" --output=json --output-path=/tmp/landing-$n.json --quiet
done
```

- **Chrome.** Lighthouse finds Chrome itself. If it can't, set `CHROME_PATH`, for
  example `CHROME_PATH=/usr/bin/google-chrome`.
- **Reading the runs.** Take the median of each figure. The score moves by a point or
  two between runs. Each JSON report holds the figures under `audits`
  (`largest-contentful-paint`, `total-blocking-time` and so on).
- **For the HTML report,** use `--output=html` in place of `--output=json`.
- **After a rebuild,** restart `vite preview`, which serves the files it found at start.
- **A deployment** can be measured the same way, with its own address in place of
  `http://127.0.0.1:4180/`. Its figures will differ: a real API answers the session
  call, and the network is real.
