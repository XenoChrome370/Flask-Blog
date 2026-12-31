# Private Messages Upgrade — Implementation Plan

**Goal:** Make the 1:1 private messaging inbox a richer chat: edit/delete own messages, read receipts ("Seen"), in-thread message search, day separators, attachment previews + lightbox, and a new-message divider / jump-to-latest. Also add `AGENTS.md` for the repo.

**Architecture:** Additive backend changes in Django (soft-deleted + edit metadata on `PrivateMessage`, `read_at`, PATCH/DELETE endpoints, GET query params `q`, `around_id`, `receipt_ids`) implemented by **Cursor CLI**. Frontend upgrades in `templates/private_messages.html`, `static/js/private_messages.js`, `static/css/*.css` implemented by **Kimi CLI** against the frozen API contract below. Work is sequential: Cursor backend first (tests green), then Kimi UI, then verification by orchestrator.

**Tech stack:** Django 5.2, Python 3.13 (`.venv`), SQLite, vanilla JS, strict CSP (no inline scripts/styles/attributes).

**Spec (scope approved by William):** Full upgrade — edit/delete own messages, read receipts, message search in a thread, day separators, attachment previews + lightbox, jump-to-latest/new-message divider.

**Repo guide:** `AGENTS.md` (read it first; applies to both agents).

## Frozen API contract (backend produces, UI consumes)

### Message JSON object (`serialize_private_message`)

```json
{
  "id": 42,
  "sender": "alice",
  "receiver": "bob",
  "message": "text",
  "images": ["/media/private_messages/x.png"],
  "read": false,
  "read_at": null,
  "edited_at": null,
  "deleted": false,
  "created_at": "2026-12-31T12:00:00+00:00"
}
```

- `read_at`, `edited_at`: ISO-8601 string or `null`.
- Deleted message: `deleted: true`, `message: ""`, `images: []`, `edited_at: null`. Record is kept (soft delete) so thread order and read state survive.

### Model changes (`blog/models.py`, migration `0005_...`)

- `PrivateMessage.edited_at = DateTimeField(null=True, blank=True)`
- `PrivateMessage.deleted = BooleanField(default=False)`
- `PrivateMessage.read_at = DateTimeField(null=True, blank=True)`
- `mark_thread_read(user, other)` sets `read=True, read_at=timezone.now()` only for unread incoming messages.

### `GET /api/private-messages/` additions

Existing modes (`with`, `since_id`, `before_id`) keep their current behavior and response keys (`results`, `has_more`). All responses also include `"receipts": [...]` (empty list unless requested).

- `receipt_ids=<id>,<id>` — optional, combinable with any mode; comma-separated positive ints, max 200; invalid → `400 {"error":"invalid receipt_ids"}`. Response `receipts` = `[{id, read, read_at}]` for those IDs that exist in this thread as messages **sent by `request.user`**, sorted by id.
- `q=<term>` — in-thread search. Mutually exclusive with `since_id`, `before_id`, `around_id` (→ 400). Empty/whitespace or >100 chars → 400. Case-insensitive substring on non-deleted message text in the thread, **newest first** (`-id`), up to `PM_PAGE_SIZE`. Response `{results: [...], has_more: bool, receipts: []}`. Does not mark read.
- `around_id=<id>` — search-result jump. Mutually exclusive with `since_id`, `before_id`, `q` (→ 400). Positive int; if not in the thread → `404 {"error":"message not found"}`. Returns ascending window of up to `PM_PAGE_SIZE` messages including the target, roughly half older / half newer (`has_older: bool`, `has_newer: bool`, plus `has_more` = `has_older` for compatibility). Does not mark read.

### `PATCH /api/private-messages/<int:pk>/`

- Auth required → 401 JSON. Unknown pk → 404. Not the sender → `403 {"error":"you can only edit your own messages"}`. Deleted message → `400 {"error":"cannot edit a deleted message"}`.
- JSON body `{"message": "..."}`; normalize newlines + strip; > `PRIVATE_MESSAGE_MAX_LENGTH` → 400 `message is too long`; empty text is allowed only if the message has images, otherwise 400 `message or image required`; non-object/invalid JSON → 400.
- Unchanged text: no-op, return 200 without touching `edited_at`.
- Changed: update `text`, set `edited_at=timezone.now()`, return 200 with serialized message + `"status": "success"`.

### `DELETE /api/private-messages/<int:pk>/`

- Auth → 401; unknown → 404; not sender → `403 {"error":"you can only delete your own messages"}`.
- Already deleted → idempotent 200. Otherwise soft delete: `deleted=True`, `text=''`, `edited_at=None`, delete related `PrivateMessageImage` rows (existing `post_delete` signal cleans files; wrap in `transaction.atomic`). Return `200 {"status":"success","id":pk,"deleted":true}`.
- Both endpoints require normal CSRF (JS sends `X-CSRFToken`). URL order: register `<int:pk>/` routes after `/api/private-messages/` collection or as `api/private-messages/<int:pk>/`.

## Backend tasks (Cursor CLI)

**Files:** `blog/models.py`, `blog/helpers.py`, `blog/views.py`, `blog/urls.py`, `blog/migrations/0005_*.py` (generated), `blog/tests/test_private_messages_upgrade.py` (new), `README.md` (API + feature docs).

