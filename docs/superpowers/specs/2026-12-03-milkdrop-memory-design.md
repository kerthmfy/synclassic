# MilkDrop: calmer, smaller, less memory

Date: 2026-12-03

## Intent

With MilkDrop active, memory climbs to about 1.44 GB and drops again once it stops (the existing
30-second page cleanup works). Kerth wants the visualizer calmer and lighter: remove decorative
animation, ship only a hand-picked set of the best, calm presets, and cap the render size.

## What we found

- The app's own process sits near 131 MB; the memory is in QtWebEngine's separate process.
- The page loads four preset packs at startup: 100 + 146 + 122 + 87 = **455 presets**, about
  2.4 MB of JavaScript that expands into shader/texture objects and stays for the page's lifetime.
- `fit()` sizes the canvas to `innerWidth * devicePixelRatio` by `innerHeight * devicePixelRatio`;
  on a Retina display that is a very large WebGL framebuffer. `pixelRatio` and `textureRatio` are 1.
- The page plays a drifting song-title animation (`launchSongTitleAnim`) and crossfades every
  preset change over 2.7 seconds; both are decorative.
- Audio is fed 30 times a second as a base64 JavaScript string, and `butterchurn.min.js` contains a
  `gl.readPixels`/`createImageData` path that matches Chrome's `getImageData` warning in the log.
- The preset `history` array gains one entry every 20 seconds and is never trimmed.

## Goals

- Much lower memory while MilkDrop is active — well under 1.44 GB on Kerth's Mac.
- A calm look: about 100 slow, soft presets — comparable in number to the old base pack, but
  hand-picked for calmness from all 455; no drifting song title, no crossfade between presets.
- Keep the essentials: presets change every 20 seconds, arrow/letter keys work, audio still reacts.

## Non-goals

- Measuring each knob separately first (Kerth chose the aggressive change).
- Removing MilkDrop, changing the bars visualizer, or disabling the 30-second hidden cleanup.
- Reworking the audio feed or butterchurn's own rendering path.
- Editing `CLAUDE.md`; committing (any commit is Kerth's, `kerthmfy`, no co-author).

## Anti-goals (would make this a failure)

- A visualizer that looks badly pixellated at normal window size.
- Losing the calm character by keeping frantic, high-motion presets.
- Shipping preset files the page never loads.

## Constraints

- PySide6 `QWebEngineView`, butterchurn 2.6.7, butterchurn-presets 2.4.7, WebGL 2.
- `pyproject.toml` bundles `resources/milkdrop/*` with a wildcard; removing files needs no edit there.
- Offscreen tests cannot measure GPU memory; Kerth checks on real hardware.

## Approaches

1. **Curated calm set + capped canvas (chosen).** Ship about 100 hand-picked calm presets — similar
   in count to the old base pack — drop the title animation and crossfade, cap the render buffer.
   Cuts the memory held by shader/texture objects while keeping plenty of variety; gives up 355
   mostly high-motion presets and some sharpness, which Kerth accepts.
2. **Keep the full base pack.** Only 100 presets, but the page still expands every one; less memory
   saved and no calm guarantee — declined.
3. **Measure first** with temporary switches — declined as too slow for this change.

## Decided how

- **Presets:** generate one small JS bundle containing **100 hand-picked calm presets** drawn from
  all four packs, then delete the four original preset packs. Selection: favour gentle names and
  known calm makers (Aderrasi, Martin, Geiss, ORB, Zylot); exclude high-motion names (nightmare,
  explosion, chaos, acid, toxic, madness, hyper, explosion, etc.). The exact list goes into the
  generated bundle and is reported to Kerth. If the objects cannot be serialized into a standalone
  module, fall back to loading the base pack and filtering to the chosen names at startup.
- **Decorative animation:** remove `launchSongTitleAnim` and the title plumbing (`song()` in the
  page, `MilkdropView.set_song`/`_send_title`, the call in `now_playing.py`); remove the label's
  fade timer so the preset name is just shown as text; automatic preset changes use blend `0`, and
  Space becomes the same as → (next preset). Keys and the 20-second timer stay.
- **Render size:** cap the canvas buffer at 1280×720 preserving aspect ratio (CSS still fills the
  view) and pass `textureRatio: 0.5` to `createVisualizer`.
- **History:** trim to the last 20 entries so it cannot grow without bound.

## Left to the builder

- Keep the cap and preset-change interval as named constants in the page script.
- Verify the generated preset bundle actually renders all 12 and that arrow/letter keys still work.
- Update `tests/test_milkdrop.py` if it asserts anything about the resource file list.
- Tell Kerth how many presets the final bundle holds (target 100) so he can swap names after seeing them.
