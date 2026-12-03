# Remove Cover Flow from Synclassic

Date: 2026-12-03

## Intent

The Cover Flow view on the iPod Albums page never felt fluid enough to Kerth on a trackpad, and
he does not think it is necessary. Remove it as a whole: the Albums page becomes grid-only, and no
Cover Flow code, tests, or documentation are left behind as dead weight.

## Goals

- The Albums page shows the album grid and the chosen album's songs, with no view switch.
- No Cover Flow source file, class, reference, test, or user-facing documentation remains.
- The rest of the app — including album-grid navigation, cover loading, filtering and the Virtual
  iPod — is unchanged.

## Non-goals

- Replacing Cover Flow with another view.
- Changing how the grid looks or behaves.
- Touching `CLAUDE.md` (Kerth's private handoff, never committed).
- Committing anything; any commit is Kerth's, under `kerthmfy` with no co-author.

## Anti-goals (would make this a failure)

- Leaving an unused `coverflow.py` module or unused methods in `AlbumsPage`.
- Leaving tests that import a deleted module, or guide text promising a view that no longer exists.
- Breaking the existing `test_window_layout.py` fit checks on the Albums page.

## Constraints

- PySide6 / Python 3.11+, same patterns as the surrounding GUI code.
- Tests run offscreen with `QT_QPA_PLATFORM=offscreen`; no real iPod or network.
- GUI acceptance: `AlbumsPage` still draws and its grid still chooses and filters albums.

## Approaches

1. **Full removal (chosen).** Delete the module, strip `AlbumsPage`, delete the tests and guide
   text. Clean end state, nothing dead; loses the option of a future retry, which Kerth accepts.
2. **Hide the toggle, keep the module.** Smaller diff but leaves dead code, which Kerth explicitly
   does not want — ruled out.
3. **Replace with a simpler 3D view.** Would add new code and a new thing to tune; not requested.

## Decided how

- `src/synclassic/gui/ipod_views.py`: in `AlbumsPage`, remove the Grid/Cover Flow button row, the
  `QStackedWidget`, the `CoverFlow` import/instance and its `current_changed` connection, the
  `show_view` method, and the `self.flow` calls in `set_cover`, `filter`, and `set_contents`. Keep
  the existing `column` layout with the grid added directly, and keep `_show_album` and the songs
  table. Update the class docstring.
- Delete `src/synclassic/gui/coverflow.py`.
- `tests/test_gui.py`: delete `test_cover_flow_moves_and_shows_the_album`,
  `test_cover_flow_follows_a_swipe_and_glides_after_a_flick`,
  `test_cover_flow_ignores_momentum_from_a_soft_swipe`, and
  `test_cover_flow_keeps_momentum_for_a_deliberate_swipe`.
- `tests/test_milkdrop.py`: delete `test_cover_flow_keeps_only_a_few_covers_at_one_size`.
- `GUIDE.md`: remove "Cover Flow" from the Listening `<summary>` and delete its paragraph.
- Delete the untracked spec/plan written earlier today for the Cover Flow soft-swipe work
  (`docs/superpowers/specs/2026-12-03-coverflow-soft-swipe-design.md` and
  `docs/superpowers/plans/2026-12-03-coverflow-soft-swipe.md`).

## Left to the builder

- Keep the Albums page layout tidy after removing the stacked widget (margins/spacing/stretch
  factors should match the previous grid-only appearance).
- Pick a small grid-level test that proves albums still choose and filter, so removal is covered
  by a live test rather than only by deleting old ones.
