from django.conf import settings
from django.test import Client, override_settings
from django.urls import reverse

from blog.helpers import extract_mention_usernames, format_post_text, safe_back_url, visible_messages_for
from blog.models import Block, Message, MessageImage, PrivateMessage, PrivateMessageImage, Reply, ReplyImage
from blog.templatetags.blog_extras import post_text as template_post_text

from .base import BaseTestCase


class SecurityAndPrivacyTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')

    def test_login_required_on_all_post_pages_and_public_auth_pages(self):
        post = Message.objects.create(author=self.alice, text='members only')
        protected_urls = [
            '/',
            f'/users/{self.alice.username}/',
            '/hashtags/python/',
            f'/messages/{post.pk}/',
            '/favorites/',
            '/users/',
            '/profile/',
            '/inbox/',
            '/password/change/',
            '/notifications/',
            '/profile/delete/',
        ]
        for url in protected_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/login/'))
                self.assertIn('next=', response['Location'])

        for url in ['/about/', '/login/', '/signup/', '/password-reset/', '/password-reset/done/']:
            with self.subTest(public_url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_hidden_from_enforced_on_every_read_and_write_path(self):
        post = Message.objects.create(author=self.alice, text='HiddenFromCarol #secret')
        post.hidden_from.set([self.bob])
        from blog.helpers import sync_message_tags_and_mentions
        sync_message_tags_and_mentions(post)
        tag_url = reverse('view_hashtag', kwargs={'tag': 'secret'})

        self.client.force_login(self.bob)
        for url in ['/', f'/users/{self.alice.username}/', tag_url, '/favorites/']:
            response = self.client.get(url)
            self.assertNotContains(response, 'HiddenFromCarol', msg_prefix=url)
        self.assertEqual(self.client.get(f'/messages/{post.pk}/').status_code, 404)

        for action in ['like_message', 'favorite_message', 'unfavorite_message', 'reply']:
            url = reverse(action, kwargs={'pk': post.pk})
            data = {'text': 'sneaky reply', 'next': '/'}
            response = self.client.post(url, data)
            self.assertEqual(response.status_code, 404, action)
        self.assertEqual(self.client.get(reverse('edit_message', kwargs={'pk': post.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse('edit_message', kwargs={'pk': post.pk}), {'text': 'nope'}).status_code, 404)
        self.assertEqual(self.client.post(reverse('delete_message', kwargs={'pk': post.pk}), {'next': '/'}).status_code, 404)
        self.assertEqual(self.client.post(reverse('unpin_message', kwargs={'pk': post.pk}), {'next': '/'}).status_code, 404)
        self.assertFalse(Reply.objects.filter(message=post).exists())
        self.assertEqual(post.liked_by.count(), 0)

        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(f'/messages/{post.pk}/').status_code, 200)

        self.client.force_login(self.bob)
        visible_pk = Message.objects.create(author=self.bob, text='my own post').pk
        self.client.post(reverse('favorite_message', kwargs={'pk': visible_pk}), {'next': '/'})
        Message.objects.get(pk=visible_pk).hidden_from.set([self.bob])
        response = self.client.get('/favorites/')
        self.assertEqual(response.context['page_obj'].paginator.count, 0)

    def test_login_does_not_reveal_ban_status_before_password_check(self):
        self.create_user('banneduser', banned=True)
        response_wrong_pw = self.client.post('/login/', {'username': 'banneduser', 'password': 'wrong-password-xyz'})
        self.assertEqual(response_wrong_pw.status_code, 200)
        self.assertNotContains(response_wrong_pw, 'Your account has been banned')

        response_unknown = self.client.post('/login/', {'username': 'no-such-user', 'password': 'wrong-password-xyz'})
        self.assertNotContains(response_unknown, 'Your account has been banned')

        response_right_pw = self.client.post('/login/', {'username': 'banneduser', 'password': self.PASSWORD})
        self.assertContains(response_right_pw, 'Your account has been banned')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_banned_user_middleware_logs_out_and_hides_content(self):
        post = Message.objects.create(author=self.alice, text='alice post visible until ban')
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get('/').status_code, 200)
        self.create_user('other')
        self.client.force_login(self.alice)
        type(self.alice).objects.filter(pk=self.alice.pk).update(banned=True)
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/login/')
        self.assertNotIn('_auth_user_id', self.client.session)

        self.bob.following.add(self.alice)
        self.client.force_login(self.bob)
        self.assertNotContains(self.client.get('/'), 'alice post visible until ban')
        directory = self.client.get('/users/')
        self.assertNotContains(directory, 'value="alice"')
        self.assertNotContains(directory, 'href="/users/alice/"')

    def test_login_next_redirect_is_safe_and_used(self):
        response = self.client.post('/login/', {'username': 'alice', 'password': self.PASSWORD, 'next': '/favorites/'})
        self.assertRedirects(response, '/favorites/', fetch_redirect_response=False)

        self.client.post('/logout/')
        for bad in ['https://evil.example/phish', '//evil.example/phish']:
            response = self.client.post('/login/', {'username': 'alice', 'password': self.PASSWORD, 'next': bad})
            self.assertRedirects(response, '/', fetch_redirect_response=False)
            self.client.post('/logout/')

    def test_login_form_preserves_next_in_html(self):
        response = self.client.get('/login/?next=/favorites/')
        self.assertContains(response, 'name="next" value="/favorites/"')

    def test_rate_limits_apply_to_post_not_get_and_return_429(self):
        limits = dict(settings.RATE_LIMITS)
        limits['login'] = (2, 300)
        with override_settings(RATE_LIMITS=limits):
            for _ in range(5):
                self.assertEqual(self.client.get('/login/').status_code, 200)
            for _ in range(2):
                r = self.client.post('/login/', {'username': 'nobody', 'password': 'bad'})
                self.assertEqual(r.status_code, 200)
            r3 = self.client.post('/login/', {'username': 'nobody', 'password': 'bad'})
            self.assertEqual(r3.status_code, 429)
            self.assertIn('Retry-After', r3)
            other_username = self.client.post('/login/', {'username': 'differentname', 'password': 'bad'})
            self.assertEqual(other_username.status_code, 200)

        limits['post'] = (2, 300)
        self.client.force_login(self.alice)
        with override_settings(RATE_LIMITS=limits):
            for i in range(2):
                self.client.post('/messages/new/', {'text': f'post {i}', 'next': '/'})
            r3 = self.client.post('/messages/new/', {'text': 'post 3', 'next': '/'})
            self.assertEqual(r3.status_code, 429)
        self.assertEqual(Message.objects.filter(author=self.alice).count(), 2)

    def test_csrf_enforced_on_post_endpoints(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.alice)
        post = Message.objects.create(author=self.alice, text='csrf target')
        self.assertEqual(csrf_client.post(f'/messages/{post.pk}/like/').status_code, 403)
        self.assertEqual(csrf_client.post('/messages/new/', {'text': 'no csrf'}).status_code, 403)
        self.assertEqual(csrf_client.get(f'/messages/{post.pk}/like/').status_code, 405)

    def test_xss_payloads_escaped_and_post_text_filter_safe_standalone(self):
        payload = '<script>alert(1)</script> #Tag <img src=x onerror=alert(1)>'
        post = Message.objects.create(author=self.bob, text=payload)
        self.alice.bio = '<script>alert("bio")</script>'
        self.alice.save(update_fields=['bio'])
        Reply.objects.create(message=post, author=self.bob, text='<b onclick=x>hi</b>')

        self.client.force_login(self.alice)
        for url in ['/', f'/messages/{post.pk}/', f'/users/{self.bob.username}/', '/hashtags/tag/']:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertNotIn('<script>alert(1)</script>', response.content.decode())
            self.assertNotIn('<img src=x onerror=', response.content.decode())
            self.assertNotIn('<b onclick=x>', response.content.decode())

        rendered = template_post_text('<script>alert(1)</script> #Tag')
        self.assertIn('&lt;script&gt;', str(rendered))
        self.assertNotIn('<script>', str(rendered))
        self.assertIn('<a href="/hashtags/tag/" class="hashtag">#Tag</a>', str(rendered))
        self.assertEqual(format_post_text(None), '')

    def test_profanity_uses_whole_words_case_insensitive(self):
        from blog.forms import EditMessageForm, MessageForm, ReplyForm

        ok = MessageForm(data={'text': 'I love my class and assignment about glass.'}, user=self.alice)
        self.assertTrue(ok.is_valid(), ok.errors)
        bad = MessageForm(data={'text': 'This is FUCKING unacceptable'}, user=self.alice)
        self.assertFalse(bad.is_valid())
        self.assertFalse(EditMessageForm(data={'text': 'shit'}, user=self.alice).is_valid())
        self.assertFalse(ReplyForm(data={'text': 'ASS'}).is_valid())
        ok_tags = MessageForm(data={'text': 'Use <p> and <a> in markdown discussion'}, user=self.alice)
        self.assertTrue(ok_tags.is_valid(), ok_tags.errors)

    def test_csp_and_security_headers_set_outside_admin(self):
        response = self.client.get('/login/')
        csp = response['Content-Security-Policy']
        self.assertIn("script-src 'self'", csp)
        self.assertIn("style-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn('unsafe-inline', csp)
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        admin_response = self.client.get('/admin/login/')
        self.assertNotIn('Content-Security-Policy', admin_response)

    def test_safe_back_url_rejects_external_and_self_loop(self):
        from django.test import RequestFactory

        factory = RequestFactory()
        req = factory.post('/messages/1/like/', data={'next': '/messages/1/like/'})
        self.assertEqual(safe_back_url(req, fallback='/favorites/'), '/favorites/')
        req2 = factory.post('/messages/1/like/', data={'next': 'https://evil.test/'})
        self.assertEqual(safe_back_url(req2), reverse('home'))
        req3 = factory.post('/messages/1/like/', HTTP_REFERER='https://evil.test/page')
        self.assertEqual(safe_back_url(req3), reverse('home'))

    def test_mention_and_hashtag_extractors_exact_tokens(self):
        self.assertEqual(
            extract_mention_usernames('hi @ann. cc @john.doe foo@ann.com @@bob @bob-test @a+b'),
            ['ann', 'john.doe', 'bob-test', 'a+b'],
        )
        from blog.helpers import extract_hashtags
        self.assertEqual(
            extract_hashtags('#Art #artist foo#bar #ART #under_score'),
            ['art', 'artist', 'under_score'],
        )

    def test_rate_limit_cache_isolated_by_scope(self):
        from blog.ratelimit import is_rate_limited

        limits = dict(settings.RATE_LIMITS)
        limits['post'] = (1, 300)
        with override_settings(RATE_LIMITS=limits):
            from django.test import RequestFactory
            req = RequestFactory().post('/x/')
            self.assertFalse(is_rate_limited(req, 'post'))
            self.assertTrue(is_rate_limited(req, 'post'))
            self.assertFalse(is_rate_limited(req, 'login'))

    def test_hidden_reply_edit_and_delete_return_404(self):
        post = Message.objects.create(author=self.alice, text='reply host')
        reply = Reply.objects.create(message=post, author=self.alice, text='secret reply')
        post.hidden_from.set([self.bob])
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(reverse('edit_reply', kwargs={'pk': reply.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse('delete_reply', kwargs={'pk': reply.pk}), {'next': '/'}).status_code, 404)
        self.assertTrue(Reply.objects.filter(pk=reply.pk).exists())

    def test_banned_users_are_not_enumerable_on_social_or_inbox_endpoints(self):
        self.bob.banned = True
        self.bob.save(update_fields=['banned'])
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get('/inbox/bob/').status_code, 404)
        self.assertEqual(self.client.get('/users/bob/').status_code, 404)
        for url in [
            '/users/bob/follow/',
            '/users/bob/unfollow/',
            '/users/bob/block/',
            '/users/bob/unblock/',
            '/users/bob/mute/',
            '/users/bob/unmute/',
            '/inbox/bob/pin/',
            '/inbox/bob/mute/',
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, {'next': '/'}).status_code, 404)

    def test_protected_media_requires_login_and_visibility(self):
        self.client.force_login(self.alice)
        self.client.post(
            '/messages/new/',
            {
                'text': 'hidden photo',
                'images': self.upload('secret.png', self.make_png_bytes()),
                'hidden_from': [self.bob.pk],
                'next': '/',
            },
        )
        post = Message.objects.get(author=self.alice, text='hidden photo')
        image_url = post.images.get().image.url

        self.client.logout()
        anon = self.client.get(image_url)
        self.assertIn(anon.status_code, (302, 404))
        if anon.status_code == 302:
            self.assertTrue(anon['Location'].startswith('/login/'))

        self.client.force_login(self.alice)
        owner = self.client.get(image_url)
        self.assertEqual(owner.status_code, 200)
        self.assertEqual(owner['Cache-Control'], 'private, max-age=3600')
        self.assertTrue(owner.getvalue())

        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(image_url).status_code, 404)

        self.client.force_login(self.alice)
        pm_response = self.client.post(
            '/api/private-messages/',
            {'receiver': 'bob', 'message': '', 'images': self.upload('dm.png', self.make_png_bytes())},
        )
        self.assertEqual(pm_response.status_code, 201)
        pm_url = PrivateMessageImage.objects.get().image.url

        self.client.force_login(self.bob)
        participant = self.client.get(pm_url)
        self.assertEqual(participant.status_code, 200)
        self.assertEqual(participant['Cache-Control'], 'private, no-store')

        carol = self.create_user('carol')
        self.client.force_login(carol)
        self.assertEqual(self.client.get(pm_url).status_code, 404)

        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(pm_url).status_code, 404)

        traversal = self.client.get('/media/messages/../../config/settings.py')
        self.assertIn(traversal.status_code, (400, 404))
        self.assertNotIn(b'SECRET_KEY', traversal.content)
        self.assertFalse(MessageImage.objects.filter(image='../config/settings.py').exists())
        self.assertFalse(ReplyImage.objects.exists())
        self.assertTrue(PrivateMessage.objects.exists())

    def test_password_change_and_private_message_edit_are_rate_limited(self):
        limits = dict(settings.RATE_LIMITS)
        limits['login'] = (2, 300)
        limits['pm'] = (2, 300)
        self.client.force_login(self.alice)
        with override_settings(RATE_LIMITS=limits):
            for _ in range(2):
                response = self.client.post(
                    '/password/change/',
                    {
                        'old_password': 'wrong-password',
                        'new_password1': 'AnotherStrong123!',
                        'new_password2': 'AnotherStrong123!',
                    },
                )
                self.assertEqual(response.status_code, 200)
            limited = self.client.post(
                '/password/change/',
                {
                    'old_password': 'wrong-password',
                    'new_password1': 'AnotherStrong123!',
                    'new_password2': 'AnotherStrong123!',
                },
            )
            self.assertEqual(limited.status_code, 429)

        pm = PrivateMessage.objects.create(sender=self.alice, receiver=self.bob, text='editable')
        with override_settings(RATE_LIMITS=limits):
            for i in range(2):
                response = self.client.patch(
                    f'/api/private-messages/{pm.pk}/',
                    data=f'{{"message":"edit {i}"}}',
                    content_type='application/json',
                )
                self.assertEqual(response.status_code, 200)
            limited = self.client.patch(
                f'/api/private-messages/{pm.pk}/',
                data='{"message":"edit 3"}',
                content_type='application/json',
            )
            self.assertEqual(limited.status_code, 429)
            self.assertEqual(limited.json()['error'], 'Too many messages. Please try again later.')
