---
target: apps/web PDF Workbench frontend
total_score: 22
p0_count: 0
p1_count: 3
timestamp: 2026-07-20T09-12-02Z
slug: apps-web-src-app-tsx
---

# Method: dual-agent (A: /root/impeccable_design_a · B: /root/impeccable_detector_b)

Target: PDF Workbench frontend

## Verdict

PDF Workbench is already a credible desktop editor. The supplied real two-page resume opened locally, exposed real text objects, accepted and undid a direct text edit, supported reversible page operations, and returned to a byte-identical export after undo. The privacy model is unusually concrete and consistent.

The surface needs substantial work before public-product polish. The browser lane has zero P0 blockers, but the responsive editor, keyboard/touch object-selection model, focus semantics, and small low-contrast typography are P1 problems. The landing and analysis states also use a recognizable AI-generated visual grammar that undersells the specificity of the engine underneath them.

Assessment A scored the experience **22/40** on Nielsen's ten heuristics. Assessment B scored technical frontend health **8/20**. The scorecards measure different qualities and should remain separate.

## Nielsen heuristic scorecard

|         # | Heuristic                                    |     Score | Evidence                                                                                                                                                                                                                                                 |
| --------: | -------------------------------------------- | --------: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
|         1 | Visibility of system status                  |       3/4 | The analysis screen shows filename, four stages, progress, engine, and privacy state. Rendering and mutations also surface status. Dynamic status is not live-announced, and delete guidance can remain stale after the confirmation control disappears. |
|         2 | Match between system and real world          |       2/4 | Edit text, Pages, and Export PDF are familiar. Loopback service, capability handshake, page lane, matrix, and PP-OCRv6 word boxes expose implementation vocabulary to ordinary users.                                                                    |
|         3 | User control and freedom                     |       2/4 | Undo/redo, shortcuts, rollback, and guarded deletion are real strengths. Escape does not cancel armed deletion, analysis has no cancellation, and page two becomes unreachable at responsive widths.                                                     |
|         4 | Consistency and standards                    |       2/4 | The desktop editor is cohesive, but the promotional landing and dense workbench feel like different products. Glyph-only controls, stale status, and collapsed responsive navigation reduce predictability.                                              |
|         5 | Error prevention                             |       3/4 | PDF validation, explicit hosted consent, zoom bounds, last-page protection, two-click deletion, OCR duplication protection, and rollback are substantive safeguards. Leaving an edited document has no visible unsaved-work warning.                     |
|         6 | Recognition rather than recall               |       2/4 | Desktop labels, thumbnails, lane badges, and empty-state guidance work. Tablet/mobile hide thumbnails and most tools without a replacement navigation model or scroll cue.                                                                               |
|         7 | Flexibility and efficiency                   |       3/4 | Drag/drop, direct selection, three execution profiles, page tools, zoom, Ctrl/Cmd+Z, Shift+Z, save, and Ctrl/Cmd+Enter support experts. Fit-width and efficient responsive page navigation are absent.                                                   |
|         8 | Aesthetic and minimalist design              |       2/4 | The editor's zones are purposeful, but outlining every text object at once creates noise. Landing/analysis decoration and pervasive 7-11 px metadata weaken restraint.                                                                                   |
|         9 | Help users recognize and recover from errors |       2/4 | Rollback and undo are strong. Mobile invalid-file feedback appears below the fold, engine errors leak across engine changes, and dynamic errors are not announced.                                                                                       |
|        10 | Help and documentation                       |       1/4 | Inline microcopy is useful, but there is no shortcut reference, task help, engine-tradeoff explanation, or contextual documentation.                                                                                                                     |
| **Total** |                                              | **22/40** | **Acceptable foundation; significant improvements needed.**                                                                                                                                                                                              |

## Technical health scorecard

