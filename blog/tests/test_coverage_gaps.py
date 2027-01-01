import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from blog.models import (
    ConversationMute,
    ConversationPin,
    Message,
    Mute,
    PrivateMessage,
    PrivateMessageImage,
    Reply,
    ReplyImage,
)

from .base import BaseTestCase


class CoverageGapTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def _save_image(self, field, name):
        field.save(name, SimpleUploadedFile(name, self.make_png_bytes(), content_type='image/png'), save=True)

    def test_logout_get_is_method_not_allowed(self):
        response = self.client.get('/logout/')
        self.assertEqual(response.status_code, 405)

    def test_unused_community_user_pages_still_render(self):
        post = Message.objects.create(author=self.bob, text='visible post #gap')
        from blog.helpers import sync_message_tags_and_mentions
        sync_message_tags_and_mentions(post)
        for url in [
            f'/users/{self.bob.username}/',
            f'/messages/{post.pk}/',
            '/hashtags/gap/',
            '/favorites/',
            f'/messages/{post.pk}/quote/',
        ]:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_media_acl_covers_avatars_replies_staff_bans_and_deleted_pm_files(self):
        self.client.post(
            '/profile/',
            {'bio': '', 'email': 'alice@example.com', 'profile_picture': self.upload('alice.png', self.make_png_bytes())},
        )
        self.alice.refresh_from_db()
        avatar_url = self.alice.profile_picture.url

        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(avatar_url).status_code, 200)

        self.alice.banned = True
        self.alice.save(update_fields=['banned'])
        self.assertEqual(self.client.get(avatar_url).status_code, 404)

        staff = self.create_user('staffer', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(avatar_url).status_code, 200)

        self.alice.banned = False
        self.alice.save(update_fields=['banned'])

        post = Message.objects.create(author=self.bob, text='reply photo post')
        reply = Reply.objects.create(message=post, author=self.bob, text='with image')
        reply_image = ReplyImage(reply=reply)
        self._save_image(reply_image.image, 'reply.png')
        reply_url = reply_image.image.url

        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(reply_url).status_code, 200)

        post.hidden_from.set([self.alice])
        self.assertEqual(self.client.get(reply_url).status_code, 404)

        post.hidden_from.clear()
        self.bob.banned = True
        self.bob.save(update_fields=['banned'])
        self.assertEqual(self.client.get(reply_url).status_code, 404)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reply_url).status_code, 200)
        self.bob.banned = False
        self.bob.save(update_fields=['banned'])

        self.client.force_login(self.alice)
        pm_response = self.client.post(
            '/api/private-messages/',
            {'receiver': 'bob', 'message': '', 'images': self.upload('dm.png', self.make_png_bytes())},
        )
        self.assertEqual(pm_response.status_code, 201)
        pm = PrivateMessage.objects.get()
        pm_url = PrivateMessageImage.objects.get().image.url
        pm.deleted = True
        pm.text = ''
        pm.save(update_fields=['deleted', 'text'])
        PrivateMessageImage.objects.filter(private_message=pm).delete()
        self.assertEqual(self.client.get(pm_url).status_code, 404)

        inactive = self.create_user('gone', is_active=False)
        inactive_image_name = ''
        self.client.post(
            '/profile/',
            {'bio': '', 'email': 'alice@example.com', 'profile_picture': self.upload('alice2.png', self.make_png_bytes())},
        )
        self.alice.refresh_from_db()
        # Recreate an inactive owner avatar through the model so media ACL can see it.
        self._save_image(inactive.profile_picture, 'gone.png')
        inactive_image_name = inactive.profile_picture.url
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(inactive_image_name).status_code, 404)
        self.assertTrue(inactive_image_name)

    def test_mute_hides_posts_on_following_hashtag_search_and_favorites(self):
        self.alice.following.add(self.bob)
        post = Message.objects.create(author=self.bob, text='muted bob post #mutehide')
        from blog.helpers import sync_message_tags_and_mentions
        sync_message_tags_and_mentions(post)
        self.alice.favorite_messages.add(post)

        self.client.post(reverse('mute_user', kwargs={'username': 'bob'}), {'next': '/'})
        self.assertTrue(Mute.objects.filter(muter=self.alice, muted=self.bob).exists())

        self.assertNotContains(self.client.get('/?feed=following'), 'muted bob post')
        self.assertNotContains(self.client.get('/hashtags/mutehide/'), 'muted bob post')
        self.assertNotContains(self.client.get('/?q=muted'), 'muted bob post')
        self.assertNotContains(self.client.get('/favorites/'), 'muted bob post')

        profile = self.client.get(f'/users/{self.bob.username}/')
        self.assertContains(profile, 'muted bob post')
        self.client.post(f'/users/{self.bob.username}/follow/', {'next': '/'})
        self.assertTrue(self.alice.following.filter(pk=self.bob.pk).exists())
        pm = self.client.post(
            '/api/private-messages/',
            data=json.dumps({'receiver': 'bob', 'message': 'still allowed'}),
            content_type='application/json',
        )
        self.assertEqual(pm.status_code, 201)

        my_profile = self.client.get('/profile/')
        self.assertContains(my_profile, 'bob')
        self.assertContains(my_profile, 'Muted users')

    def test_conversation_unpin_and_unmute_restore_inbox_state(self):
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='pin me')
        PrivateMessage.objects.create(sender=self.carol, receiver=self.alice, text='other chat')

        self.client.post(reverse('pin_conversation', kwargs={'username': 'bob'}), {})
        self.assertTrue(ConversationPin.objects.filter(user=self.alice, other=self.bob).exists())
        self.client.post(reverse('unpin_conversation', kwargs={'username': 'bob'}), {})
        self.assertFalse(ConversationPin.objects.filter(user=self.alice, other=self.bob).exists())

        self.client.post(reverse('mute_conversation', kwargs={'username': 'bob'}), {})
        self.assertTrue(ConversationMute.objects.filter(user=self.alice, other=self.bob).exists())
        inbox = self.client.get('/inbox/')
        usernames = [row['user'].username for row in inbox.context['conversations']]
        self.assertIn('bob', usernames)
        muted_row = next(row for row in inbox.context['conversations'] if row['user'].username == 'bob')
        self.assertTrue(muted_row['muted'])

        self.client.post(reverse('unmute_conversation', kwargs={'username': 'bob'}), {})
        self.assertFalse(ConversationMute.objects.filter(user=self.alice, other=self.bob).exists())
        inbox_after = self.client.get('/inbox/')
        unmuted_row = next(row for row in inbox_after.context['conversations'] if row['user'].username == 'bob')
        self.assertFalse(unmuted_row['muted'])

    def test_pm_patch_and_delete_require_csrf_header(self):
        pm = PrivateMessage.objects.create(sender=self.alice, receiver=self.bob, text='csrf target')
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.alice)
        page = csrf_client.get(f'/inbox/{self.bob.username}/')
        self.assertEqual(page.status_code, 200)
        token = csrf_client.cookies['csrftoken'].value

        denied_patch = csrf_client.patch(
            f'/api/private-messages/{pm.pk}/',
            data=json.dumps({'message': 'no token'}),
            content_type='application/json',
        )
        self.assertEqual(denied_patch.status_code, 403)

        allowed_patch = csrf_client.patch(
            f'/api/private-messages/{pm.pk}/',
            data=json.dumps({'message': 'with token'}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(allowed_patch.status_code, 200)

        denied_delete = csrf_client.delete(f'/api/private-messages/{pm.pk}/')
        self.assertEqual(denied_delete.status_code, 403)

        allowed_delete = csrf_client.delete(
            f'/api/private-messages/{pm.pk}/',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(allowed_delete.status_code, 200)
        pm.refresh_from_db()
        self.assertTrue(pm.deleted)

    def test_received_inbox_html_omits_edit_and_delete_actions(self):
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='from bob')
        PrivateMessage.objects.create(sender=self.alice, receiver=self.bob, text='from alice')
        page = self.client.get(f'/inbox/{self.bob.username}/')
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'from bob')
        self.assertContains(page, 'from alice')
        self.assertContains(page, 'data-pm-action="edit"', count=1)
        self.assertContains(page, 'js/inbox_live.js')
        self.assertContains(page, 'data-conversations-url="/api/conversations/"')

    def test_conversations_api_requires_login_and_hides_blocked_peers(self):
        PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='hello alice')
        PrivateMessage.objects.create(sender=self.carol, receiver=self.alice, text='hello from carol')
        self.client.logout()
        anon = self.client.get('/api/conversations/')
        self.assertEqual(anon.status_code, 401)
        self.assertEqual(anon.json()['error'], 'unauthorized')

        self.client.force_login(self.alice)
        payload = self.client.get('/api/conversations/').json()
        self.assertEqual(payload['unread_count'], 2)
        usernames = [row['username'] for row in payload['conversations']]
        self.assertEqual(set(usernames), {'bob', 'carol'})

        from blog.models import Block
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        blocked = self.client.get('/api/conversations/').json()
        self.assertEqual([row['username'] for row in blocked['conversations']], ['carol'])
        self.assertEqual(blocked['unread_count'], 1)

    def test_user_search_api_and_pages_no_longer_dump_every_member(self):
        for i in range(3):
            self.create_user(f'searchme{i}')
        self.client.logout()
        anon = self.client.get('/api/users/?q=search')
        self.assertEqual(anon.status_code, 401)

        self.client.force_login(self.alice)
        payload = self.client.get('/api/users/?q=searchme').json()
        usernames = [row['username'] for row in payload['results']]
        self.assertEqual(usernames, ['searchme0', 'searchme1', 'searchme2'])
        self.assertNotIn('alice', usernames)

        home = self.client.get('/')
        self.assertNotContains(home, 'id="hiddenFrom"')
        self.assertContains(home, 'data-user-search-url="/api/users/"')
        inbox = self.client.get('/inbox/')
        self.assertNotContains(inbox, 'class="new-chat-user"')
        share_post = Message.objects.create(author=self.bob, text='share me')
        share = self.client.get(f'/messages/{share_post.pk}/share/')
        self.assertContains(share, 'id="share-receiver"')
        self.assertNotContains(share, '<option value="bob">')

        created = self.client.post(
            '/messages/new/',
            {'text': 'hide by username', 'hidden_from_usernames': 'bob, carol', 'next': '/'},
        )
        self.assertEqual(created.status_code, 302)
        post = Message.objects.get(text='hide by username')
        self.assertEqual(set(post.hidden_from.values_list('username', flat=True)), {'bob', 'carol'})

    def test_profile_composer_uses_shared_home_composer_ids(self):
        home = self.client.get('/')
        profile = self.client.get('/profile/')
        for response in (home, profile):
            self.assertContains(response, 'id="messageInput"')
            self.assertContains(response, 'id="images"')
            self.assertContains(response, 'id="charCounter"')
            self.assertContains(response, 'id="imagePreview"')

    def test_banned_api_client_gets_json_unauthorized(self):
        self.alice.banned = True
        self.alice.save(update_fields=['banned'])
        response = self.client.get('/api/conversations/')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['error'], 'unauthorized')

    def test_pm_json_rejects_non_string_message(self):
        response = self.client.post(
            '/api/private-messages/',
            data=json.dumps({'receiver': 'bob', 'message': ['nope']}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], 'message must be a string')

    def test_successful_post_unpin(self):
        post = Message.objects.create(author=self.alice, text='pin this')
        self.client.post(reverse('pin_message', kwargs={'pk': post.pk}), {'next': '/'})
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.pinned_message_id, post.pk)
        self.client.post(reverse('unpin_message', kwargs={'pk': post.pk}), {'next': '/'})
        self.alice.refresh_from_db()
        self.assertIsNone(self.alice.pinned_message_id)
