# Message Board

A Django social community application with user accounts, posts, image attachments, replies, likes, favorites, quotes, exact hashtags and mentions, a following feed, profiles, user blocking and muting, activity notifications, content reports, private messaging, and password reset by email. Migrated from an earlier Flask prototype to Django 5.2.

## Features

- **Accounts & sessions:** signup, login, POST-only logout, 7-day sessions (saved only when modified, not on every request), password change, password reset by email with single-use expiring links, unique emails when an address is set, and self-serve account deletion with password confirmation.
- **Ban moderation:** ban/unban from Django admin. Banned users are logged out on their next request, cannot log in, and their accounts and posts are hidden from feeds, profiles, hashtags, directory, mentions, chats, follow/block/mute actions, and uploaded media. Ban status is only revealed after a correct password is supplied.
- **Posts & visibility:** text posts with up to 5 images, optional quote of another visible post, per-post `hidden_from` visibility, and `@username` mentions. `hidden_from` and block rules are enforced on Home, profiles, hashtag pages, favorites, post permalinks, search, quotes, shares, and like/favorite/reply endpoints (hidden post IDs return 404). Quote posts may omit a comment; if the original is later hidden, deleted, or blocked, viewers see “Post unavailable”.
- **Feeds:** **All posts** and **Following** tabs, server-side search across visible posts, and paginated lists everywhere (Home, profile, hashtag, favorites, directory). Composer text is saved as a browser draft until you post. Timestamps show relative time such as `2h ago`.
- **Interactions:** like/unlike, save/favorite, replies, quotes, share-to-DM, and owner editing/deleting. Replies can include up to 3 images, likes, and one level of nested replies. Post editing supports text, `hidden_from`, adding new images, and removing existing images. Invalid profile and edit forms re-render with your input intact and inline errors linked via `aria-describedby`.
- **Hashtags & mentions:** normalized `Hashtag` tags (`#art` never matches `#artist`, case-insensitive URLs) on posts and replies, exact `@username` mention links, and a recent-mentions list on your own profile with links to post permalinks.
- **Notifications:** in-app alerts for mentions, replies, likes, reply likes, quotes, and follows, with an unread badge and a `/notifications/` page. Self-actions, blocks, mutes, bans, disabled notification kinds, and posts hidden from you do not create visible notifications. Per-kind toggles live on **My Profile**.
- **Reports:** members can report a post, reply, or profile. Reports stay private to staff and can be resolved, dismissed, or used to ban the reported user from Django admin.
- **Profiles & follow graph:** editable bio, optional email, and profile picture; follow/unfollow with follower/following counts; Following tab shows posts from people you follow plus your own posts. Profiles have **Posts** and **Likes** tabs, and you can pin one of your own posts to the top of Posts. Like counts open a list of visible likers.
- **Blocks:** blocking removes follow relationships in both directions, prevents follows and private messages, and hides posts between the two accounts. Manage or unblock accounts from **My Profile → Blocked users** or a user's profile.
- **Mutes:** muting hides that person's posts from Home, Following, hashtag pages, search, and favorites, and hides their notifications. Profiles, follows, and private messages stay available. Manage mutes from a profile or **My Profile → Muted users**.
- **Private messaging:** 1:1 threaded inbox with unread badges, image attachments (including image-only messages), JSON polling API with `since_id` / `before_id` / `around_id` cursors, in-thread search (`q`), inbox-wide message search, conversation pin/mute, shared-post cards, read receipts (`receipt_ids` / `read_at`), and edit/delete of your own messages (soft-deleted records stay in the thread). Also: `Load older` history, automatic pause while the tab is hidden, backoff on network failures, and browser-local timestamps. Muting a conversation keeps the thread in the inbox and leaves it out of the nav unread badge.
- **Admin:** Django admin for users, posts, replies, hashtags, blocks, mutes, conversation pins/mutes, private messages, notifications, and reports, using searchable `autocomplete_fields` instead of full-table dropdowns.
- **Self-contained frontend:** Inter and Space Grotesk variable fonts and Font Awesome Free are served locally (no Google Fonts or CDN requests, includes license files).

## Requirements

- Python **3.11–3.13** recommended (Django 5.2 LTS; verified on Python 3.13.18, Django 5.2.20, Pillow 13). Avoid brand-new Python releases that Django 5.2 does not officially support yet.
- Packages in `requirements.txt`: `Django>=5.2,<6` and `Pillow>=10.0.0`.

## Installation

