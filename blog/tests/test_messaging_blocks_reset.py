import json
import re
from pathlib import Path

from django.conf import settings
from django.core import mail
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from blog.helpers import conversations_for, unread_count_for
from blog.models import Block, Message, PrivateMessage, User

from .base import BaseTestCase


class MessagingBlocksAndResetTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def api_post_json(self, payload, **kwargs):
        return self.client.post(
            '/api/private-messages/',
            data=json.dumps(payload),
            content_type='application/json',
            **kwargs,
        )

    def test_pm_api_auth_validation_and_thread_isolation(self):
        anon = self.client.__class__()
        self.assertEqual(anon.get('/api/private-messages/?with=bob').status_code, 401)
        self.assertEqual(
            anon.post('/api/private-messages/', data=json.dumps({'receiver': 'bob', 'message': 'hi'}), content_type='application/json').status_code,
            401,
        )

        r = self.api_post_json({'receiver': 'bob', 'message': 'alice secret to bob'})
        self.assertEqual(r.status_code, 201)
        data = r.json()
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['message'], 'alice secret to bob')

        self.assertEqual(self.api_post_json({'receiver': 'alice', 'message': 'self'}).status_code, 400)
        self.assertEqual(self.api_post_json({'receiver': 'ghost', 'message': 'hi'}).status_code, 404)
        self.assertEqual(self.api_post_json({'receiver': 'bob', 'message': '  '}).status_code, 400)
        self.assertEqual(self.api_post_json({'message': 'no receiver'}).status_code, 400)
        self.assertEqual(self.client.post('/api/private-messages/', data='{bad', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.post('/api/private-messages/', data='[1,2]', content_type='application/json').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/').status_code, 400)

        bob_secret = PrivateMessage.objects.get().pk
        self.client.force_login(self.carol)
        self.assertEqual(self.api_post_json({'receiver': 'alice', 'message': 'carol to alice'}).status_code, 201)
        carol_thread = self.client.get('/api/private-messages/?with=alice').json()['results']
        texts = [m['message'] for m in carol_thread]
        self.assertIn('carol to alice', texts)
        self.assertNotIn('alice secret to bob', texts)

        self.client.force_login(self.bob)
        bob_thread = self.client.get('/api/private-messages/?with=alice').json()['results']
        self.assertEqual(len(bob_thread), 1)
        self.assertEqual(bob_thread[0]['id'], bob_secret)

    def test_pm_pagination_cursors_and_unread_read_and_no_per_poll_writes(self):
        pm_ids = []
        for i in range(1, 13):
            pm = PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text=f'm{i}')
            pm_ids.append(pm.id)

        with override_settings(PM_PAGE_SIZE=5):
            r1 = self.client.get('/api/private-messages/?with=bob')
            body1 = r1.json()
            self.assertEqual([x['message'] for x in body1['results']], [f'm{i}' for i in range(8, 13)])
            self.assertTrue(body1['has_more'])
            self.assertEqual(unread_count_for(self.alice), 0)
            for pm in PrivateMessage.objects.filter(id__in=pm_ids[:7]):
                self.assertTrue(PrivateMessage.objects.get(pk=pm.pk).read)

            before_id = body1['results'][0]['id']
            r2 = self.client.get(f'/api/private-messages/?with=bob&before_id={before_id}')
            body2 = r2.json()
            self.assertEqual([x['message'] for x in body2['results']], [f'm{i}' for i in range(3, 8)])
            self.assertTrue(body2['has_more'])

            r3 = self.client.get(f"/api/private-messages/?with=bob&before_id={body2['results'][0]['id']}")
            body3 = r3.json()
            self.assertEqual([x['message'] for x in body3['results']], ['m1', 'm2'])
            self.assertFalse(body3['has_more'])

        self.assertEqual(self.client.get('/api/private-messages/?with=bob&since_id=abc').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&before_id=0').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&since_id=1&before_id=5').status_code, 400)

        last_id = PrivateMessage.objects.order_by('-id').first().id
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='new one')
        inc = self.client.get(f'/api/private-messages/?with=bob&since_id={last_id}').json()
        self.assertEqual([x['message'] for x in inc['results']], ['new one'])
        self.assertFalse(inc['has_more'])

        latest_id = PrivateMessage.objects.order_by('-id').first().id
        with CaptureQueriesContext(connection) as ctx:
            for _ in range(4):
                resp = self.client.get(f'/api/private-messages/?with=bob&since_id={latest_id}')
                self.assertEqual(resp.status_code, 200)
        writes = [
            q['sql'] for q in ctx.captured_queries
            if q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))
        ]
        self.assertEqual(writes, [])
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST is False)

    def test_conversations_summary_sql_counts_and_ordering(self):
        for i in range(30):
            PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text=f'b{i}')
        for i in range(10):
            PrivateMessage.objects.create(sender=self.carol, receiver=self.alice, text=f'c{i}')
        last = PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='bob latest')

        fresh_alice = User.objects.get(pk=self.alice.pk)
        with CaptureQueriesContext(connection) as ctx:
            convs = conversations_for(fresh_alice)
        self.assertEqual(len(convs), 2)
        self.assertEqual(convs[0]['user'].username, 'bob')
        self.assertEqual(convs[0]['last_message'].pk, last.pk)
        self.assertEqual(convs[0]['unread_count'], 31)
        self.assertEqual(convs[1]['user'].username, 'carol')
        self.assertEqual(convs[1]['unread_count'], 10)
        self.assertLessEqual(len(ctx.captured_queries), 7)
        self.assertTrue(any('MAX(' in q['sql'].upper() for q in ctx.captured_queries))

    def test_pm_images_validation_atomicity_and_image_only_message(self):
        resp = self.client.post(
            '/api/private-messages/',
            {'receiver': 'bob', 'message': '', 'images': self.upload('bad.png', b'not really an image')},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(PrivateMessage.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

        with override_settings(MAX_IMAGES_PER_PM=1):
            resp = self.client.post(
                '/api/private-messages/',
                {
                    'receiver': 'bob',
                    'message': '',
                    'images': [
                        self.upload('1.png', self.make_png_bytes()),
                        self.upload('2.png', self.make_png_bytes()),
                    ],
                },
            )
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(PrivateMessage.objects.count(), 0)
            self.assertEqual(self.media_files(), [])

        resp = self.client.post(
            '/api/private-messages/',
            {'receiver': 'bob', 'message': '', 'images': self.upload('ok.png', self.make_png_bytes())},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()['message'], '')
        self.assertEqual(len(resp.json()['images']), 1)
        self.assertEqual(PrivateMessage.objects.count(), 1)


    def test_pm_api_csrf_header_flow_with_enforced_csrf_client(self):
        from django.test import Client
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.alice)
        page = csrf_client.get(f'/inbox/{self.bob.username}/')
        self.assertEqual(page.status_code, 200)
        self.assertIn('csrftoken', csrf_client.cookies)
        token = csrf_client.cookies['csrftoken'].value
        resp = csrf_client.post(
            '/api/private-messages/',
            data=json.dumps({'receiver': self.bob.username, 'message': 'csrf verified message'}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(PrivateMessage.objects.get().text, 'csrf verified message')

    def test_html_conversation_post_ignores_tampered_receiver_field(self):
        self.client.post(
            f'/inbox/{self.bob.username}/',
            {'receiver': self.carol.username, 'text': 'meant for bob'},
        )
        pm = PrivateMessage.objects.get()
        self.assertEqual(pm.receiver_id, self.bob.pk)
        self.assertEqual(pm.sender_id, self.alice.pk)

    def test_pm_hide_from_parameter_cannot_hide_message_from_recipient(self):
        self.assertNotIn('hidden_from', [f.name for f in PrivateMessage._meta.get_fields()])
        resp = self.api_post_json({
            'receiver': 'bob',
            'message': 'you must see this',
            'hide_from': ['bob', 'alice'],
        })
        self.assertEqual(resp.status_code, 201)

        self.client.force_login(self.bob)
        thread = self.client.get('/api/private-messages/?with=alice').json()['results']
        self.assertEqual([m['message'] for m in thread], ['you must see this'])

    def test_unavailable_pm_targets_rejected(self):
        self.create_user('bannedbob', banned=True)
        self.assertEqual(self.api_post_json({'receiver': 'bannedbob', 'message': 'hi'}).status_code, 404)
        self.assertEqual(self.client.get(f'/inbox/{self.bob.username}/').status_code, 200)

    def test_banned_peers_are_hidden_from_inbox_unread_and_search(self):
        PrivateMessage.objects.create(
            sender=self.bob,
            receiver=self.alice,
            text='hidden after ban needleban',
        )
        own = PrivateMessage.objects.create(
            sender=self.alice,
            receiver=self.bob,
            text='alice reply before ban',
        )
        self.assertEqual(unread_count_for(self.alice), 1)
        self.assertContains(self.client.get('/inbox/'), 'data-username="bob"')

        self.bob.banned = True
        self.bob.save(update_fields=['banned'])
        fresh_alice = User.objects.get(pk=self.alice.pk)
        self.assertEqual(unread_count_for(fresh_alice), 0)
        self.assertEqual(conversations_for(fresh_alice), [])

        inbox = self.client.get('/inbox/')
        self.assertNotContains(inbox, 'data-username="bob"')
        self.assertNotContains(inbox, 'hidden after ban needleban')
        self.assertEqual(inbox.context['unread_count'], 0)

        search = self.client.get('/inbox/?q=needleban')
        self.assertNotContains(search, 'hidden after ban needleban')
        self.assertEqual(self.client.get('/inbox/bob/').status_code, 404)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob').status_code, 404)
        self.assertEqual(
            self.client.patch(
                f'/api/private-messages/{own.pk}/',
                data='{"message":"nope"}',
                content_type='application/json',
            ).status_code,
            403,
        )

    def test_html_private_message_posts_are_rate_limited(self):
        limits = dict(settings.RATE_LIMITS)
        limits['pm'] = (2, 300)
        with override_settings(RATE_LIMITS=limits):
            for i in range(2):
                response = self.client.post(
                    f'/inbox/{self.bob.username}/',
                    {'text': f'html pm {i}', 'receiver': self.bob.username},
                )
                self.assertEqual(response.status_code, 302)
            limited = self.client.post(
                f'/inbox/{self.bob.username}/',
                {'text': 'html pm 3', 'receiver': self.bob.username},
            )
            self.assertEqual(limited.status_code, 429)
        self.assertEqual(PrivateMessage.objects.filter(sender=self.alice, receiver=self.bob).count(), 2)

    def test_block_enforced_across_posts_follows_directory_and_private_messages(self):
        alice_post = Message.objects.create(author=self.alice, text='alice public update')
        bob_post = Message.objects.create(author=self.bob, text='bob public update')
        self.bob.following.add(self.alice)
        self.alice.following.add(self.bob)
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='pre-block unread')

        self.assertEqual(unread_count_for(self.alice), 1)
        response = self.client.post('/users/bob/block/', {'next': f'/users/{self.bob.username}/'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Block.objects.filter(blocker=self.alice, blocked=self.bob).exists())
        self.assertFalse(self.alice.following.filter(pk=self.bob.pk).exists())
        self.assertFalse(self.bob.following.filter(pk=self.alice.pk).exists())
        self.assertEqual(unread_count_for(self.alice), 0)

        for url in ['/users/bob/', '/']:
            page = self.client.get(url)
            self.assertNotContains(page, 'bob public update')
        self.assertEqual(self.client.get(f'/messages/{bob_post.pk}/').status_code, 404)
        for action in ['like_message', 'favorite_message', 'reply']:
            kwargs = {'pk': bob_post.pk}
            self.assertEqual(self.client.post(reverse(action, kwargs=kwargs), {'text': 'x'}).status_code, 404)

        self.assertEqual(self.client.post('/users/bob/follow/', {'next': '/'}).status_code, 302)
        self.assertFalse(self.alice.following.filter(pk=self.bob.pk).exists())
        self.assertEqual(self.api_post_json({'receiver': 'bob', 'message': 'after block'}).status_code, 403)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob').status_code, 403)
        self.assertEqual(self.client.get(f'/inbox/{self.bob.username}/').status_code, 302)
        self.assertNotContains(self.client.get('/inbox/'), 'data-username="bob"')
        self.assertNotContains(self.client.get('/users/'), 'href="/users/bob/"')

        self.client.force_login(self.bob)
        self.assertNotContains(self.client.get('/'), 'alice public update')
        self.assertEqual(self.client.get(f'/messages/{alice_post.pk}/').status_code, 404)
        self.assertEqual(self.api_post_json({'receiver': 'alice', 'message': 'bob after block'}).status_code, 403)
        self.assertEqual(self.client.post('/users/alice/follow/', {'next': '/'}).status_code, 302)
        self.assertFalse(self.bob.following.filter(pk=self.alice.pk).exists())
        bob_view_of_alice = self.client.get('/users/alice/')
        self.assertNotContains(bob_view_of_alice, 'alice public update')
        self.assertNotContains(bob_view_of_alice, '>Unblock<')

        self.client.force_login(self.alice)
        my_profile_page = self.client.get('/profile/')
        self.assertContains(my_profile_page, 'Blocked users')
        self.client.post('/users/bob/unblock/', {'next': '/profile/'})
        self.assertFalse(Block.objects.filter(blocker=self.alice, blocked=self.bob).exists())
        self.assertEqual(self.api_post_json({'receiver': 'bob', 'message': 'after unblock'}).status_code, 201)
        self.assertEqual(self.client.post('/users/alice/block/').status_code, 302)
        self.assertFalse(Block.objects.filter(blocker=self.alice, blocked=self.alice).exists())

    def test_password_reset_flow_non_enumerating_and_single_use(self):
        self.client.logout()
        r1 = self.client.post('/password-reset/', {'email': 'ALICE@example.com'})
        self.assertEqual(r1.status_code, 302)
        self.assertRedirects(r1, '/password-reset/done/', fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('alice@example.com', mail.outbox[0].to)
        self.assertEqual(mail.outbox[0].subject, 'Password reset for your Message Board account')

        r2 = self.client.post('/password-reset/', {'email': 'nobody@example.com'})
        self.assertEqual(r2.status_code, 302)
        self.assertRedirects(r2, '/password-reset/done/', fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)

        done_page = self.client.get('/password-reset/done/')
        self.assertContains(done_page, 'Check your inbox')

        body = mail.outbox[0].body
        match = re.search(r'https?://[^\s]+(/password-reset/[^\s]+)', body)
        self.assertIsNotNone(match, body)
        reset_path = match.group(1)
        self.assertTrue(reset_path.startswith('/password-reset/'))

        confirm_page = self.client.get(reset_path, follow=True)
        self.assertEqual(confirm_page.status_code, 200)
        self.assertTrue(confirm_page.context['validlink'])
        form_url = confirm_page.request['PATH_INFO']

        bad_post = self.client.post(form_url, {'new_password1': 'short', 'new_password2': 'different'})
        self.assertEqual(bad_post.status_code, 200)
        self.assertTrue(bad_post.context['form'].errors)

        new_password = 'BrandNewPass987!'
        ok_post = self.client.post(form_url, {'new_password1': new_password, 'new_password2': new_password})
        self.assertRedirects(ok_post, '/password-reset/complete/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/password-reset/complete/').status_code, 200)

        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password(new_password))
        self.assertFalse(self.alice.check_password(self.PASSWORD))

        reused = self.client.get(reset_path, follow=True)
        self.assertFalse(reused.context['validlink'])

        self.client.post('/logout/')
        self.assertEqual(self.client.post('/login/', {'username': 'alice', 'password': new_password}).status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)

    def test_password_reset_invalid_link_and_rate_limit(self):
        self.client.logout()
        bad = self.client.get('/password-reset/not-a-uid/bad-token/', follow=True)
        self.assertEqual(bad.status_code, 200)
        self.assertFalse(bad.context['validlink'])
        self.assertContains(bad, 'invalid')

        limits = dict(settings.RATE_LIMITS)
        limits['password_reset'] = (2, 3600)
        with override_settings(RATE_LIMITS=limits):
            for _ in range(2):
                self.assertEqual(self.client.post('/password-reset/', {'email': 'a@b.com'}).status_code, 302)
            self.assertEqual(self.client.post('/password-reset/', {'email': 'a@b.com'}).status_code, 429)

    def test_password_reset_email_template_is_plain_text(self):
        self.client.logout()
        self.client.post('/password-reset/', {'email': self.alice.email})
        msg = mail.outbox[-1]
        self.assertEqual(msg.content_subtype, 'plain')
        self.assertFalse(msg.alternatives)
        self.assertNotIn('<html', msg.body.lower())

    def test_signup_optional_email_and_login_rejected_when_duplicate_username(self):
        self.client.logout()
        r = self.client.post('/signup/', {
            'username': 'newbie',
            'email': 'NewBie@Example.COM',
            'password1': 'AnotherPass123!',
            'password2': 'AnotherPass123!',
        })
        self.assertEqual(r.status_code, 302)
        newbie = User.objects.get(username='newbie')
        self.assertEqual(newbie.email, 'newbie@example.com')
        self.assertIn('_auth_user_id', self.client.session)

        self.client.logout()
        self.assertEqual(self.client.get('/signup/').status_code, 200)
        dup = self.client.post('/signup/', {
            'username': 'newbie',
            'email': 'other@example.com',
            'password1': 'AnotherPass123!',
            'password2': 'AnotherPass123!',
        })
        self.assertEqual(dup.status_code, 200)
        self.assertTrue(dup.context['form'].errors)

    def test_profile_update_keeps_invalid_input_and_manages_avatar_files(self):
        old_bytes = self.make_png_bytes(size=(80, 80), color=(10, 10, 10, 255))
        self.client.post('/profile/', {'bio': 'old bio', 'email': 'old@example.com', 'profile_picture': self.upload('old.png', old_bytes)}, )
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.profile_picture.name)
        old_path = Path(self.alice.profile_picture.path)
        self.assertTrue(old_path.exists())

        bad = self.client.post('/profile/', {'bio': 'ass', 'email': 'new@example.com'})
        self.assertEqual(bad.status_code, 200)
        self.assertTrue(bad.context['form'].errors)
        self.assertContains(bad, 'ass')
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.bio, 'old bio')
        self.assertEqual(self.alice.email, 'old@example.com')
        self.assertTrue(old_path.exists())

        with self.captureOnCommitCallbacks(execute=True):
            ok = self.client.post(
                '/profile/',
                {
                    'bio': 'fresh bio',
                    'email': 'fresh@example.com',
                    'profile_picture': self.upload('new_avatar.png', self.make_png_bytes(size=(900, 900))),
                },
            )
        self.assertEqual(ok.status_code, 302)
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.bio, 'fresh bio')
        self.assertEqual(self.alice.email, 'fresh@example.com')
        new_path = Path(self.alice.profile_picture.path)
        self.assertNotEqual(new_path, old_path)
        self.assertFalse(old_path.exists())
        self.assertTrue(new_path.exists())
        with self.alice.profile_picture.open('rb') as f:
            self.assertLessEqual(max(Image.open(f).size), 512)

        with self.captureOnCommitCallbacks(execute=True):
            self.client.post('/profile/', {'bio': 'no pic', 'email': '', 'profile_picture-clear': 'on'})
        self.alice.refresh_from_db()
        self.assertFalse(self.alice.profile_picture.name)
        self.assertFalse(new_path.exists())


    def test_profile_save_db_failure_cleans_new_avatar_and_keeps_old(self):
        self.client.post('/profile/', {
            'bio': 'before',
            'email': 'before@example.com',
            'profile_picture': self.upload('orig.png', self.make_png_bytes(size=(60, 60))),
        })
        self.alice.refresh_from_db()
        old_name = self.alice.profile_picture.name
        old_path = Path(self.alice.profile_picture.path)
        self.assertTrue(old_path.exists())

        from unittest import mock
        with mock.patch.object(User, 'save', side_effect=RuntimeError('db down')), self.assertLogs('blog.views', level='ERROR'):
            response = self.client.post('/profile/', {
                'bio': 'after',
                'email': 'after@example.com',
                'profile_picture': self.upload('replacement.png', self.make_png_bytes(size=(90, 90), color=(9, 9, 200, 255))),
            })
        self.assertEqual(response.status_code, 200)
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.bio, 'before')
        self.assertEqual(self.alice.profile_picture.name, old_name)
        self.assertTrue(old_path.exists())
        self.assertEqual(self.media_files(), [str(Path('profiles') / Path(old_name).name)])

    def test_change_password_keeps_session_logged_in(self):
        self.client.force_login(self.alice)
        r = self.client.post('/password/change/', {
            'old_password': self.PASSWORD,
            'new_password1': 'ChangedPass456!',
            'new_password2': 'ChangedPass456!',
        })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password('ChangedPass456!'))

    def test_user_deletion_removes_profile_picture_file_on_commit(self):
        self.client.post('/profile/', {'bio': '', 'email': '', 'profile_picture': self.upload('u.png', self.make_png_bytes())})
        self.alice.refresh_from_db()
        pic_path = Path(self.alice.profile_picture.path)
        self.assertTrue(pic_path.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.alice.delete()
        self.assertFalse(pic_path.exists())


    def test_model_database_constraints_enforced(self):
        from django.db import IntegrityError, transaction
        with self.assertRaises(IntegrityError), transaction.atomic():
            Message.objects.create(author=self.alice, text='')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Block.objects.create(blocker=self.alice, blocked=self.alice)
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Block.objects.create(blocker=self.alice, blocked=self.bob)

    def test_custom_404_and_static_storage_urls(self):
        from django.test import override_settings

        from blog.storages import AppStaticFilesStorage

        response = self.client.get('/this-page-does-not-exist-xyz/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page not found', status_code=404)

        storage = AppStaticFilesStorage()
        with override_settings(DEBUG=True):
            self.assertEqual(storage.url('css/styles.css'), '/static/css/styles.css')
        with override_settings(DEBUG=False):
            self.assertTrue(storage.url('css/styles.css').startswith('/static/css/styles'))

    def test_exact_mention_links_rendered_on_post_page(self):
        from blog.helpers import sync_message_tags_and_mentions
        m = Message.objects.create(author=self.alice, text='ping @bob and #TestTag')
        sync_message_tags_and_mentions(m)
        page = self.client.get(f'/messages/{m.pk}/')
        self.assertContains(page, '<a href="/users/bob/" class="mention">@bob</a>')
        self.assertContains(page, '<a href="/hashtags/testtag/" class="hashtag">#TestTag</a>')

    def test_admin_pages_autocomplete_ban_actions_and_icons(self):
        staff = self.create_user('adminuser', is_staff=True, is_superuser=True)
        msg = Message.objects.create(author=self.alice, text='admin target message')
        self.client.force_login(staff)
        for url in [
            '/admin/',
            '/admin/blog/user/',
            f'/admin/blog/user/{self.alice.pk}/change/',
            '/admin/blog/message/',
            f'/admin/blog/message/{msg.pk}/change/',
            '/admin/blog/hashtag/',
            '/admin/blog/block/',
            '/admin/blog/privatemessage/',
            '/admin/blog/notification/',
            '/admin/blog/report/',
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

        autocomplete = self.client.get(
            '/admin/autocomplete/',
            {'term': 'ali', 'field_name': 'hidden_from', 'app_label': 'blog', 'model_name': 'message'},
        )
        self.assertEqual(autocomplete.status_code, 200)
        self.assertIn('alice', autocomplete.json()['results'][0]['text'])

        r = self.client.post('/admin/blog/user/', {
            'action': 'ban_users',
            '_selected_action': [str(self.alice.pk)],
            'index': '0',
        })
        self.assertEqual(r.status_code, 302)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.banned)
        r2 = self.client.post('/admin/blog/user/', {
            'action': 'unban_users',
            '_selected_action': [str(self.alice.pk)],
            'index': '0',
        })
        self.assertEqual(r2.status_code, 302)
        self.alice.refresh_from_db()
        self.assertFalse(self.alice.banned)
