# Miyu 1.2.6 — character and release update

This release adds a locally rendered, rigged 3D companion and brings the user-supplied character design into the app as a selectable, independently rigged model. Existing 2D artwork remains available as a fallback.

## Character work

- Miyu Studio: procedural Blender model, 90 joints, expression shape keys, 13 motion clips, hair/ear spring motion, cursor tracking, toy prop, portrait and look preview.
- My Design: preserves the user-provided textured GLB and adds an 18-joint full-body rig with 13 authored body animation clips. It can be selected in **Make it yours → Character model**.
- The uploaded design keeps its original painted face mask. Its source has one textured mesh and no facial morph targets, so its eyes and mouth do not animate independently; the Studio model remains the default for its fuller facial animation and hair physics.
- The default camera framing was retuned to show the full character. Existing version-3 preferences using the old default zoom are migrated without changing other saved preferences.
- The 3D timer now uses Three.js `Timer`; saved toy props are applied safely after the avatar loads.

## Build and verification

- Portable HTML includes both GLB models and all referenced local assets; tested from a `file://` URL with network access blocked.
- Vite production build and portable build pass.
- Functional browser suite: 24 checks pass, including privacy/media consent, RTL/LTR, mobile layout and offline Portable HTML.
- 3D avatar browser suite passes reactions, idle/rest/sleep/wake transitions, toys, tracking/drag, palette/look preview, portrait export, speech mouth motion, 2D fallback remount, and both rigged models.
- Windows, Linux, Android and macOS release workflows build platform assets on GitHub-hosted runners. iOS validation remains source/project validation; no IPA is advertised without Apple signing credentials.

## Honest limitations

- My Design's supplied face mask is preserved, but no independent eye/mouth morphs were present in the source mesh. Its rig animates the body and head only.
- Native platform builds and device behavior must be verified by their respective CI jobs; this sandbox cannot run Windows/macOS, a physical Android device, or an Apple signing toolchain.
- A public release must be created only from the exact tested commit after required CI jobs succeed.
