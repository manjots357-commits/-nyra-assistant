## 2024-03-21 - Accessible Names for Inputs and Icon-Only Buttons
**Learning:** We discovered that many key interactive elements in the NYRA dashboard, specifically the composer text input, the send button (which is purely iconic: '➤'), and the connection token input, lacked accessible names. Without visible labels or `aria-label`s, screen reader users would struggle to understand their purpose. It's a critical pattern to remember: inputs without `<label>` tags and buttons without visible text MUST have `aria-label` attributes.
**Action:** Always verify that every `<button>` has either readable text content or an `aria-label`. Similarly, verify every `<input>` either has an associated `<label>` (via `for` and `id`) or an `aria-label`.

## 2024-10-11 - Accessible Custom Buttons in Navigation
**Learning:** Found custom `div`-based navigation items (`.navitem`) in `nyra.html` acting as buttons but missing crucial accessibility features: `tabindex`, `role="button"`, focus indicators, and keyboard event handlers. Screen reader and keyboard-only users could not interact with them.
**Action:** When implementing custom interactive elements (like `div` acting as buttons), always ensure they are focusable (`tabindex="0"`), have correct semantics (`role="button"`), show visual focus (`:focus-visible`), and respond to both `Enter` and `Space` keys.