| Dimension           |    Score | Key evidence                                                                                                                                                                             |
| ------------------- | -------: | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Accessibility       |      1/4 | Nine runtime contrast findings, tiny text, an invisible keyboard focus stop, glyph-named controls, non-live status, and 80 text-object buttons in page one's tab order.                  |
| Performance         |      3/4 | On the warm local dev server: TTFB 7.6 ms, FCP/LCP 96 ms, CLS 0. One deterministic width-transition warning was found; no visible jank or uncaught exceptions occurred.                  |
| Responsive behavior |      1/4 | Tablet Export clips; mobile hides three of four tools in a 70 px scroller, removes page navigation, clips the PDF even at minimum zoom, and places the inspector far below the document. |
| Theming             |      1/4 | The fixed palette is coherent, but dark preference causes no color-scheme or computed-color change and there is no declared fixed-theme intent or theme control.                         |
| Anti-patterns       |      2/4 | Low contrast, tiny type, extreme headline tracking, tracked eyebrow copy, and a layout transition are real. The workbench itself is restrained and task-specific.                        |
| **Total**           | **8/20** | **Poor: accessibility and responsive behavior need major work.**                                                                                                                         |

## Anti-pattern verdict

### Design assessment

The landing is the weakest identity surface. A warm off-white field with radial glow, tiny uppercase eyebrow, oversized grotesque headline, blue italic serif accent, rounded dashed upload card, and three-column proof strip reads like a familiar AI landing-page recipe. The `-0.065em` hero tracking exceeds Impeccable's `-0.04em` floor. The analysis card repeats the large-radius, large-shadow, decorative-orbit treatment.

The editor is stronger. Its tool rail, page thumbnails, document stage, mode-specific inspector, and status bar arise from the actual job and feel product-specific. The numbered `01`, `02`, and `03` labels are misleading because they imply a sequence while Edit text, Pages, and Scan patch are alternative modes.

### Deterministic scan

The CLI detector ran once over `apps/web/src` and returned one warning: `layout-transition` at `apps/web/src/styles.css:488` for `transition: width`. No CLI false positive was confirmed.

### Live overlay

Mutable injection succeeded and the in-page detector visibly rendered an overlay. It reported **12 anti-patterns** and emitted **17 instances**: nine low-contrast, four tiny-text, one extreme-negative-tracking, one layout-transition, one all-caps-body, and one dark-glow. The dark-glow result is a false positive or misclassification on the visibly light landing page; all-caps-body is context-dependent because it points to one eyebrow rather than body prose. The remaining families were corroborated visually.

## Overall impression

The biggest opportunity is to let the real engine determine the product's confidence. Today the marketing shell looks more generic than the editor it introduces, while the desktop editor proves the product has a genuine point of view: local execution, truthful routing, real object mutation, and reversible structural operations. Preserve that specificity, then redesign responsive editing as its own interaction model rather than compressing the desktop grid.

## What is working

- **The privacy story is concrete.** No upload, Files stay in this browser, engine badges, the analysis note, and the document audit reinforce the same guarantee at high-stakes moments.
- **The editor is real.** Both assessments opened the supplied resume and performed real object/page operations. Assessment A edited and undid text, rotated and undid a page, switched pages, and exported a valid byte-identical document after undo.
- **Desktop information architecture is credible.** Tool rail, thumbnails, stage, inspector, and status map naturally to PDF work.
- **Safety mechanics are substantive.** Hosted uploads require consent, deletion requires a second click, deleting the last page is disabled, and mutations support rollback and undo.
- **Analysis is the strongest state.** It requires no decisions and provides file identity, progress, processing steps, and a clear local-processing reassurance.
- **Runtime quality is stable.** Neither pass observed an uncaught page error or crash. The local landing was fast and stable in the warm dev session.

## Priority issues

### P1: Responsive editing is not operational

At `<=820px`, page thumbnails disappear with no replacement, making page two unreachable. At 834 px the Export control extends 49 px beyond the viewport. At 390 px, the four-tool rail has a 70 px visible width and a 289 px scroll width, so Pages, Scan patch, and Open are hidden without a cue. The PDF remains wider than the viewport even at 60% zoom, while the inspector is stacked below the full page.

