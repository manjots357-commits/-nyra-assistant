## 2026-10-06 - Keyboard Accessibility for Custom Div Buttons
**Learning:** Custom 'div'-based interactive elements (like the sidebar navigation items in nyra.html) often lack native keyboard support (focus state, Enter/Space triggering) and ARIA roles, making them inaccessible to keyboard and screen reader users.
**Action:** When using a div for a button, always add 'role="button"', 'tabindex="0"', and keyboard event listeners (Enter/Space) in addition to 'click' handlers, and ensure 'focus-visible' styles exist.
