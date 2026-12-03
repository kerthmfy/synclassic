# Cover Flow Removal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove Cover Flow entirely so the iPod Albums page is grid-only, with no dead code, tests, or documentation left behind.

**Architecture:** `AlbumsPage` owns the view switch today; strip it to a single `AlbumGrid` plus the songs table, delete `coverflow.py`, and delete every test and guide entry that refers to it. The grid's existing `album_chosen` signal and `filter()` keep the page working.

**Tech Stack:** Python 3.11+, PySide6, pytest (offscreen GUI).

**Spec:** `docs/superpowers/specs/2026-12-03-coverflow-removal-design.md`

## Global Constraints

- Albums page remains a `QSplitter` with the grid on top and `SongTable` underneath; stretch factors 3 and 2.
- No `CoverFlow`, `show_view`, `view_buttons`, or `self.flow` reference may remain in `src/`.
- `CLAUDE.md` is Kerth's private handoff: do not edit or commit it.
- Tests offscreen with `QT_QPA_PLATFORM=offscreen`; no network or real iPod.
- The assistant does not commit. Any commit is Kerth's: `kerthmfy`, no `Co-Authored-By` or other trailers.

## Review Focus

- **Albums page still draws and the grid still filters after the switch is removed** — pinned in Task 1's `test_albums_page_is_grid_only`.
- **No other code calls `show_view` or touches `albums_page.flow`** — `main_window.py` must keep working; pinned by the full suite plus the grep in Task 1 Step 5.
- **No import of the deleted module survives** — pinned by the grep in Task 1 Step 5.
- **The window still fits at 900×560** — existing `tests/test_window_layout.py` runs in the full suite.
- **Guide and spec/plan files do not promise a view that no longer exists** — pinned by the grep in Task 2 Step 2.

---

### Task 1: Grid-only Albums page and code deletion

**Files:**
- Modify: `src/synclassic/gui/ipod_views.py:375-424`
- Modify: `tests/test_gui.py` (replace the four Cover Flow tests with one grid test)
- Modify: `tests/test_milkdrop.py` (delete its Cover Flow test)
- Delete: `src/synclassic/gui/coverflow.py`
- Delete: `docs/superpowers/specs/2026-12-03-coverflow-soft-swipe-design.md`
- Delete: `docs/superpowers/plans/2026-12-03-coverflow-soft-swipe.md`

**Interfaces:**
- Consumes: `AlbumGrid` (`model_`, `albums`, `set_cover`, `filter`, `album_chosen`), `Contents`, `Album`, `Song`, `AlbumsPage.songs`.
- Produces: `AlbumsPage.grid`, `AlbumsPage.songs`, `AlbumsPage.set_contents`, `AlbumsPage.set_cover`, `AlbumsPage.filter`, `AlbumsPage._show_album` — the exact API `main_window.py` already uses.

- [ ] **Step 1: Replace the old Cover Flow page test with a grid-only test**

Replace `test_cover_flow_moves_and_shows_the_album` in `tests/test_gui.py` with `test_albums_page_is_grid_only`, using the same `Contents`/`Album`/`Song` setup. Assertions, in order:
  - `assert not hasattr(page, "flow")`, `assert not hasattr(page, "view_buttons")`, `assert not hasattr(page, "show_view")`.
  - `assert page.grid.model_.rowCount() == 3`.
  - `page.filter("Album 2")`; the only visible row is 2:
    `[row for row in range(3) if not page.grid.isRowHidden(row)] == [2]`.
  - `page.filter("")`, `page.set_cover(1, QImage(50, 50, QImage.Format.Format_RGB32))`.
  - `page.grab()` draws without errors.

- [ ] **Step 2: Run it to verify it fails**

Run: `QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_gui.py::test_albums_page_is_grid_only`
Expected: FAIL on `assert not hasattr(page, "flow")`.

- [ ] **Step 3: Strip `AlbumsPage` to grid-only**

In `src/synclassic/gui/ipod_views.py`, change the class docstring to describe covers shown as a grid with the chosen album's songs underneath. Remove the `CoverFlow` import, the `switch` button row and its `view_buttons`, the `QStackedWidget`, the `CoverFlow` instance and `current_changed` connection, and `show_view`. Add `self.grid` directly to `column` with stretch 1 and keep `self.songs` as the second splitter pane with the same stretch factors. In `set_cover`, `filter`, and `set_contents`, delete the `self.flow.*` calls. Keep `self.grid.album_chosen.connect(self._show_album)` and `_show_album` unchanged.

- [ ] **Step 4: Run the test to verify it passes**

Run: `QT_QPA_PLATFORM=offscreen python -m pytest -q tests/test_gui.py::test_albums_page_is_grid_only`
Expected: PASS.

- [ ] **Step 5: Delete the rest of Cover Flow and check for leftovers**

Delete `src/synclassic/gui/coverflow.py`. Delete `test_cover_flow_follows_a_swipe_and_glides_after_a_flick`, `test_cover_flow_ignores_momentum_from_a_soft_swipe`, and `test_cover_flow_keeps_momentum_for_a_deliberate_swipe` from `tests/test_gui.py`, and `test_cover_flow_keeps_only_a_few_covers_at_one_size` from `tests/test_milkdrop.py`. Delete the two untracked soft-swipe spec/plan files listed in Files. Run: `grep -rniE "coverflow|CoverFlow|show_view|view_buttons" src tests --include='*.py'` — expected: no matches.

- [ ] **Step 6: Run the full suite**

Run: `QT_QPA_PLATFORM=offscreen python -m pytest -q`
Expected: all tests pass (359 before deletion, five tests removed, one added → 355).

- [ ] **Step 7: Commit (Kerth only)**

Do not commit from the assistant. Leave the working tree for Kerth.

---

### Task 2: Guide cleanup

**Files:**
- Modify: `GUIDE.md:407,429-430`
- Delete: (already done in Task 1) the untracked soft-swipe spec/plan files

**Interfaces:**
- Consumes: nothing from Task 1 except its deletion result.
- Produces: guide text that matches the grid-only Albums page.

- [ ] **Step 1: Edit the guide**

Remove `, Cover Flow` from the Listening `<summary>` on line 407 and delete the `**Cover Flow**: ...` paragraph on lines 429-430, leaving the surrounding Mini Player, lyrics, visualizer, appearance and Virtual iPod entries intact.

- [ ] **Step 2: Verify no stale references**

Run: `grep -rniE "cover.?flow|show_view" GUIDE.md README.md docs/index.html src tests --include='*'`
Expected: no matches (`CLAUDE.md` is deliberately excluded).

- [ ] **Step 3: Commit (Kerth only)**

Do not commit from the assistant. Kerth commits the whole change as `kerthmfy`, with no co-author.
