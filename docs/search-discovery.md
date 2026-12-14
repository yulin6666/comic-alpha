# Cast My Comic: search and AI discovery

The public search origin is `https://castmycomic.com`; the Railway hostname
remains accessible to preserve existing callbacks and workflows. Non-canonical
hosts publish the official canonical URL in HTML. Do not globally redirect
Railway or change OAuth/payment endpoints for SEO.

- `/` renders the public catalog and links.
- `/stories/<slug>` renders each published story's free introduction, cast,
  public opening image, choices, and transcript when available. Existing
  `/#episode/<slug>` links continue to work through client migration. Private
  data, later storyboards, and generation/payment operations are not included.
- `/how-it-works` answers practical questions for both readers and search
  systems. It uses facts about the product, not seeded reviews or guarantees.
- `/robots.txt` permits OpenAI's SearchBot and ordinary crawlers to access
  public pages and resources. It does not authorize private routes. The
  sitemap lists only live, canonical public pages; it does not imply indexing.
  This release does not change independent training-crawler policy.
- `X-Robots-Tag: noindex` excludes non-media API responses, private
  surfaces, and the old static app shell. Local HTML is not indexable.
- The public pages include titles, descriptions, canonical/share metadata,
  and visible-content structured data. No artificial ratings, crawlers-only
  copy, `llms.txt`, are needed.

## Site-owner checklist

1. In [Google Search Console](https://search.google.com/search-console/), add
   a **Domain** property for `castmycomic.com`. Copy its DNS TXT token into
   Spaceship at the root (`@`) without changing any other records. Click
   Verify.
2. Open **Sitemaps** and submit `https://castmycomic.com/sitemap.xml`.
   Inspect the homepage and one or two story URLs with URL Inspection after
   that. Search Console and search results update on Google's schedule.
3. Optionally [import the verified property into Bing Webmaster Tools](https://www.bing.com/webmasters/help/add-and-verify-site-12184f8b)
   or verify it separately. Verify the sitemap and review crawl/index status.
4. Once data arrives, compare queries, clicks, impressions, and landing pages.
   Put editorial effort into a few useful examples with real product outputs,
   not many near-duplicate keyword pages. AI citations and rankings are not
   guaranteed.

## Editorial pages, social cards and IndexNow
- `/comic-examples` compares three real openings and shows their actual first
  choices. `/photo-guide` answers casting questions before upload. Both link
  into the product without requiring sign-in or JavaScript to read.
- The sitemap lists public covers and first-page art under each story. The site
  uses 320-pixel WebP cover alternatives on small screens and 1200×630 JPEG
  social cards. Never use any user photo or generated private edition in them.
- IndexNow is a release notification for participating search engines, **not**
  a Google submission or a guarantee of indexing. Keep the verification-key
  value in Railway's `PANELPLAY_INDEXNOW_KEY`, never in Git or logs. After
  verifying a production release, set the same value in the running process
  environment and pass only new or changed public paths to:
  `python3 ops/search/notify-indexnow.py / /comic-examples /photo-guide`.
  The script rejects paths not listed in the live sitemap. Do not poll,
  re-submit unchanged pages on a schedule, or send private URLs.
