# Message Board (Django)

A Django social blog application with user accounts, posts, replies, likes, favorites, hashtags, profiles, private messaging, admin tools, and file uploads. This project was migrated from Flask while preserving the redesigned UI, URL paths, and JSON private-message API.

## Features

- User signup/login/logout with hashed passwords and 7-day sessions
- Post messages with multiple image attachments, @mentions, hidden_from, and hashtags
- Like/unlike and favorite posts
- Reply to posts and edit/delete replies
- Hashtag support with clickable hashtag pages
- User profiles and editable bio/profile picture
- Follow/unfollow users and view a users directory
- Private messaging with image attachments and a polling JSON API
- Admin dashboard for managing users, public messages, and private messages
- Admin ban/unban users, delete accounts, messages, and replies
- File upload support for images and profile pictures
- SQLite database with Django models and migrations

## Requirements

- Python 3.11+ recommended
- Django 5.2.x
- itsdangerous (used by `import_legacy` to decrypt Flask private messages)

## Installation

1. Create a Python virtual environment and activate it:

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Apply database migrations:

   ```bash
   python manage.py migrate
   ```

4. The app stores uploads in `media/` by default (`MEDIA_ROOT`). The directory is created automatically when files are saved.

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

## Importing legacy Flask JSON data

If you still have the old Flask files in the project root, import them after migrating:

```bash
python manage.py import_legacy
```

Optional: point at another directory:

```bash
python manage.py import_legacy --path /path/to/legacy/files
```

The command imports `users.json`, `messages.json`, and `private_messages.json` when they are present. The app also works with an empty database if those files are missing.

Password notes:

- Werkzeug `pbkdf2:sha256:...` hashes from the Flask app are accepted at login and upgraded to Django hashes.
- Werkzeug `scrypt:...` hashes are accepted when the running Python interpreter provides `hashlib.scrypt`. If a hash cannot be verified, the user must reset the password.
- Private messages encrypted with the Flask `itsdangerous` serializer are decrypted during import when possible. If decryption fails, the stored value is imported as plaintext.

## Environment Variables

- `SECRET_KEY`: Django secret key. Set a strong value in production.
- `DEBUG`: Set to `0`/`false` to disable debug mode. Defaults to enabled for local development.
- `ALLOWED_HOSTS`: Comma-separated hostnames. Defaults to `localhost,127.0.0.1,[::1],testserver`.
- `ADMIN_PASSWORD`: Password for the custom `/admin` panel. Defaults to `Cot77303`.
- `UPLOAD_FOLDER`: Optional override for `MEDIA_ROOT`. Defaults to `media/`.
- `PRIVATE_MSG_KEY`: Optional key used when decrypting legacy private messages.
- `TIME_ZONE`: Django time zone. Defaults to `UTC`.

## Default Admin Access

- Admin panel password default: `Cot77303`
- Access the admin panel at `/admin`

This custom admin panel is separate from Django's built-in admin site.

## Data Storage

The app persists data in SQLite (`db.sqlite3`) using Django models:

- Users, bios, profile pictures, bans, follows, and favorites
- Messages, likes, replies, hidden_from, and image filenames
- Private messages with images, read state, and hidden_from

Uploaded files are stored under `MEDIA_ROOT` and served at `/uploads/<filename>`.

## App Routes

- `/` - Home feed (requires login)
- `/signup` - Create a new account
- `/login` - Login page
- `/logout` - Log out
- `/change_password` - Change password
- `/post` - Create a post
- `/like/<id>` - Like or unlike a post
- `/favorite/<id>` - Favorite a post
- `/favorites` - View favorite posts
- `/unfavorite/<id>` - Remove a favorite
- `/reply/<id>` - Reply to a post
- `/edit/<id>` / `/delete/<id>` - Edit or delete a post
- `/edit_reply/<id>/<reply>` / `/delete_reply/<id>/<reply>` - Edit or delete a reply
- `/profile/<username>` - View a user's public profile
- `/my_profile` - Edit current user's profile
- `/users` - Users directory
- `/follow/<username>` / `/unfollow/<username>` - Follow graph
- `/hashtag/<tag>` - View hashtag feed
- `/private_messages` - Private message UI
- `/api/private_messages` - JSON API for private messages (`GET` with optional `since_id`, `POST` JSON)
- `/uploads/<filename>` - Uploaded images
- `/about` - About page
- `/admin` - Admin login/dashboard
- `/admin/messages` - Moderate public messages
- `/admin/private_messages` - Moderate private messages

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
