---
name: PDF Workbench
description: A quiet, evidence-led interface for private and self-hosted PDF work.
colors:
  workbench-blue: "#445DFF"
  workbench-blue-soft: "#EDF0FF"
  ink: "#17191F"
  muted-ink: "#5F646E"
  chrome: "#111318"
  chrome-raised: "#20232A"
  paper: "#FFFFFF"
  surface: "#F6F6F3"
  canvas: "#ECECEA"
  border: "#D7D8DC"
  success: "#13784C"
  warning: "#8A5400"
  danger: "#A92F2A"
typography:
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "2.75rem"
    fontWeight: 750
    lineHeight: 1.08
    letterSpacing: "-0.035em"
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 720
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 450
    lineHeight: 1.55
    letterSpacing: "normal"
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 650
    lineHeight: 1.35
    letterSpacing: "0.01em"
  caption:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 550
    lineHeight: 1.4
    letterSpacing: "0.01em"
rounded:
  sm: "4px"
  md: "8px"
  lg: "12px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "24px"
  xxl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.workbench-blue}"
    textColor: "{colors.paper}"
    rounded: "{rounded.md}"
    padding: "10px 16px"
  button-secondary:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "10px 14px"
  field:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "10px 12px"
  status-chip:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.muted-ink}"
    rounded: "{rounded.pill}"
    padding: "6px 10px"
  work-surface:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "24px"
---

# Design System: PDF Workbench

## Overview

**Creative North Star: "The Quiet Workbench"**

The interface should feel like a well-kept technical bench: the document is the workpiece, controls are close at hand, and every visible element helps inspect, change, verify, or export it. Restraint communicates seriousness. The product earns character through its document evidence, crisp spatial organization, and truthful state language rather than decoration.

The landing, analysis, editor, and responsive review state use one visual vocabulary. The system explicitly rejects generic AI/SaaS landing-page grammar, infrastructure-first onboarding, ornamental consumer styling, and display typography inside the workbench.

**Key Characteristics:**

- One neutral field with a dark technical chrome and one blue signal color.
- Fixed, readable product typography from a single system-sans family.
- Flat surfaces separated by tone and one-pixel rules; shadows are rare.
- Browser-private behavior is the default, with advanced routing disclosed on demand.
- Desktop is a precision editor; narrow screens are an intentional review and export surface.

## Colors

The palette is restrained: neutral work surfaces carry the interface and Workbench Blue is reserved for action, selection, focus, and progress.

### Primary

- **Workbench Blue** (`#445DFF`): Primary actions, selected objects, active tools, focus treatment, and current progress only.
- **Workbench Blue Soft** (`#EDF0FF`): Low-emphasis selected or informational backgrounds paired with Ink text.

### Neutral

- **Ink** (`#17191F`): Primary text on light surfaces.
- **Muted Ink** (`#5F646E`): Secondary text that must remain readable.
- **Workbench Chrome** (`#111318`): Editor top bar and tool rail.
- **Raised Chrome** (`#20232A`): Active or nested controls on dark chrome.
- **Paper** (`#FFFFFF`): PDF pages, fields, and primary work surfaces.
- **Quiet Surface** (`#F6F6F3`): Landing and toolbar background.
- **Canvas** (`#ECECEA`): Document stage surrounding the paper.
- **Hairline** (`#D7D8DC`): Dividers, field strokes, and boundaries.

### Semantic

- **Success** (`#13784C`): Completed, local, or verified state.
- **Warning** (`#8A5400`): Scan limitations, consent, and recoverable caution.
- **Danger** (`#A92F2A`): Errors and destructive confirmation.

### Named Rules

**The One Signal Rule.** Workbench Blue appears only on primary actions, selection, focus, and active progress. It is never ambient decoration.

**The State Is More Than Color Rule.** Every semantic color is paired with text, an icon, a border, or a state change so meaning survives color-vision differences.

## Typography

**Display Font:** System Sans (`-apple-system`, `BlinkMacSystemFont`, `Segoe UI`, `system-ui`, `sans-serif`)

**Body Font:** System Sans (same stack)

**Label/Mono Font:** System Sans for labels; system monospace only for object identifiers, coordinates, and code-like values.

**Character:** Familiar, compact, and unshowy. A single sans family lets the product disappear into the document task while weight, size, and spacing create clear hierarchy.

### Hierarchy

- **Display** (750, `2.75rem`, 1.08): Landing statement only; fixed rather than viewport-scaled.
- **Headline** (720, `1.5rem`, 1.2): Analysis and major state headings.
- **Title** (700, `1.125rem`, 1.3): Panel and task titles.
- **Body** (450, `1rem`, 1.55): Explanations and instructional prose, generally limited to `68ch`.
- **Label** (650, `0.8125rem`, `0.01em`): Buttons, fields, controls, and navigation.
- **Caption** (550, `0.75rem`, `0.01em`): Secondary metadata; never smaller than this token.

