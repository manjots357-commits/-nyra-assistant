## 2024-03-21 - Accessible Names for Inputs and Icon-Only Buttons
**Learning:** We discovered that many key interactive elements in the Cyber dashboard, specifically the composer text input, the send button (which is purely iconic: '➤'), and the connection token input, lacked accessible names. Without visible labels or `aria-label`s, screen reader users would struggle to understand their purpose. It's a critical pattern to remember: inputs without `<label>` tags and buttons without visible text MUST have `aria-label` attributes.
**Action:** Always verify that every `<button>` has either readable text content or an `aria-label`. Similarly, verify every `<input>` either has an associated `<label>` (via `for` and `id`) or an `aria-label`.
## 2024-10-17 - Keyboard Accessibility for Custom Navigation
**Learning:** Found that custom navigation items (`.navitem` div elements) in the Cyber dashboard were missing semantic roles, tab focus capabilities, and keyboard interaction handlers. This meant users navigating via keyboard could not reach or activate the main navigation tabs.
**Action:** Always ensure that non-semantic interactive elements (like `div` or `span` used as buttons) are explicitly given `role="button"`, `tabindex="0"`, `:focus-visible` styles, and JavaScript handlers to trigger clicks on "Enter" or "Space" key presses.

## 2026-10-26 - Dynamic Elements Keyboard Accessibility
**Learning:** Dynamically generated interactive elements (like the `.conn-item` connection nodes in the brain3d dashboard) lack basic semantic HTML properties such as `role="button"`, `tabindex`, and keyboard event handlers. This is a common accessibility trap when relying solely on Javascript `onclick` events.
**Action:** When creating custom interactive DOM elements programmatically, explicitly assign ARIA roles (`role='button'`), manage focus flow via `tabindex='0'`, capture 'Enter' and 'Space' events for interaction, and provide visual feedback via `:focus-visible` styling.
