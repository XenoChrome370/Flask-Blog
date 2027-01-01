from django.urls import reverse

from blog.helpers import sync_message_tags_and_mentions, sync_reply_tags_and_mentions
from blog.models import Block, Message, Notification, Reply, Report, User

from .base import BaseTestCase


class NotificationsReportsAndAccountTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def test_notifications_created_for_mention_reply_like_and_follow(self):
        self.client.force_login(self.bob)
        self.client.post('/messages/new/', {'text': 'hello @alice', 'next': '/'})
        post = Message.objects.get(author=self.bob)
        self.client.post(f'/messages/{post.pk}/like/', {'next': '/'})
        self.client.force_login(self.alice)
        self.client.post(f'/messages/{post.pk}/reply/', {'text': 'thanks @carol', 'next': '/'})
        self.client.post(f'/users/{self.bob.username}/follow/', {'next': '/'})

        self.assertTrue(
            Notification.objects.filter(
                recipient=self.alice, actor=self.bob, kind=Notification.KIND_MENTION, message=post
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.bob, actor=self.alice, kind=Notification.KIND_REPLY, message=post
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.bob, actor=self.alice, kind=Notification.KIND_FOLLOW
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.carol, actor=self.alice, kind=Notification.KIND_MENTION, message=post
            ).exists()
        )
        self.assertFalse(
            Notification.objects.filter(recipient=self.bob, actor=self.bob, kind=Notification.KIND_LIKE).exists()
        )

        reply = Reply.objects.get(author=self.alice, message=post)
        self.assertEqual(list(reply.mentions.values_list('username', flat=True)), ['carol'])

        self.client.force_login(self.bob)
        home = self.client.get('/')
        self.assertContains(home, 'Notifications, 2 unread')
        page = self.client.get('/notifications/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'replied to your post')
        self.assertContains(page, 'started following you')
        self.assertEqual(Notification.objects.filter(recipient=self.bob, read=False).count(), 0)

    def test_notifications_skip_self_blocked_hidden_and_banned(self):
        post = Message.objects.create(author=self.alice, text='own @alice')
        sync_message_tags_and_mentions(post)
        self.client.post(f'/messages/{post.pk}/like/', {'next': '/'})
        self.assertFalse(Notification.objects.filter(recipient=self.alice).exists())

        hidden = Message.objects.create(author=self.bob, text='secret @alice')
        hidden.hidden_from.set([self.alice])
        sync_message_tags_and_mentions(hidden)
        from blog.helpers import notify_post_mentions
        notify_post_mentions(hidden)
        self.assertFalse(
            Notification.objects.filter(recipient=self.alice, message=hidden).exists()
        )

        Block.objects.create(blocker=self.alice, blocked=self.carol)
        self.client.force_login(self.carol)
        blocked_post = Message.objects.create(author=self.bob, text='hi @alice')
        self.client.post(f'/users/{self.alice.username}/follow/', {'next': '/users/'})
        self.assertFalse(
            Notification.objects.filter(recipient=self.alice, actor=self.carol).exists()
        )

        self.bob.banned = True
        self.bob.save(update_fields=['banned'])
        Notification.objects.create(
            recipient=self.alice,
            actor=self.bob,
            kind=Notification.KIND_FOLLOW,
        )
        self.client.force_login(self.alice)
        page = self.client.get('/notifications/')
        self.assertNotContains(page, 'bob')
        self.assertEqual(page.context['page_obj'].paginator.count, 0)
        self.assertIsNotNone(blocked_post)

    def test_unlike_and_unfollow_clear_notifications(self):
        post = Message.objects.create(author=self.bob, text='like me')
        self.client.post(f'/messages/{post.pk}/like/', {'next': '/'})
        self.assertEqual(
            Notification.objects.filter(recipient=self.bob, kind=Notification.KIND_LIKE).count(),
            1,
        )
        self.client.post(f'/messages/{post.pk}/like/', {'next': '/'})
        self.assertEqual(
            Notification.objects.filter(recipient=self.bob, kind=Notification.KIND_LIKE).count(),
            0,
        )
        self.client.post(f'/users/{self.bob.username}/follow/', {'next': '/'})
        self.client.post(f'/users/{self.bob.username}/unfollow/', {'next': '/'})
        self.assertEqual(
            Notification.objects.filter(recipient=self.bob, kind=Notification.KIND_FOLLOW).count(),
            0,
        )

    def test_reply_hashtags_and_mentions_are_synced_on_edit(self):
        post = Message.objects.create(author=self.bob, text='thread')
        self.client.post(f'/messages/{post.pk}/reply/', {'text': 'see #Art and @carol', 'next': '/'})
        reply = Reply.objects.get(message=post, author=self.alice)
        self.assertEqual(list(reply.hashtags.values_list('name', flat=True)), ['art'])
        self.assertEqual(list(reply.mentions.values_list('username', flat=True)), ['carol'])

        self.client.post(f'/replies/{reply.pk}/edit/', {'text': 'now @bob only', 'next': '/'})
        reply.refresh_from_db()
        self.assertEqual(list(reply.hashtags.values_list('name', flat=True)), [])
        self.assertEqual(list(reply.mentions.values_list('username', flat=True)), ['bob'])
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.bob, actor=self.alice, kind=Notification.KIND_MENTION, reply=reply
            ).exists()
        )

    def test_reports_require_reason_and_block_self_reports(self):
        post = Message.objects.create(author=self.bob, text='reportable')
        reply = Reply.objects.create(message=post, author=self.bob, text='reply text')
        sync_reply_tags_and_mentions(reply)

        missing = self.client.post(f'/messages/{post.pk}/report/', {'reason': '   ', 'next': '/'})
        self.assertEqual(missing.status_code, 302)
        self.assertEqual(Report.objects.count(), 0)

        self.client.post(f'/messages/{post.pk}/report/', {'reason': 'spam content', 'next': '/'})
        self.client.post(f'/replies/{reply.pk}/report/', {'reason': 'rude reply', 'next': '/'})
        self.client.post(f'/users/{self.bob.username}/report/', {'reason': 'harassment'})
        self.assertEqual(Report.objects.filter(reporter=self.alice, status=Report.STATUS_OPEN).count(), 3)

        own = Message.objects.create(author=self.alice, text='mine')
        self.client.post(f'/messages/{own.pk}/report/', {'reason': 'nope', 'next': '/'})
        self.client.post(f'/users/{self.alice.username}/report/', {'reason': 'nope'})
        self.assertEqual(Report.objects.count(), 3)

        self.client.force_login(self.bob)
        hidden = Message.objects.create(author=self.carol, text='hidden from bob')
        hidden.hidden_from.set([self.bob])
        self.assertEqual(
            self.client.post(f'/messages/{hidden.pk}/report/', {'reason': 'x'}).status_code,
            404,
        )

    def test_staff_can_review_reports_in_admin(self):
        Report.objects.create(
            reporter=self.alice,
            target_type=Report.TARGET_USER,
            reported_user=self.bob,
            reason='please review',
        )
        staff = self.create_user('moderator', is_staff=True, is_superuser=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get('/admin/blog/report/').status_code, 200)
        report = Report.objects.get()
        response = self.client.post('/admin/blog/report/', {
            'action': 'resolve_reports',
            '_selected_action': [str(report.pk)],
            'index': '0',
        })
        self.assertEqual(response.status_code, 302)
        report.refresh_from_db()
        self.assertEqual(report.status, Report.STATUS_RESOLVED)
        self.assertEqual(report.reviewed_by_id, staff.pk)

    def test_account_deletion_requires_password_and_removes_user(self):
        Message.objects.create(author=self.alice, text='gone soon')
        bad = self.client.post('/profile/delete/', {'password': 'wrong-password'})
        self.assertEqual(bad.status_code, 200)
        self.assertTrue(User.objects.filter(pk=self.alice.pk).exists())

        ok = self.client.post('/profile/delete/', {'password': self.PASSWORD})
        self.assertEqual(ok.status_code, 302)
        self.assertFalse(User.objects.filter(username='alice').exists())
        self.assertFalse(Message.objects.filter(text='gone soon').exists())
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_duplicate_emails_are_rejected(self):
        self.client.logout()
        first = self.client.post('/signup/', {
            'username': 'dana',
            'email': 'Shared@Example.COM',
            'password1': 'AnotherPass123!',
            'password2': 'AnotherPass123!',
        })
        self.assertEqual(first.status_code, 302)
        self.client.logout()
        second = self.client.post('/signup/', {
            'username': 'erin',
            'email': 'shared@example.com',
            'password1': 'AnotherPass123!',
            'password2': 'AnotherPass123!',
        })
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.context['form'].errors)

        self.client.force_login(self.bob)
        taken = self.client.post('/profile/', {'bio': '', 'email': 'shared@example.com'})
        self.assertEqual(taken.status_code, 200)
        self.assertTrue(taken.context['form'].errors)

    def test_directory_search_is_server_side_across_pages(self):
        self.create_user('needleuser', bio='quiet bio')
        self.create_user('otherperson', bio='has a needle in bio')
        for i in range(30):
            self.create_user(f'filler{i:02d}')

        response = self.client.get('/users/?q=needle')
        usernames = [user.username for user in response.context['user_list']]
        self.assertIn('needleuser', usernames)
        self.assertIn('otherperson', usernames)
        self.assertNotIn('filler00', usernames)
        self.assertContains(response, 'name="q"')

        empty = self.client.get('/users/?q=zzznomatch')
        self.assertContains(empty, 'No matching people')

    def test_banned_and_blocked_replies_and_follows_are_hidden(self):
        post = Message.objects.create(author=self.bob, text='visible thread')
        Reply.objects.create(message=post, author=self.carol, text='carol reply visible')
        banned_author = self.create_user('bannedreplier')
        Reply.objects.create(message=post, author=banned_author, text='banned author reply')
        banned_author.banned = True
        banned_author.save(update_fields=['banned'])

        banned_follower = self.create_user('bannedfan')
        banned_follower.banned = True
        banned_follower.save(update_fields=['banned'])
        banned_follower.following.add(self.alice)
        self.carol.following.add(self.alice)
        banned_follower.following.add(self.bob)
        self.carol.following.add(self.bob)

        directory = self.client.get('/users/?q=bob')
        bob_row = [user for user in directory.context['user_list'] if user.pk == self.bob.pk][0]
        self.assertEqual(bob_row.follower_count, 1)

        page = self.client.get(f'/messages/{post.pk}/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'carol reply visible')
        self.assertNotContains(page, 'banned author reply')

        Block.objects.create(blocker=self.alice, blocked=self.carol)
        blocked_page = self.client.get(f'/messages/{post.pk}/')
        self.assertNotContains(blocked_page, 'carol reply visible')

        profile = self.client.get(f'/users/{self.alice.username}/')
        follower_names = [user.username for user in profile.context['followers']]
        self.assertNotIn('bannedfan', follower_names)
        self.assertNotIn('carol', follower_names)

    def test_reply_hashtags_appear_on_hashtag_pages(self):
        post = Message.objects.create(author=self.bob, text='plain post no tag')
        self.client.post(f'/messages/{post.pk}/reply/', {'text': 'love #onlyreplytag', 'next': '/'})
        page = self.client.get('/hashtags/onlyreplytag/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'plain post no tag')
        self.assertContains(page, 'love <a href="/hashtags/onlyreplytag/" class="hashtag">#onlyreplytag</a>')

    def test_like_counts_exclude_banned_and_blocked_users(self):
        post = Message.objects.create(author=self.bob, text='like visibility')
        banned_liker = self.create_user('bannedliker')
        post.liked_by.add(banned_liker, self.carol)
        banned_liker.banned = True
        banned_liker.save(update_fields=['banned'])

        page = self.client.get(f'/messages/{post.pk}/')
        self.assertEqual(page.context['msg'].likes_count, 1)
        likes = self.client.get(reverse('message_likes', kwargs={'pk': post.pk}))
        self.assertEqual([user.username for user in likes.context['likers']], ['carol'])

        Block.objects.create(blocker=self.alice, blocked=self.carol)
        blocked_page = self.client.get(f'/messages/{post.pk}/')
        self.assertEqual(blocked_page.context['msg'].likes_count, 0)

    def test_invalid_profile_form_exposes_aria_describedby(self):
        response = self.client.post('/profile/', {'bio': 'ass', 'email': 'alice@example.com'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'aria-describedby="id_bio-errors"')
        self.assertContains(response, 'id="id_bio-errors"')
