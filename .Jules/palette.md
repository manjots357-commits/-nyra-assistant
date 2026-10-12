## 2024-03-21 - Accessible Names for Inputs and Icon-Only Buttons
**Learning:** We discovered that many key interactive elements in the NYRA dashboard, specifically the composer text input, the send button (which is purely iconic: '➤'), and the connection token input, lacked accessible names. Without visible labels or `aria-label`s, screen reader users would struggle to understand their purpose. It's a critical pattern to remember: inputs without `<label>` tags and buttons without visible text MUST have `aria-label` attributes.
**Action:** Always verify that every `<button>` has either readable text content or an `aria-label`. Similarly, verify every `<input>` either has an associated `<label>` (via `for` and `id`) or an `aria-label`.

## 2024-05-18 - Keyboard Accessibility for Custom Div Buttons
**Learning:** Custom interactive elements, like the `.navitem` sidebar buttons in NYRA which are `<div>` elements, are entirely invisible to keyboard and screen reader users by default. Mouse-only `click` handlers are insufficient.
**Action:** Always verify that interactive non-semantic elements (like `div` or `span` acting as buttons) include `role="button"`, `tabindex="0"`, a `keydown` handler for 'Enter' and 'Space', and clear `:focus-visible` CSS styling.