### Named Rules

**The One Interface Voice Rule.** Do not introduce a serif, display face, or fluid type scale. Product hierarchy comes from the fixed ramp and no UI text is smaller than the Caption token.

## Elevation

The system is flat by default. Tone changes and one-pixel borders establish chrome, panels, and fields. Shadows appear only where a physical relationship needs explanation: the PDF paper above the canvas or a control lifted during a direct interaction.

### Shadow Vocabulary

- **Paper** (`0 8px 24px rgba(17, 19, 24, 0.14)`): The rendered PDF page above the document canvas.
- **Interaction Lift** (`0 6px 18px rgba(17, 19, 24, 0.12)`): Temporary hover or drag feedback for a large actionable surface; never for static containers.

### Named Rules

**The Flat at Rest Rule.** Static panels, upload surfaces, and analysis states use borders and tonal layering, not large diffuse shadows or glow effects.

## Components

Components are familiar, compact, and complete across default, hover, focus, active, disabled, loading, and error states.

### Buttons

- **Shape:** Quiet rounded rectangle (`8px`) with a minimum `40px` control height; coarse-pointer controls reach at least `44px`.
- **Primary:** Workbench Blue, Paper text, `10px 16px` padding, used once per local decision area.
- **Hover / Focus:** Darken without moving layout; a visible two-pixel focus ring sits outside the control.
- **Secondary / Ghost:** Paper or transparent background, Ink text, and a Hairline boundary when the edge is needed.

### Chips

- **Style:** Pill radius, compact horizontal padding, readable Caption or Label type.
- **State:** Text and a dot or icon explain verified, warning, scan, and routing states; inactive chips never use saturated color.

### Cards / Containers

- **Corner Style:** `12px` only for a bounded task surface; ordinary layout regions remain unboxed.
- **Background:** Paper on Quiet Surface or Canvas.
- **Shadow Strategy:** Flat at rest, following the Elevation rules.
- **Border:** One-pixel Hairline where tone alone does not define the edge.
- **Internal Padding:** `16px` to `24px` from the spacing scale.

### Inputs / Fields

- **Style:** Paper fill, one-pixel Hairline, `8px` radius, Ink text, and labels outside the field.
- **Focus:** Workbench Blue border plus a visible outer ring.
- **Error / Disabled:** Danger message adjacent to the field; disabled state preserves legibility and never relies on opacity alone.

### Navigation

Desktop editing uses a dark top bar, labeled tool rail, page list, central stage, and contextual inspector. Active tools change icon and text color without gaining a box, stripe, pill, or decorative marker. The inspector stays absent until it has contextual controls to show. On narrow screens, editing chrome is replaced by a stable review bar with previous/next page, page position, automatic page fit, and export.

### Document Drop Surface

The document drop is the first-run focal point: a flat, bordered work surface with one direct action. Browser privacy is stated beside it. Linux and hosted configuration live inside an Advanced processing disclosure below the primary path.

### Analysis Ledger

Analysis is a compact status ledger rather than a promotional card. It shows the file, current stage, completed stages, progress, execution location, and an accessible live announcement. Motion is limited to current-state feedback and honors reduced-motion preference.

## Do's and Don'ts

### Do

- **Do** make opening a PDF the primary first action and place Browser-private routing beside it.
- **Do** reserve `#445DFF` for primary actions, active progress, focus, and selection.
- **Do** use `#17191F` and `#5F646E` for readable text on light surfaces and `#FFFFFF` or an equally legible light token on dark chrome.
- **Do** keep status language concrete: name the file, current operation, processing location, and recovery action.
- **Do** make desktop editing and narrow-screen review/export intentional, complete modes rather than broken responsive approximations.
- **Do** name each mode once. Contextual panels should begin with the content or action, not repeat the active tool.

### Don't

- **Don't** use generic AI or SaaS landing-page grammar that makes the product look less specific than the engine underneath it.
- **Don't** put infrastructure-first onboarding ahead of the ordinary task of opening a document.
- **Don't** make Adobe, Apryse, another paid or closed SDK, or a hosted vendor a required execution path.
- **Don't** use deceptive privacy language or automatically switch from on-device processing to an upload path.
- **Don't** use ornamental consumer styling, decorative motion, large diffuse card shadows, radial glows, or display typography inside the workbench.
- **Don't** use UI text smaller than `0.75rem`, hide focus, or rely on color, hover, or pointer precision alone.
- **Don't** box or stripe an active tool, outline every editable object at rest, or stack labels such as “Edit,” “Text,” and “Direct text edit” around the same control.