Responsive failures require a distinct mobile/tablet navigation and editing composition: fit-width by default, explicit page controls, a discoverable full-width tool switcher or menu, and an inspector that remains adjacent to selection. Suggested command: `$impeccable adapt`.

Evidence: [tablet editor](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/tablet-editor.png), [mobile editor](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/a/screenshots/17-editor-mobile-390x844.png), and [minimum zoom](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/a/screenshots/18-editor-mobile-min-zoom-60.png).

### P1: Text-object selection does not scale to keyboard or touch

Page one exposes 80 separate Edit buttons in normal tab order. Every target has at least one dimension below 44 px; 23 are below 44 px in both dimensions, and the smallest is 4 x 8 px. Repeated bullets become ambiguous `Edit •` controls. Visually outlining every run at once also overwhelms document hierarchy.

Use a roving-focus or object-list model, keyboard previous/next-object commands, and touch-sized or magnified selection affordances. Keep the page visually faithful until the user expresses editing intent instead of advertising every object simultaneously. Suggested commands: `$impeccable audit`, then `$impeccable distill`.

Evidence: [desktop object selection](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/desktop-text-object-selected.png) and [mobile targets](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/mobile-edit-targets.png).

### P1: Focus, semantics, contrast, and type size block accessible use

Keyboard traversal reaches a clipped 1 x 1 px file input with no perceivable focus. Engine-radio focus is not visibly indicated. Undo/redo and zoom expose glyph names, dynamic status/error content is not live-announced, and animated orbit/spinner/pulse effects lack a reduced-motion alternative. Runtime inspection found nine contrast failures from 4.2:1 to 2.6:1 and four 10-11 px body-text cases; source styling includes many 7-10 px labels.

Remove hidden duplicate controls from sequential focus, define a complete focus-visible system, give glyph controls real accessible names, add appropriate status/alert semantics, respect reduced motion, and raise both contrast and minimum utility type size. Suggested command: `$impeccable audit`.

Evidence: [invisible focus stop](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/desktop-keyboard-focus-step5.png) and [live detector overlay](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/desktop-impeccable-overlay.png).

### P2: Feedback becomes stale, invisible, or attached to the wrong context

Arming page deletion and then switching modes leaves `Press “Confirm delete”` visible after the control disappears; Escape also leaves it armed. A Local Linux `Failed to fetch` error remains after switching to Hosted Linux. On mobile, invalid-file feedback begins below the 844 px fold and is not announced.

Treat pending actions, status, and errors as scoped state. Clear or explicitly cancel them on Escape, tool change, page change, engine change, and unrelated actions; keep errors next to the initiating control and announce them. Suggested command: `$impeccable harden`.

Evidence: [valid stale-delete repro video](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/videos/issue-stale-delete-status-repro.webm), [cross-engine error](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/b/screenshots/desktop-engine-hosted-selected.png), and [mobile error below fold](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/a/screenshots/20-landing-mobile-error-below-fold.png).

### P2: The entry experience front-loads infrastructure and generic visual signals

A first-time user faces Browser, Local Linux, Hosted Linux, Check engine, and file selection before performing the obvious task. Terms such as loopback service and capability handshake amplify setup anxiety. The strongest privacy pill disappears below 820 px. Meanwhile, the visual grammar makes the shell look less original than the product underneath it.

Make Browser private the confident default, move alternate execution profiles behind a deliberate advanced selector, preserve a plain privacy statement on all widths, and carry the editor's restrained, technical specificity into the entry state. Suggested commands: `$impeccable distill`, then `$impeccable quieter` or `$impeccable typeset`.

Evidence: [desktop landing](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/a/screenshots/01-landing-desktop-1440x900.png) and [mobile landing](/home/simon/docker/pdf-manipulation/outputs/impeccable-audit/a/screenshots/03-landing-mobile-390x844.png).

## Cognitive load