1. Create a Python 3.13 virtual environment and activate it. With standard `venv`:

   ```bash
   python3.13 -m venv .venv
   source .venv/bin/activate
   ```

   Or with [`uv`](https://docs.astral.sh/uv/):

   ```bash
   uv venv --python 3.13 .venv
   uv pip install --python .venv/bin/python -r requirements.txt
   ```

2. If you used standard `venv` (or an activated `.venv`), install dependencies:

   ```bash
   .venv/bin/python -m pip install -r requirements.txt
   ```

   This checkout's existing `.venv` was created with `uv` and may not include `pip`. In that case:

   ```bash
   uv pip install --python .venv/bin/python -r requirements.txt
   ```

3. Apply database migrations:

   ```bash
   .venv/bin/python manage.py migrate
   ```

4. Create an admin account (optional, for `/admin/`):

   ```bash
   .venv/bin/python manage.py createsuperuser
   ```

5. Run the development server:

   ```bash
   .venv/bin/python manage.py runserver 8000
   ```

   Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

A ready-to-use `.venv` (Python 3.13) is already present in this working directory after setup; it is ignored by git.

## Running Checks and Tests

```bash
.venv/bin/python manage.py check                   # Django system checks + recursive compilation of all templates
.venv/bin/python manage.py makemigrations --check  # Verify no model changes are missing migrations
.venv/bin/python manage.py test                    # Automated test suite (isolated test DB and temp media)
.venv/bin/ruff check .                             # Lint, after installing requirements-dev.txt
```

`python manage.py test` runs against Django's isolated test database and temporary upload directories; your local `db.sqlite3` and `media/` files are not touched.

## Upload Limits and Normalization

Configured in `config/settings.py`:

- **Formats:** PNG, JPEG, and GIF (extension *and* Pillow-decoded format must match; spoofed extensions and non-images are rejected before any database row is created).
- **Limits:** 5 MB per image (`MAX_IMAGE_FILE_SIZE`), 5 images per post (`MAX_IMAGES_PER_POST`) and per private message (`MAX_IMAGES_PER_PM`), 3 images per reply (`MAX_IMAGES_PER_REPLY`), 40 MP source pixel cap (`MAX_IMAGE_PIXELS`), max 300 GIF frames (`MAX_GIF_FRAMES`).
- **Text lengths:** posts 5,000 characters, private messages 5,000, replies 1,000, bio 500. Quote posts may have empty text; replies need text or at least one image.
- **Normalization:** JPEG, PNG, and GIF images are re-encoded via Pillow — orientation EXIF is applied, other EXIF metadata (including GPS location) is stripped, and images are downscaled to fit `MAX_IMAGE_DIMENSION` (1920 px; avatars `AVATAR_MAX_DIMENSION` = 512 px). JPEGs save as quality-85 progressive JPEG; images with transparency save as PNG. Animated GIFs are re-encoded with animation preserved so trailing polyglot payloads are discarded. Stored filenames are random UUIDs rather than the original client name.
- **Authorized media:** `/media/` is served by Django for signed-in members only. Profile pictures require an active, non-banned owner. Post and reply images follow the same visibility rules as the posts themselves. Private-message images are limited to the two participants in an available conversation. Staff can read stored media for moderation.
- **Atomicity & cleanup:** all image validation/normalization happens before any database write. Database creation runs inside `transaction.atomic()` and uploaded storage files are tracked and deleted immediately if creation fails. Deleting rows or replacing profile pictures deletes stored files via `transaction.on_commit`, so a rolled-back transaction never deletes a file still referenced by the database.

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `SECRET_KEY` | Dev-only key | Set a strong secret in production. Startup fails if `DEBUG=0` with the default key. |
| `DEBUG` | `1` (`true`) | Set `0`/`false`/`no`/`off` to disable debug mode. |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1],testserver` | Comma-separated hostnames. |
| `CSRF_TRUSTED_ORIGINS` | Empty | Comma-separated trusted origins (e.g. `https://example.com`) for HTTPS deployments. |
| `DATABASE_PATH` | `BASE_DIR/db.sqlite3` | SQLite database file path. |
| `MEDIA_ROOT` | `BASE_DIR/media` | Upload directory (`UPLOAD_FOLDER` is also accepted as a legacy fallback name). |
| `TIME_ZONE` | `UTC` | Server timezone used for non-JS fallback dates. Chat and post timestamps are localized in the browser via JavaScript. |
| `EMAIL_BACKEND` | SMTP if `EMAIL_HOST` set, else console | Django email backend class. |
| `EMAIL_HOST` / `EMAIL_PORT` | Empty / `587` | SMTP server settings. |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | Empty | SMTP credentials. |
| `EMAIL_USE_TLS` | `true` | Enable STARTTLS for SMTP. |
| `DEFAULT_FROM_EMAIL` | `Message Board <noreply@localhost>` | From header on password-reset emails. |
| `EMAIL_FILE_PATH` | `BASE_DIR/sent_emails` | Output folder when using `django.core.mail.backends.filebased.EmailBackend`. |
| `PASSWORD_RESET_TIMEOUT` | `86400` (24 h) | Password reset token validity in seconds. |
| `SECURE_SSL_REDIRECT` | `true` when `DEBUG=0` | Redirect HTTP to HTTPS in production. Set `0` only behind a properly configured proxy handling HTTPS. |
| `SESSION_COOKIE_SECURE` / `CSRF_COOKIE_SECURE` | `true` when `DEBUG=0` | Secure cookies in production. |
| `SECURE_HSTS_SECONDS` | `0` | Set to e.g. `31536000` once HTTPS is confirmed to enable HSTS (includes subdomains). |
| `TRUST_PROXY_SSL_HEADER` | `false` | Set `1` behind a TLS-terminating reverse proxy to trust `X-Forwarded-Proto`. |
| `TRUST_PROXY_CLIENT_IP` | `false` | Set `1` only behind a trusted proxy that sets `X-Forwarded-For`, so rate limits key on the real client IP. |

