# Product

## Register

product

## Platform

web

## Users

The primary user is an ordinary person who needs to change a PDF and expects the file to remain private by default. They should be able to open a document, understand what can be edited, make the change, and export it without learning PDF internals or choosing infrastructure first.

Full editing is designed for a focused desktop session. Phone and narrow-tablet use prioritizes reviewing pages, checking document state, moving between pages, and exporting the result rather than compressing precision editing into an unusable touch interface.

## Product Purpose

PDF Workbench exists to make real PDF editing openly available without a paid SDK. It edits underlying text and page objects when they exist, repairs scans through an explicit OCR lane, and keeps ordinary page operations in the same workbench. Browser processing is the private default; the same interface can use the project's Linux engine when a document needs the advanced path.

Success means the product truthfully identifies what a document contains, performs the requested mutation without flattening or disguising it, and produces a result that reopens and verifies correctly.

## Positioning

The open-source, self-hostable PDF workbench that edits the real document while making processing location and quality tradeoffs explicit.

## Brand Personality

Quiet, serious, and technically honest. The voice is direct and plain-spoken, with confidence earned through visible document evidence rather than marketing claims. Advanced details are available when useful, but they do not interrupt the ordinary editing path.

## Anti-references

- Generic AI or SaaS landing-page grammar that makes the product look less specific than the engine underneath it.
- Infrastructure-first onboarding that asks ordinary users to understand browser, loopback, hosted, or capability-handshake terminology before opening a file.
- Paid or closed SDK lock-in, including making Adobe, Apryse, or another hosted vendor a required execution path.
- Deceptive privacy language or any automatic switch from on-device processing to an upload path.
- Ornamental consumer styling, decorative motion, and display typography inside the workbench.

## Design Principles

1. Start with the document. Opening a PDF is the primary first action; engine configuration is progressive, advanced disclosure.
1. Tell the execution truth. Show where bytes are processed, require consent before remote upload, and never imply parity that the selected engine has not proved.
1. Mutate, verify, and explain. Prefer real object changes, preserve recoverable history, and expose a concrete fallback when an exact edit is not possible.
1. Let evidence carry confidence. Page classification, object inspection, progress, warnings, and export verification matter more than promotional decoration.
1. Keep one product across engines. Browser and Linux implementations share the same document contract and capability language; execution location must not create a second interface.

## Accessibility & Inclusion

Keyboard operation, visible focus, screen-reader labels, live status and error announcements, readable contrast, reduced-motion behavior, and usable touch targets are release requirements. The interface must remain understandable at increased text size and must not rely on color, hover, or pointer precision alone. Narrow screens provide an intentional review/export mode with a clear explanation of the desktop editing boundary.