| State                | Load     | Assessment                                                                                                                               |
| -------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Landing              | Moderate | Hierarchy is clear and endpoint settings use progressive disclosure, but at least five visible decisions precede the core task.          |
| Analysis             | Low      | One task, four chunked stages, filename, progress, and privacy reassurance; no decisions required.                                       |
| Desktop editor       | Moderate | Four-zone grouping and contextual inspectors work, but 80 simultaneous text targets and blanket outlines flatten hierarchy.              |
| Tablet/mobile editor | High     | Hidden navigation, horizontal panning, tiny targets, and a distant inspector force memory and context switching into the core edit loop. |

## Emotional journey

- **Entry:** The headline and privacy promise create curiosity, but engine selection introduces setup doubt.
- **Analysis:** The file identity and local-processing note create the reassurance peak and make the product feel careful.
- **Desktop editing:** A real rendered PDF and direct object selection create a capability peak. Blue selection noise and technical language add anxiety, but undo and export restore trust.
- **Responsive editing:** The deepest valley appears when the document, tools, navigation, and inspector stop functioning as one usable loop.
- **End:** A valid restored export is an excellent desktop ending; responsive users may never reach it.

## Persona red flags

### Privacy-first nontechnical user

- The Browser privacy promise is strong, but competes with two Linux profiles and implementation vocabulary.
- The strongest privacy badge disappears on smaller widths.
- Engine failures do not explain whether the service is stopped, the URL is wrong, or browser policy intervened.
- Mobile invalid-file feedback appears to do nothing until the user scrolls.

### Power PDF editor

- Direct mutation, metadata, undo/redo, page tools, thumbnails, and export are real strengths.
- There is no visible shortcut reference, fit-page/fit-width control, or direct responsive page navigation.
- Every object outline is always visible, reducing document fidelity and precise selection clarity.
- Numbered mode headings imply a workflow sequence that does not exist.

### Keyboard and screen-reader user

- Radio focus is invisible and a hidden file input creates a silent focus stop.
- Eighty object buttons make traversal expensive; repeated bullet objects have ambiguous names.
- Glyph-only controls and non-live dynamic status reduce perceivability.
- No reduced-motion alternative is present.
- A physical screen reader was not attached, so this must still receive NVDA/VoiceOver verification after semantic fixes.

### Mobile user

- Page two is unreachable and three core tools are initially undiscoverable.
- The page remains horizontally clipped at minimum zoom.
- Text hit targets are far below touch guidance.
- Selecting text and editing it require a long scroll between the page and inspector.
- Export wraps/clips and the status bar wraps.

## Minor observations

- The live overlay's dark-glow result is a false positive on the light landing page.
- The single all-caps eyebrow warning is context-dependent, though the tracked kicker still contributes to the generic composition.
- Dark operating-system preference is ignored. This is P3 if the fixed theme is intentional, but the product should either declare that choice or implement semantic dark tokens without inverting PDF pages.
- The deterministic width transition did not produce visible jank in the warm local session, but transform/opacity should be preferred if the same progress treatment can be preserved.
- Scan patch correctly remained disabled when the Browser engine did not advertise it; that reads as truthful capability routing, not a broken button.
- The empty Hosted endpoint error is specific and actionable, showing that better recovery copy is already possible in this design language.
- The browser lane produced no uncaught page exceptions in either independent pass.

## Provocative questions

- Is engine selection truly part of the primary task, or should Browser private be the default while Linux routing becomes an advanced choice?
- Is mobile intended to support full editing or only viewing/export? The current interface promises editing but cannot reach page two.
- Should every PDF object advertise itself simultaneously, or should the page remain visually faithful until editing intent is expressed?
- What do `01`, `02`, and `03` communicate if these are modes rather than steps?
- Should the trust story foreground technical proof about objects and engines, or a plain-language statement of what changed and where the file went?
- What should happen when a user leaves before exporting: warn, autosave locally, or explicitly treat the session as disposable?