### Password Reset Email in Local Development

By default emails print to the terminal console. To write them as files instead:

```bash
EMAIL_BACKEND=django.core.mail.backends.filebased.EmailBackend \
EMAIL_FILE_PATH="$PWD/sent_emails" \
python manage.py runserver
```

`sent_emails/` is gitignored. Add an email address at signup or under **My Profile → Edit Profile** so an account can receive reset links. Password reset responses are identical for existing and non-existing emails (no account enumeration).

## Rate Limiting

Lightweight rate limits use Django's cache framework and return HTTP `429` with `Retry-After`. Defaults live in `RATE_LIMITS` in `config/settings.py`:

- Login: 10 failed/attempted POSTs per 5 minutes per IP + username (GET page loads are never limited). Password change and account deletion reuse this limit, keyed by IP and signed-in user.
- Signup: 10/hour per IP.
- Password reset requests: 5/hour per IP.
- Posts: 30/5 min, including post edits, post deletes, and profile updates; replies: 60/5 min, including reply edits and deletes; private messages: 60/5 min, including API edit/delete; social actions (like/favorite/follow/block): 120/5 min; reports: 20/5 min.
- Authenticated limits are keyed by IP and user id so one account cannot exhaust another account's bucket on the same IP.

The default `LocMemCache` is per-process and resets on restart; use a shared cache backend (such as Redis) when running multiple production worker processes.

Rate-limit keys use `REMOTE_ADDR` by default. Set `TRUST_PROXY_CLIENT_IP=1` only behind a trusted reverse proxy that overwrites `X-Forwarded-For`. Do not enable it on a directly exposed server.

## App Routes

