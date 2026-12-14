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
