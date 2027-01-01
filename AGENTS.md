# AGENTS.md — Message Board (Flask Blog)

This file is for coding agents (Cursor, Kimi, Claude Code, etc.) working in this repository. Read it before making changes.

## What this project is

A small social community web app — posts with images, replies, likes, favorites, quotes, hashtags, mentions, follows, blocking, muting, notifications, reports, profiles, and **private messages** — now running on **Django 5.2** (it began as a Flask prototype; the directory name is historical). Server-rendered Django templates + vanilla JS, SQLite, no frontend build step, no third-party JS/CSS CDNs. Uploaded media is served only through authorized `/media/` views.

## Layout

- `config/` — Django settings, root URLs, WSGI/ASGI.
- `blog/` — app code: `models.py`, `forms.py`, `uploads.py`, `ratelimit.py`, `middleware.py`, `admin.py`, `urls.py`, `constants.py`, `checks.py`, `templatetags/`, `migrations/`, `tests/`.
- `blog/views/` — view package (`auth`, `posts`, `social`, `inbox`, `media`); `blog/views/__init__.py` re-exports the handlers used by `blog/urls.py`.
- `blog/helpers/` — helper package; `blog/helpers/__init__.py` re-exports the previous `helpers.py` API.
- `templates/` — Django templates; partials in `templates/includes/`.
- `static/` — CSS design system (`styles.css`, `refresh.css`, `liquid-glass.css`), vanilla JS modules, self-hosted fonts, Font Awesome vendored under `static/vendor/fontawesome/`.
- `.venv/` — Python 3.13 virtualenv (gitignored). `db.sqlite3`, `media/`, `staticfiles/` are gitignored.

## Commands

Always use the project virtualenv:

```bash
.venv/bin/python manage.py check                    # system checks + compiles all templates
.venv/bin/python manage.py makemigrations --check   # must report no changes unless you added a model change
.venv/bin/python manage.py test                     # full test suite (isolated test DB + temp media)
.venv/bin/ruff check .                              # lint
.venv/bin/python manage.py test blog.tests.test_messaging_blocks_reset -v 2   # one module
.venv/bin/python manage.py runserver 8000
```

Tests must pass before a task is called done. If you change a model, create the migration and make sure `makemigrations --check` is clean.

## Conventions

- **Python/Django:** follow the existing style in `blog/` — function views, helpers in `helpers.py`, `@login_required` / `@require_http_methods`, JSON error responses as `{'error': '...'}` with proper status codes (400/401/403/404/429). Keep queries efficient (avoid N+1; use `select_related` / `prefetch_related` / annotations like existing `conversations_for`).
- **Security & privacy:** enforce authorization on every endpoint (ownership, blocking, banned/inactive users, visibility). Private messages are only visible to their sender and receiver. Validate and normalize uploads through `blog/uploads.py` — never trust client file extensions. Banned/blocked rules must be preserved.
- **CSP:** site pages send a strict CSP (`script-src 'self'; style-src 'self'`). **No inline `<script>`, no inline `onclick=` attributes, no inline `style="..."` in templates, no `<style>` blocks, no CDN URLs.** Put JS in `static/js/*.js` and CSS in `static/css/*.css`. Use `data-*` attributes and `addEventListener`. CSSOM (`el.style.height = ...` in JS) is fine; avoid `el.setAttribute('style', ...)`.
- **Templates:** server-rendered, escape by default; reuse existing classes and design tokens. Keep mobile responsive behavior of the inbox (`inbox-shell.has-thread` switches list/thread on small screens).
- **Frontend style:** dark theme with black/gold accents (`#e6c15a` gold, `#070707` near-black); existing tokens/classes in `static/css/styles.css`, `refresh.css`, `liquid-glass.css`. Inter + Space Grotesk via `fonts.css`; Font Awesome Free via vendored `all.min.css`. No new dependencies, no npm, no build step.
- **Private messages API:** documented in `README.md` ("Private Message JSON API"). Keep that documentation in sync when changing payloads/endpoints. Existing JSON contract is additive where possible — old clients/tests must keep working.
- **Tests:** Django `TestCase` in `blog/tests/`, extending `blog/tests/base.py::BaseTestCase`. Add tests for new behavior (API status codes, ownership checks, validation, rate limits).
- **Git:** do not commit, push, or rewrite history unless explicitly asked. Leave the working tree with your changes so the orchestrator can review `git diff`.
- **Scope:** only touch files relevant to the task. Don't reformat unrelated code, don't edit `db.sqlite3`, `media/`, or `.venv/`.

## Repo facts

- Private messaging lives in: `PrivateMessage` / `PrivateMessageImage` (`blog/models.py`), inbox helpers (`blog/helpers/messaging.py`: `thread_queryset`, `conversations_for`, `mark_thread_read`, `serialize_private_message`, `unread_count_for`), views in `blog/views/inbox.py`, form `PrivateMessageForm` (`blog/forms.py`), template `templates/private_messages.html`, JS `static/js/private_messages.js`, `static/js/private_message_search.js`, `static/js/private_message_lightbox.js`, and `static/js/inbox_live.js`.
- Inbox routes: `/inbox/`, `/inbox/<username>/`, API `/api/private-messages/` (GET list with `with`, `since_id`, `before_id`, `around_id`, `q`, `receipt_ids`; POST JSON/multipart; PATCH/DELETE on `/api/private-messages/<id>/`). `/api/conversations/` refreshes inbox rows and the Messages badge. `/api/users/?q=` searches members for mentions, hide-from, new chat, and share.
- `docs/` holds historical implementation plans and is not current API documentation.
- `README.md` is the canonical feature/API/setup documentation.
