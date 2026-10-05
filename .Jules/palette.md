## 2024-10-05 - Missing ARIA Labels on Form Inputs and Icon Buttons
**Learning:** Found that custom-designed, single-file HTML dashboards (like `nyra.html` and `index.html`) often rely entirely on placeholders or visual styling (like `➤`) for context, omitting explicit `<label>` tags or `aria-label` attributes for screen readers.
**Action:** When working on standalone UI pages, always verify that text inputs (like tokens or messages) and icon-only buttons have an `aria-label` attribute if they lack an explicitly associated `<label>` tag.
