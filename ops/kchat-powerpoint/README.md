# Named PowerPoint template repair — 2026-11-21

Snapshots of the installed KChat boundary and Craft helper. The original request
`avec le template amd1 ... un comparatif` incorrectly disabled template selection.
Only a comparison of templates now suppresses implicit selection. Owner and
conversation scope, explicit removal and unknown-reference handling are retained.

PPTX delivery checks real dimensions, named layouts, reachable original media
hashes, visible master shapes and non-empty content/comparison columns. These
structural checks complement rendered slide review; they do not prove numerical
accuracy, exact typography or absence of overlap.

The single-session Craft plan supports body_left/body_right for a two-column
add_slide by inspecting real placeholder IDs and calling set_text. Direct MCP
schemas remain unchanged. Plans use export(format=png), since render_slide's
inline image was silently discarded by the JSON runner. Compact inspect results
avoid repeated reads of several hundred lines. Read-only Craft discovery and
inspection no longer compress an entire private profile after every call;
mutations and periodic checkpoints keep their persistence behavior.

Required regression tests: ops/kchat-regression/tests/test_powerpoint_profile.py.
The original AMD1 fixture, customer chats, results, backups and deployment receipts
remain in the private experiments directory, outside this source archive.

The account-scoped kchat_vision wrapper now calls Hermes vision_analyze_tool with
a focused question, rather than forcing a full image description before the
question. Layout requests return a short JSON verdict; unassessable items stay
uncertain. Ownership checks and Hermes image/routing logic are retained.
Managed Python 3.14.9 tests reject a deliberately overlapping/clipped fixture
and accept a legible fixture. ops/kchat-regression requires this check before
any media generation or external send. No Hermes core files were modified.

The account vision wrapper now calls the existing auxiliary media helper with a focused prompt, instead of forcing a full description before the requested verdict. Good/bad synthetic layout fixtures are required in the actual managed Python runtime.

When a repaired same-named PPTX is exported twice in one turn, final chat attachments keep the latest version. Internal slide-N.png previews are omitted unless requested. All versions remain stored; distinct deck names and explicit multiple-version/preview requests are preserved. The actual chat route is covered by test_powerpoint_final_profile.py.

## Sources

The copies of KChat sources that accompanied this note were removed: they
duplicated files at the repository root (or in `integrations/` and
`plugins/kchat_account/`). The current versions live at the root; the original
snapshot remains available in the Git history.
