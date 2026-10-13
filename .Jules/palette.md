## 2024-03-21 - Accessible Names for Inputs and Icon-Only Buttons
**Learning:** We discovered that many key interactive elements in the NYRA dashboard, specifically the composer text input, the send button (which is purely iconic: '➤'), and the connection token input, lacked accessible names. Without visible labels or `aria-label`s, screen reader users would struggle to understand their purpose. It's a critical pattern to remember: inputs without `<label>` tags and buttons without visible text MUST have `aria-label` attributes.
**Action:** Always verify that every `<button>` has either readable text content or an `aria-label`. Similarly, verify every `<input>` either has an associated `<label>` (via `for` and `id`) or an `aria-label`.

## 2024-03-22 - Keyboard Navigability of Custom DOM Nodes
**Learning:** In the NYRA 3D brain dashboard (`brain3d.html`), we discovered that dynamically generated connections items (`.conn-item`) were fully un-navigable via keyboard. It's a common pattern in custom DOM lists to add an `onclick` listener but miss keyboard navigation and focus styling.
**Action:** Always verify that non-semantic interactive elements (like `<div>` or `<span>` used as buttons) are upgraded with `role="button"`, `tabIndex="0"`, an `onkeydown` handler for "Enter" and "Space" keys, and proper `:focus-visible` CSS states.
