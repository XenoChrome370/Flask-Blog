import json
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from blog.models import Message, PrivateMessage, Reply, User


def _load_json(path):
    if not path.exists():
        return None
    with path.open('r', encoding='utf-8') as handle:
        return json.load(handle)


def _parse_timestamp(value):
    if not value:
        return timezone.now()
    if isinstance(value, datetime):
        dt = value
    else:
        dt = parse_datetime(str(value))
        if dt is None:
            try:
                dt = datetime.fromisoformat(str(value))
            except ValueError:
                return timezone.now()
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _decrypt_private_text(token):
    if not token:
        return ''
    keys = []
    for candidate in (
        getattr(settings, 'PRIVATE_MSG_KEY', None),
        settings.SECRET_KEY,
        'XenoChrome',
        'dev-private-msg-key',
    ):
        if candidate and candidate not in keys:
            keys.append(candidate)
    try:
        from itsdangerous import BadSignature, URLSafeSerializer
    except ImportError:
        return token.replace('\\n', '\n')

    for key in keys:
        serializer = URLSafeSerializer(key, salt='private-message-salt')
        try:
            plain = serializer.loads(token)
            return str(plain).replace('\\n', '\n')
        except BadSignature:
            continue
        except Exception:
            continue
    return str(token).replace('\\n', '\n')


class Command(BaseCommand):
    help = (
        'Import legacy Flask JSON data (users.json, messages.json, '
        'private_messages.json) into the Django database.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--path',
            default=str(settings.BASE_DIR),
            help='Directory containing the legacy JSON files (default: project root).',
        )

    def handle(self, *args, **options):
        base = Path(options['path'])
        users_data = _load_json(base / 'users.json')
        messages_data = _load_json(base / 'messages.json')
        pms_data = _load_json(base / 'private_messages.json')

        if users_data is None and messages_data is None and pms_data is None:
            self.stdout.write(self.style.WARNING(
                f'No legacy JSON files found in {base}. Nothing to import.'
            ))
            return

        created_users = 0
        if users_data:
            for item in users_data:
                username = (item.get('username') or '').strip()
                if not username:
                    continue
                user, created = User.objects.get_or_create(username=username)
                user.bio = item.get('bio') or ''
                user.profile_picture = item.get('profile_picture') or ''
                user.banned = bool(item.get('banned', False))
                password = item.get('password') or ''
                if created:
                    if password:
                        # Store the Werkzeug hash directly; User.check_password
                        # accepts pbkdf2/scrypt legacy hashes and upgrades them.
                        user.password = password
                    else:
                        user.set_unusable_password()
                    created_users += 1
                user.save()
            self.stdout.write(self.style.SUCCESS(
                f'Users imported/updated: {len(users_data)} (new: {created_users}).'
            ))

            for item in users_data:
                username = (item.get('username') or '').strip()
                user = User.objects.filter(username=username).first()
                if not user:
                    continue
                following_names = item.get('following') or []
                targets = User.objects.filter(username__in=following_names)
                user.following.add(*targets)
                follower_names = item.get('followers') or []
                followers = User.objects.filter(username__in=follower_names)
                for follower in followers:
                    follower.following.add(user)

        index_to_message = {}
        created_messages = 0
        if messages_data:
            if Message.objects.exists():
                self.stdout.write(self.style.WARNING(
                    'Messages already exist in the database; skipping messages.json import '
                    'to avoid duplicates.'
                ))
                for idx, msg in enumerate(Message.objects.order_by('id')):
                    index_to_message[idx] = msg
            else:
                for idx, item in enumerate(messages_data):
                    author_name = item.get('username') or item.get('sender') or ''
                    author = User.objects.filter(username=author_name).first()
                    if not author:
                        self.stdout.write(self.style.WARNING(
                            f'Skipping message {idx}: author "{author_name}" not found.'
                        ))
                        continue
                    msg = Message(
                        author=author,
                        text=item.get('message') or '',
                        image_filenames=list(item.get('image_filenames') or []),
                    )
                    msg.save()
                    timestamp = _parse_timestamp(item.get('timestamp'))
                    Message.objects.filter(pk=msg.pk).update(timestamp=timestamp)
                    msg.timestamp = timestamp

                    liked_names = item.get('liked_by') or []
                    likers = User.objects.filter(username__in=liked_names)
                    msg.liked_by.add(*likers)

                    hidden_names = item.get('hidden_from') or []
                    hidden_users = User.objects.filter(username__in=hidden_names)
                    msg.hidden_from.add(*hidden_users)

                    for reply_text in item.get('replies') or []:
                        reply_text = str(reply_text)
                        if ': ' in reply_text:
                            reply_author_name, reply_body = reply_text.split(': ', 1)
                        else:
                            reply_author_name, reply_body = author_name, reply_text
                        reply_author = User.objects.filter(username=reply_author_name).first() or author
                        Reply.objects.create(message=msg, author=reply_author, text=reply_body)

                    index_to_message[idx] = msg
                    created_messages += 1
                self.stdout.write(self.style.SUCCESS(
                    f'Messages imported: {created_messages}.'
                ))

        if users_data and index_to_message:
            for item in users_data:
                user = User.objects.filter(username=item.get('username')).first()
                if not user:
                    continue
                fav_ids = []
                for fav in item.get('favorites') or []:
                    try:
                        fav_index = int(fav)
                    except (TypeError, ValueError):
                        continue
                    mapped = index_to_message.get(fav_index)
                    if mapped:
                        fav_ids.append(mapped)
                if fav_ids:
                    user.favorite_messages.add(*fav_ids)

        created_pms = 0
        if pms_data:
            if PrivateMessage.objects.exists():
                self.stdout.write(self.style.WARNING(
                    'Private messages already exist; skipping private_messages.json import.'
                ))
            else:
                for item in pms_data:
                    sender = User.objects.filter(username=item.get('sender')).first()
                    receiver = User.objects.filter(username=item.get('receiver')).first()
                    if not sender or not receiver:
                        continue
                    pm = PrivateMessage.objects.create(
                        sender=sender,
                        receiver=receiver,
                        text=_decrypt_private_text(item.get('message') or ''),
                        images=list(item.get('images') or []),
                        read=bool(item.get('read', False)),
                    )
                    hidden_names = item.get('hidden_from') or item.get('hide_from') or []
                    hidden_users = User.objects.filter(username__in=hidden_names)
                    if hidden_users:
                        pm.hidden_from.set(hidden_users)
                    created_pms += 1
                self.stdout.write(self.style.SUCCESS(
                    f'Private messages imported: {created_pms}.'
                ))

        self.stdout.write(self.style.SUCCESS('Legacy import complete.'))
        self.stdout.write(
            'Password hashes from Werkzeug (pbkdf2:sha256:...) are accepted on login '
            'and upgraded to Django hashes. scrypt hashes require hashlib.scrypt support '
            'in the running Python interpreter.'
        )
