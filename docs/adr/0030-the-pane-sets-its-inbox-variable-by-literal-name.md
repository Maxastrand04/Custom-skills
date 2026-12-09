# ADR-0030: The pane sets its inbox variable by literal name

**Decision:** The ticket pane MUST pass the environment variable's name to `$.env.set` as the string literal `'TICKET_PANE_INBOX'`, not through the `INBOX_ENV` constant, and the literal MUST stay equal to `INBOX_ENV`.

**Reason:** Unknown. Found as a comment in `mods/ticket-pane/hooks/register.tsx`, quoted:

> // The name is a literal, as the engine requires; it is INBOX_ENV.

**Consequence:** Renaming the variable means changing `INBOX_ENV` and the literal together, and `lib/pane.py`'s `INBOX_ENV` with them.

**Scope:** `mods/ticket-pane/hooks/register.tsx`, `openMailbox`

**Status:** found

**Date:** 2026-12-09
