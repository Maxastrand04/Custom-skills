# ADR-0030: The pane sets its inbox variable by literal name

**Decision:** The ticket pane MUST pass the environment variable's name to `$.env.set` as the string literal `'TICKET_PANE_INBOX'`, not through the `INBOX_ENV` constant, and the literal MUST stay equal to `INBOX_ENV`.

**Reason:** The Mod engine reads the names a module passes to `$.env.get` and `$.env.set` off its source, and refuses a name the module does not spell as a string literal. A constant is not a literal, so `$.env.set(INBOX_ENV, path)` would be refused.

**Consequence:** Renaming the variable means changing `INBOX_ENV` and the literal together, and `lib/pane.py`'s `INBOX_ENV` with them.

**Scope:** `mods/ticket-pane/hooks/register.tsx`, `openMailbox`

**Date:** 2026-12-09