- `/` — Home feed (`?feed=all` or `?feed=following`, `?q=` search, `?page=` pagination; requires login)
- `/messages/new/` — Create a post (`POST` only; `/` composer posts here)
- `/messages/<id>/` — Single post permalink with replies (requires login and visibility)
- `/messages/<id>/like/` `/favorite/` `/unfavorite/` `/reply/` `/pin/` `/unpin/` — `POST` interaction endpoints
- `/messages/<id>/likes/` — People who liked a visible post
- `/messages/<id>/quote/` `/share/` — Quote a post (GET/POST) or share it to a private message (GET/POST)
- `/media/<path>` — Authorized upload serving for profile, post, reply, and private-message images (requires login)
- `/messages/<id>/edit/` `/delete/` `/report/` — Edit (GET/POST), delete (`POST`), or report (`POST`) a post
- `/replies/<id>/like/` `/edit/` `/delete/` `/report/` — Like (`POST`), edit, delete, or report a reply
- `/favorites/` — Saved posts (requires login)
- `/hashtags/<tag>/` — Exact hashtag feed (requires login, case-insensitive tag name)
- `/users/` — Users directory (`?q=` search by username or bio; requires login, paginated)
- `/users/<username>/` — Profile, posts, follow/message/block/report controls (requires login)
- `/users/<username>/follow/` `/unfollow/` `/block/` `/unblock/` `/mute/` `/unmute/` `/report/` — `POST` relationship and report endpoints
- `/users/<username>/?tab=likes` — Liked posts visible to the current viewer
- `/notifications/` — Activity notifications (requires login; visiting marks visible items read)
- `/profile/` — Edit current user's profile, post composer, posts, likes, notification preferences, blocked-users list, and muted-users list
- `/profile/notifications/` — Save notification kind toggles (`POST`)
- `/profile/delete/` — Delete the current account after confirming the password
- `/login/`, `/signup/`, `/logout/` (`POST`), `/about/` — Auth and about pages
- `/password/change/` — Change password
- `/password-reset/`, `/password-reset/done/`, `/password-reset/<uidb64>/<token>/`, `/password-reset/complete/` — Password reset flow
- `/inbox/`, `/inbox/?q=` — Private message inbox and inbox-wide message search
- `/inbox/<username>/`, `/inbox/<username>/?around_id=` — Conversation thread, optionally jumped to a search hit
- `/inbox/<username>/pin/` `/unpin/` `/mute/` `/unmute/` — `POST` conversation pin and mute toggles
- `/api/private-messages/` — JSON private message API (see below)
- `/api/private-messages/<id>/` — `PATCH` edit or `DELETE` soft-delete one of your own private messages
- `/api/conversations/` — JSON inbox summary used to refresh conversation rows and the Messages badge
- `/api/users/?q=` — JSON username search for mentions, hide-from, new chat, and share
- `/admin/` — Django admin
- Unknown URLs render a custom 404 page with recovery links and a small **Lost Dispatch** browser game

### Private Message JSON API

Requires an authenticated session (returns `401` JSON otherwise; CSRF header `X-CSRFToken` required on `POST`, `PATCH`, and `DELETE`). Blocked conversations return `403`. Banned sessions calling `/api/` also receive JSON `401` instead of an HTML login redirect. JSON `message` values must be strings.

Each message object is `{id, sender, receiver, message, images, read, read_at, edited_at, deleted, created_at, shared_post}`. Datetimes are ISO-8601 strings or `null`. `shared_post` is `null` unless the message shares a post: `{id, available: true, author, text, url}` when the viewer can still see that post, or `{id, available: false}` otherwise. A deleted message keeps its row so thread order and read state survive: `deleted: true`, `message: ""`, `images: []`, `edited_at: null`, `shared_post: null`.

- `GET /api/private-messages/?with=<username>` returns the latest page of messages in ascending order:
  `{"results": [...], "has_more": true|false, "receipts": []}`.
  - Optional `since_id=<id>`: returns messages with `id > since_id` (ascending, up to `PM_PAGE_SIZE` per call) for live polling. When `has_more` is true, the client keeps polling to drain the backlog.
  - Optional `before_id=<id>`: returns messages with `id < before_id` (ascending page of older history) for `Load older`. Cannot be combined with `since_id`; invalid cursors return `400`.
  - Optional `q=<term>`: in-thread search. Case-insensitive substring match on non-deleted message text, newest first (`-id`), up to `PM_PAGE_SIZE`. Response `{results, has_more, receipts}`. Empty/whitespace or terms longer than 100 characters return `400`. Cannot be combined with `since_id`, `before_id`, or `around_id`. Does not mark the thread read.
  - Optional `around_id=<id>`: returns an ascending window of up to `PM_PAGE_SIZE` messages that includes the target, roughly half older and half newer. Response adds `has_older` and `has_newer`; `has_more` equals `has_older`. Invalid ids return `400`; a target that is not in this thread returns `404 {"error":"message not found"}`. Cannot be combined with `since_id`, `before_id`, or `q`. Does not mark the thread read.
  - Optional `receipt_ids=<id>,<id>`: combinable with any mode. Comma-separated positive integers, max 200. Invalid values return `400 {"error":"invalid receipt_ids"}`. `receipts` lists `{id, read, read_at}` for those ids that exist in this thread **and** were sent by the current user, sorted by id.
  - Polls and initial loads mark incoming messages in the thread as read **only** when unread incoming messages exist (`read=true` and `read_at` set to now). Search and `around_id` fetches do not.
- `POST /api/private-messages/`:
  - JSON body: `{"receiver": "username", "message": "text"}` (`message` must be non-empty for JSON requests; send image-only messages as multipart).
  - Multipart body: `receiver`, `message` (or `text`), and image files under `images` (legacy `pm_images` field name also accepted).
  - Returns `201` with the serialized message plus `status: "success"`. Validation errors return `400` with `{"error": "..."}`.
