from django.db import connection
from django.test.utils import CaptureQueriesContext

from blog.helpers import unread_count_for, unread_notification_count_for
from blog.models import Message, Notification, PrivateMessage, Reply

from .base import BaseTestCase


class QueryCountTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def _query_count(self, callback):
        with CaptureQueriesContext(connection) as ctx:
            callback()
        return len(ctx.captured_queries)

    def test_home_query_count_stays_bounded_as_feed_grows(self):
        for i in range(3):
            post = Message.objects.create(author=self.bob, text=f'small feed {i}')
            Reply.objects.create(message=post, author=self.carol, text=f'reply {i}')
        small = self._query_count(lambda: self.assertEqual(self.client.get('/').status_code, 200))

        for i in range(12):
            user = self.create_user(f'member{i}')
            post = Message.objects.create(author=user, text=f'grown feed {i}')
            Reply.objects.create(message=post, author=self.bob, text=f'grown reply {i}')
        grown = self._query_count(lambda: self.assertEqual(self.client.get('/').status_code, 200))

        self.assertLessEqual(grown, small + 8)
        self.assertLessEqual(grown, 80)

    def test_profile_query_count_stays_bounded_as_posts_grow(self):
        for i in range(3):
            Message.objects.create(author=self.bob, text=f'profile post {i}')
        small = self._query_count(
            lambda: self.assertEqual(self.client.get(f'/users/{self.bob.username}/').status_code, 200)
        )

        for i in range(12):
            Message.objects.create(author=self.bob, text=f'more profile post {i}')
        grown = self._query_count(
            lambda: self.assertEqual(self.client.get(f'/users/{self.bob.username}/').status_code, 200)
        )

        self.assertLessEqual(grown, small + 8)
        self.assertLessEqual(grown, 80)

    def test_inbox_query_count_stays_bounded_as_conversations_grow(self):
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='hello alice')
        small = self._query_count(lambda: self.assertEqual(self.client.get('/inbox/').status_code, 200))

        for i in range(12):
            other = self.create_user(f'peer{i}')
            PrivateMessage.objects.create(sender=other, receiver=self.alice, text=f'chat {i}')
        grown = self._query_count(lambda: self.assertEqual(self.client.get('/inbox/').status_code, 200))

        self.assertLessEqual(grown, small + 10)
        self.assertLessEqual(grown, 60)

    def test_nav_badge_helpers_do_not_scale_with_notification_volume(self):
        post = Message.objects.create(author=self.alice, text='badge target')
        for i in range(3):
            actor = self.create_user(f'noter{i}')
            Notification.objects.create(
                recipient=self.alice,
                actor=actor,
                kind=Notification.KIND_LIKE,
                message=post,
            )
            PrivateMessage.objects.create(sender=actor, receiver=self.alice, text=f'unread {i}')

        def badges():
            unread_count_for(self.alice)
            unread_notification_count_for(self.alice)

        small = self._query_count(badges)

        for i in range(12):
            actor = self.create_user(f'morenoter{i}')
            Notification.objects.create(
                recipient=self.alice,
                actor=actor,
                kind=Notification.KIND_LIKE,
                message=post,
            )
            PrivateMessage.objects.create(sender=actor, receiver=self.alice, text=f'more unread {i}')

        grown = self._query_count(badges)
        self.assertEqual(grown, small)
        self.assertLessEqual(grown, 20)
