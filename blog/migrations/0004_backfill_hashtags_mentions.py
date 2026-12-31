import re

from django.db import migrations

HASHTAG_RE = re.compile(r'(?<![\w#])#(\w{1,64})(?!\w)', re.UNICODE)
MENTION_RE = re.compile(r'(?<![\w@])@([\w+-]+(?:\.[\w+-]+)*)', re.UNICODE)


def backfill_tags_and_mentions(apps, schema_editor):
    Hashtag = apps.get_model('blog', 'Hashtag')
    Message = apps.get_model('blog', 'Message')
    User = apps.get_model('blog', 'User')

    for msg in Message.objects.all().iterator():
        tag_names = list(dict.fromkeys(
            m.group(1).lower() for m in HASHTAG_RE.finditer(msg.text or '')
        ))
        tags = [Hashtag.objects.get_or_create(name=name)[0] for name in tag_names]
        msg.hashtags.set(tags)

        usernames = list(dict.fromkeys(
            m.group(1) for m in MENTION_RE.finditer(msg.text or '')
        ))
        users = User.objects.filter(
            username__in=usernames,
            is_active=True,
            banned=False,
        )
        msg.mentions.set(users)


class Migration(migrations.Migration):
    dependencies = [
        ('blog', '0003_model_updates_and_blocks'),
    ]

    operations = [
        migrations.RunPython(backfill_tags_and_mentions, migrations.RunPython.noop),
    ]