- `PATCH /api/private-messages/<id>/`:
  - JSON body `{"message": "..."}`. Only the sender may edit. Unknown ids return `404`. The other participant trying to edit returns `403 {"error":"you can only edit your own messages"}`; non-participants get `404` so message existence is not leaked. Deleted messages return `400 {"error":"cannot edit a deleted message"}`.
  - Text is newline-normalized and stripped. Longer than 5,000 characters returns `400 {"error":"message is too long"}`. Empty text is allowed only when the message still has images; otherwise `400 {"error":"message or image required"}`. Invalid or non-object JSON returns `400`.
  - Unchanged text is a no-op (`edited_at` stays as-is). Changed text sets `edited_at` and returns `200` with the serialized message plus `status: "success"`.
- `DELETE /api/private-messages/<id>/`:
  - Only the sender may delete. Unknown ids return `404`. The other participant trying to delete returns `403 {"error":"you can only delete your own messages"}`; non-participants get `404`.
  - Soft-deletes the row (`deleted=true`, text cleared, `edited_at` cleared) and removes related image rows/files. Already-deleted messages return the same `200 {"status":"success","id":<id>,"deleted":true}`.

## Production Deployment Notes

1. Set `SECRET_KEY`, `DEBUG=0`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` (if needed), and email/SMTP environment variables.
2. Collect static assets and serve `STATIC_ROOT` (`staticfiles/`) at `/static/` from your web server:

   ```bash
   python manage.py collectstatic --noinput
   python manage.py check --deploy
   ```

   Static files use `AppStaticFilesStorage` (manifest content-hashed URLs in production after `collectstatic`, plain URLs in development and tests without requiring `collectstatic`).
3. Proxy `MEDIA_URL` (`/media/`) to Django in every environment, including production. Do not alias `MEDIA_ROOT` as a public static directory: uploaded files are authorized per request (login, post visibility, blocks, bans, and private-message participants). Set `X-Content-Type-Options: nosniff` at the proxy as well (Django's `SecurityMiddleware` already sends it).
4. Run behind WSGI (`config.wsgi:application`) or ASGI (`config.asgi:application`). SQLite is suitable for small single-host deployments; for multi-process heavy concurrent writes consider PostgreSQL.

## Security Notes

- CSRF protection is enabled; forms include `{% csrf_token %}` and JS JSON/multipart requests send `X-CSRFToken`.
- A strict Content Security Policy is set on site pages (`script-src 'self'`, `style-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`); all site scripts and styles are external static files. Django's `/admin/` paths are excluded from this header because Django's built-in admin uses inline scripts.
- Password hashing, session rotation on login, safe redirect host validation, and `X-Frame-Options: DENY` are enabled.
- Uploaded images are re-encoded, stored under UUID filenames, and served only through the authorized `/media/` view.
- Hidden or blocked posts and replies return 404 on edit, delete, and unpin, matching the rest of the visibility rules. Banned usernames 404 on inbox and relationship endpoints.

## Data Storage

SQLite (`db.sqlite3`) stores users, profiles, bans, follow graph, blocks, mutes, posts, quotes, pins, tags, mentions, likes, favorites, hidden-from lists, replies, notifications, reports, private messages, conversation pins/mutes, and unread state. Uploaded files are stored under `MEDIA_ROOT`. Neither `db.sqlite3`, `media/`, `staticfiles/`, nor `.venv/` is tracked by git.

## Project Structure

- `config/` — Django settings, root URLs, WSGI/ASGI entry points
- `blog/` — Models, forms, image uploads, rate limiting, middleware/CSP, custom checks, admin, migrations, tests (`blog/tests/`)
- `blog/views/` — Request handlers split into auth, posts, social, inbox, and media modules
- `blog/helpers/` — Text, visibility, notifications, messaging, and media-access helpers
- `templates/` — Server-rendered templates and reusable partials (`templates/includes/`)
- `static/` — CSS design system, JS modules, self-hosted fonts and Font Awesome, real PNG/ICO icons

## Third-Party Asset Licenses

Font files in `static/fonts/` (Inter and Space Grotesk) are licensed under the SIL Open Font License 1.1 (license files alongside them). Font Awesome Free in `static/vendor/fontawesome/` is licensed under Font Awesome Free License (see `LICENSE.txt` in that folder).

This repository does not include a specific license file for the project code itself. Add one if you want to clarify reuse terms.
