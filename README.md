# Message Board

A Django social blog application with user accounts, posts, replies, likes, favorites, hashtags, profiles, private messaging, and file uploads.

## Features

- User signup, login, and logout with Django authentication and 7-day sessions
- Post messages with image attachments, @mentions, hidden-from visibility, and hashtags
- Like and favorite posts
- Reply to posts and edit or delete replies
- Hashtag pages
- User profiles with editable bio and profile picture
- Follow/unfollow users and browse a users directory
- Private messaging with image attachments and a polling JSON API
- Django admin for managing users, posts, replies, and private messages
- Ban/unban users from Django admin
- SQLite database with Django models and migrations

## Requirements

- Python 3.11+ recommended
- Django 5.2.x
- Pillow

## Installation

1. Create a Python virtual environment and activate it:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Apply database migrations:

   ```bash
   python manage.py migrate
   ```

4. Create an admin account:

   ```bash
   python manage.py createsuperuser
   ```

5. Uploaded files are stored in `media/` by default (`MEDIA_ROOT`). Django creates the directory when files are saved.

## Running the App

From the project root:

```bash
python manage.py runserver 8000
```

Then open [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

Useful checks:

```bash
python manage.py check
python manage.py makemigrations
python manage.py migrate
```

## Environment Variables

- `SECRET_KEY`: Django secret key. Set a strong value in production.
- `DEBUG`: Set to `0`/`false` to disable debug mode. Defaults to enabled for local development.
- `ALLOWED_HOSTS`: Comma-separated hostnames. Defaults to `localhost,127.0.0.1,[::1],testserver`.
- `UPLOAD_FOLDER`: Optional override for `MEDIA_ROOT`. Defaults to `media/`.
- `TIME_ZONE`: Django time zone. Defaults to `UTC`.

## Admin Access

Staff users can open Django admin at [http://127.0.0.1:8000/admin/](http://127.0.0.1:8000/admin/).

Use the user admin actions to ban or unban accounts. Banned users are logged out of the site on their next request.

## Data Storage

The app persists data in SQLite (`db.sqlite3`) using Django models:

- Users, bios, profile pictures, bans, follows, and favorites
- Messages, likes, replies, hidden-from lists, and attached images
- Private messages with images, read state, and hidden-from lists

Uploaded files are stored under `MEDIA_ROOT` and served at `/media/`.

## App Routes

- `/` - Home feed (requires login)
- `/signup/` - Create a new account
- `/login/` - Login page
- `/logout/` - Log out (POST)
- `/password/change/` - Change password
- `/messages/new/` - Create a post
- `/messages/<id>/like/` - Like or unlike a post
- `/messages/<id>/favorite/` - Favorite a post
- `/favorites/` - View favorite posts
- `/messages/<id>/unfavorite/` - Remove a favorite
- `/messages/<id>/reply/` - Reply to a post
- `/messages/<id>/edit/` / `/messages/<id>/delete/` - Edit or delete a post
- `/replies/<id>/edit/` / `/replies/<id>/delete/` - Edit or delete a reply
- `/users/<username>/` - View a user's public profile
- `/profile/` - Edit current user's profile
- `/users/` - Users directory
- `/users/<username>/follow/` / `/users/<username>/unfollow/` - Follow graph
- `/hashtags/<tag>/` - View hashtag feed
- `/inbox/` - Private message conversation list
- `/inbox/<username>/` - One-to-one conversation thread
- `/api/private-messages/` - JSON API for private messages (`GET` with `with` and optional `since_id`, `POST` JSON or multipart)
- `/media/<path>` - Uploaded images
- `/about/` - About page
- `/admin/` - Django admin

## Notes

- Sessions last 7 days.
- Uploaded image files are restricted to `png`, `jpg`, `jpeg`, and `gif`.
- The app checks for offensive words and selected HTML tags in messages.
- CSRF protection is enabled. Browser forms include `{% csrf_token %}`, and `static/js/private_messages.js` sends the CSRF token on JSON `POST` requests.

## Development

- Templates live in `templates/`
- Static assets and JS live in `static/`
- Application code lives in `blog/`
- Project settings live in `config/`

## License

This repository does not include a specific license file. Add one if you want to clarify reuse terms.
