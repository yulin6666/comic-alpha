# Free opening lettering

The 15 curated public opening pages use publication-only editions. The reader
uses the existing opening image route; catalogue covers, the saved storyboard,
branch choices, work manifests, and paid generation use the existing assets.
No user cast photo or generated edition is involved.

Each entry in `player/backend/opening_lettering.json` identifies an approved story and opening page, exact panel-script and art
SHA-256 digests, and the
five horizontal panel boundaries (including the original first/last rows).
The opening SVG shows every original pixel in order via five viewports of the
same untouched PNG, and typesets only the exact lines missing from that artwork.
The remaining lines are available in the reader's optional text transcript.
This release reviewed 115 lines and added 50 in nine openings. The other six
already display the relevant lines and are not typeset a second time.

If a future template revision changes its opening art or script, the image endpoint falls
back to the original rather than attaching stale text. For a new edition,
compare the immutable opening storyboard to the actually published page,
verify panel boundaries, and mark already-visible lines `typeset: false`.
Keep plot, dialogue wording, artwork, and choice IDs untouched. Check the
mobile image and transcript before publication.

## AI-redrawn opening assets

An approved opening redraw, when available, is served as WebP instead of the
fallback lettering SVG. `player/backend/opening_renders/manifest.json` pins its
generator model and SHA-256, alongside the source-art and source-script
digests. The server rechecks those bindings. An absent, mismatched, invalid, or
unapproved asset falls back safely. Only the free P01 media route uses these
files, not a catalogue cover, template, or paid edition.

Keep redraw candidates and casting references outside the repository until
review. Use original fictional adult designs, not customer photos or
third-party likenesses. For each public asset, check the visual order and
number of panels, dialogue against the storyboard, speech-balloon speaker
tails and readability, salient prop numbers/messages, and handheld layout.
The text transcript remains available for accessibility and text comparison.