1. **Model + migration:** add `edited_at`, `deleted`, `read_at`; generate `0005`; `makemigrations --check` clean.
2. **Serializer & read tracking:** extend `serialize_private_message`; update `mark_thread_read` to stamp `read_at`. Ensure `conversations_for` still works and does not leak deleted text in previews (preview should show "Message deleted" or skip? keep simple: serialize text '' → template/JS handles; conversation preview can show "Message deleted" if `last_message.deleted`).
3. **List API params:** implement `receipt_ids`, `q`, `around_id` with validation per contract, preserving existing cursor behavior and existing tests.
4. **PATCH + DELETE endpoints:** implement per contract, ownership/deleted/validation checks, atomic soft delete with image cleanup, CSRF enforced naturally by Django middleware.
5. **Tests** in `blog/tests/test_private_messages_upgrade.py` (extend `BaseTestCase`): serializer fields; edit success + `edited_at` set + unchanged no-op; edit auth/404/403/deleted/too-long/empty-with-images vs empty-without; delete soft-delete + images removed + idempotent + auth/403; `q` case-insensitive, excludes deleted, thread isolation, invalid q, mutual exclusion; `around_id` window flags + 404 + isolation + invalid; `receipt_ids` returns only own sent ids + read_at after receiver reads + invalid; existing tests still green (full `manage.py test`).
6. **Docs:** update `README.md` feature bullet, API section, routes if needed.

**Verification:** `.venv/bin/python manage.py check && .venv/bin/python manage.py makemigrations --check && .venv/bin/python manage.py test` all clean.

## Frontend tasks (Kimi CLI)

**Files:** `templates/private_messages.html`, `static/js/private_messages.js`, `static/js/private_message_search.js` (only if needed), `static/css/styles.css` / `refresh.css` / `liquid-glass.css` (append new classes; don't break existing inbox styles).

All behavior must respect the existing CSP and security rules in `AGENTS.md`.

1. **Day separators:** insert a date divider (`Today`, `Yesterday`, or `Mon, Dec 29`) before the first message of each calendar day, both for server-rendered thread (`data-created-at` on each `.pm-box` needed) and for messages appended by polling / "Load older" / "around" jumps. Use CSS classes, not inline styles.
2. **Read receipts ("Seen"):** own (`.pm-sent`) bubbles show a small status line: `Sent` until the receiver has read it (API `read`/`read_at`), then `Seen` (title = localized read time). Poll `receipt_ids` for the visible own message ids (cap ~200) alongside polling; update statuses live. Also show `(edited)` marker when `edited_at` is set.
3. **Edit / delete own messages:** hover/focus-revealed action buttons on the user's own non-deleted bubbles (keyboard accessible, focusable). Edit opens an inline textarea prefilled with text + Save/Cancel (Enter saves, Esc cancels, respects `Shift+Enter`, max length from existing attr/5000); sends `PATCH /api/private-messages/<id>/` JSON with CSRF token, updates bubble text + edited marker in place, shows inline error on failure. Delete asks confirmation (inline confirm or dialog — no `window.confirm` if you can do an accessible inline/dialog pattern), sends `DELETE /api/private-messages/<id>/`, replaces bubble with a muted "Message deleted" placeholder. Server-rendered bubbles also get the action buttons (hidden for others' messages).
4. **In-thread search:** search input + toggle button in the thread header (and/or a search bar above thread messages). Typing (debounced ~250ms) queries `GET /api/private-messages/?with=<user>&q=<term>`; render a results panel/list (text snippet with match highlighted via `<mark>`, timestamp, sender prefix); close/Escape clears. Clicking a result: if bubble is in the DOM, scroll to + highlight it; otherwise fetch `around_id=<id>`, re-render the thread window with returned `results` (update `has_older` via `has_older`/Load older button visibility), then scroll to and highlight the target bubble. Show "No messages found" / loading / error states.
5. **Attachment previews + paste:** selecting images in the composer shows a thumbnail strip above the input with per-file remove buttons (and file count); pasting an image into the textarea adds it to the pending set; sending still uses multipart `images`. Clear previews after successful send; validate count/size client-side messaging consistent with existing hint (up to 5 images, 5 MB each).
6. **Lightbox:** clicking any chat image opens a modal viewer (backdrop, image, close button, Escape/backdrop click closes, ArrowLeft/Right if multiple images in the same message, focus trap/restore). Accessible `role="dialog"` `aria-modal="true"`.
7. **New-message divider + jump-to-latest:** when scrolled up and new incoming messages arrive via polling, show a floating "N new messages ↓" button; insert a divider labelled "New messages" before the first message that arrived in this session via polling; clicking the pill scrolls to the latest message and hides the pill. Also hide/show pill on scroll (near-bottom hides). Announce new incoming messages in an `aria-live="polite"` region.
8. **Polish + responsive + a11y:** keep mobile split-view behavior (`inbox-shell.has-thread`), ensure new controls fit narrow widths, keyboard-operable menus, visible focus styles, `prefers-reduced-motion` respected for new animations, no inline styles/scripts/handlers in template.

**Verification:** server-rendered page loads, JS syntax check (`node --check static/js/private_messages.js`), no inline CSP violations, existing server template compiles (`manage.py check`), and manual smoke if feasible.

## Orchestration order

1. Write `AGENTS.md` + this plan (orchestrator).
2. Run Cursor CLI (`agent -p --force --trust`) on backend tasks; review `git diff`, run checks/tests yourself.
3. Run Kimi CLI (`kimi -p --auto --output-format text`) on frontend tasks; review diff, `node --check`, `manage.py check`, run test suite, and smoke-test in browser if practical.
4. Report files changed, test results, and any follow-ups. Do not commit unless asked.
