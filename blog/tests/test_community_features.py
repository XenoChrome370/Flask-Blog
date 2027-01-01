from django.urls import reverse

from blog.helpers import unread_count_for, visible_messages_for
from blog.models import (
    ConversationMute,
    ConversationPin,
    Message,
    Mute,
    Notification,
    PrivateMessage,
    Reply,
    ReplyImage,
    User,
)

from .base import BaseTestCase


class CommunityFeatureTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def test_quote_pin_likes_and_profile_tabs(self):
        original = Message.objects.create(author=self.bob, text='original post')
        response = self.client.post(
            reverse('quote_message', kwargs={'pk': original.pk}),
            {'text': 'quoting this', 'next': '/'},
        )
        self.assertEqual(response.status_code, 302)
        quote = Message.objects.get(author=self.alice, is_quote=True)
        self.assertEqual(quote.quoted_message_id, original.pk)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.bob,
                actor=self.alice,
                kind=Notification.KIND_QUOTE,
            ).exists()
        )

        nested_quote = self.client.post(
            reverse('quote_message', kwargs={'pk': quote.pk}),
            {'text': '', 'next': '/'},
        )
        self.assertEqual(nested_quote.status_code, 302)
        flattened = Message.objects.filter(author=self.alice, is_quote=True).exclude(pk=quote.pk).get()
        self.assertEqual(flattened.quoted_message_id, original.pk)
        self.assertEqual(flattened.text, '')

        self.client.force_login(self.bob)
        self.client.post(reverse('pin_message', kwargs={'pk': original.pk}), {'next': '/'})
        self.bob.refresh_from_db()
        self.assertEqual(self.bob.pinned_message_id, original.pk)
        profile = self.client.get(f'/users/{self.bob.username}/')
        self.assertContains(profile, 'Pinned post')

        original.liked_by.add(self.alice)
        likes = self.client.get(reverse('message_likes', kwargs={'pk': original.pk}))
        self.assertContains(likes, 'alice')
        likes_tab = self.client.get(f'/users/{self.alice.username}/?tab=likes')
        self.assertContains(likes_tab, 'original post')

        self.client.force_login(self.alice)
        steal_pin = self.client.post(reverse('pin_message', kwargs={'pk': original.pk}), {'next': '/'})
        self.assertEqual(steal_pin.status_code, 302)
        self.alice.refresh_from_db()
        self.assertIsNone(self.alice.pinned_message_id)

    def test_quote_and_share_respect_hidden_from_and_blocks(self):
        hidden = Message.objects.create(author=self.bob, text='secret quote source')
        hidden.hidden_from.set([self.alice])
        self.assertEqual(
            self.client.get(reverse('quote_message', kwargs={'pk': hidden.pk})).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse('quote_message', kwargs={'pk': hidden.pk}), {'text': 'nope'}).status_code,
            404,
        )

        visible = Message.objects.create(author=self.bob, text='share me')
        visible.hidden_from.set([self.carol])
        share = self.client.post(
            reverse('share_message', kwargs={'pk': visible.pk}),
            {'receiver': 'carol', 'text': 'look'},
        )
        self.assertEqual(share.status_code, 200)
        self.assertFalse(PrivateMessage.objects.filter(shared_message=visible).exists())

        ok = self.client.post(
            reverse('share_message', kwargs={'pk': visible.pk}),
            {'receiver': 'bob', 'text': 'sharing back'},
        )
        self.assertEqual(ok.status_code, 302)
        pm = PrivateMessage.objects.get(shared_message=visible)
        self.assertEqual(pm.receiver_id, self.bob.pk)

        self.client.force_login(self.bob)
        thread = self.client.get(f'/inbox/{self.alice.username}/')
        self.assertContains(thread, 'share me')
        api = self.client.get('/api/private-messages/?with=alice').json()
        self.assertTrue(api['results'][-1]['shared_post']['available'])

        visible.hidden_from.add(self.bob)
        api_hidden = self.client.get('/api/private-messages/?with=alice').json()
        self.assertFalse(api_hidden['results'][-1]['shared_post']['available'])

    def test_reply_likes_images_and_nesting(self):
        post = Message.objects.create(author=self.bob, text='thread root')
        image = self.upload('reply.png', self.make_png_bytes())
        response = self.client.post(
            reverse('reply', kwargs={'pk': post.pk}),
            {'text': '', 'images': image, 'next': f'/messages/{post.pk}/'},
        )
        self.assertEqual(response.status_code, 302)
        parent = Reply.objects.get(message=post, author=self.alice)
        self.assertEqual(parent.text, '')
        self.assertEqual(ReplyImage.objects.filter(reply=parent).count(), 1)

        nested = self.client.post(
            reverse('reply', kwargs={'pk': post.pk}),
            {'text': 'nested reply', 'parent_id': parent.pk, 'next': f'/messages/{post.pk}/'},
        )
        self.assertEqual(nested.status_code, 302)
        child = Reply.objects.get(text='nested reply')
        self.assertEqual(child.parent_id, parent.pk)

        deeper = self.client.post(
            reverse('reply', kwargs={'pk': post.pk}),
            {'text': 'still one level', 'parent_id': child.pk, 'next': f'/messages/{post.pk}/'},
        )
        self.assertEqual(deeper.status_code, 302)
        flattened = Reply.objects.get(text='still one level')
        self.assertEqual(flattened.parent_id, parent.pk)

        like = self.client.post(reverse('like_reply', kwargs={'pk': parent.pk}), {'next': '/'})
        self.assertEqual(like.status_code, 302)
        self.assertTrue(parent.liked_by.filter(pk=self.alice.pk).exists())

        self.client.force_login(self.bob)
        ajax = self.client.post(
            reverse('like_reply', kwargs={'pk': child.pk}),
            {'next': '/'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax.status_code, 200)
        self.assertTrue(ajax.json()['liked'])
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.alice,
                actor=self.bob,
                kind=Notification.KIND_REPLY_LIKE,
                reply=child,
            ).exists()
        )

        self.client.force_login(self.alice)
        self.client.post(reverse('delete_reply', kwargs={'pk': parent.pk}), {'next': '/'})
        child.refresh_from_db()
        self.assertIsNone(child.parent_id)
        self.assertTrue(Reply.objects.filter(pk=child.pk).exists())

        bad = self.client.post(
            reverse('reply', kwargs={'pk': post.pk}),
            {
                'text': 'too many',
                'images': [
                    self.upload('a.png', self.make_png_bytes()),
                    self.upload('b.png', self.make_png_bytes()),
                    self.upload('c.png', self.make_png_bytes()),
                    self.upload('d.png', self.make_png_bytes()),
                ],
                'next': '/',
            },
        )
        self.assertEqual(bad.status_code, 302)
        self.assertFalse(Reply.objects.filter(text='too many').exists())

    def test_mute_hides_feed_not_profile_and_prefs_block_notifications(self):
        post = Message.objects.create(author=self.bob, text='bob feed post')
        self.client.post(reverse('mute_user', kwargs={'username': 'bob'}), {'next': '/'})
        self.assertTrue(Mute.objects.filter(muter=self.alice, muted=self.bob).exists())

        home = self.client.get('/')
        self.assertNotContains(home, 'bob feed post')
        profile = self.client.get(f'/users/{self.bob.username}/')
        self.assertContains(profile, 'bob feed post')
        self.assertContains(profile, 'Unmute')

        alice_post = Message.objects.create(author=self.alice, text='alice muted-like target')
        self.client.force_login(self.bob)
        self.client.post(f'/messages/{alice_post.pk}/like/', {'next': '/'})
        self.client.force_login(self.alice)
        notes = self.client.get('/notifications/')
        self.assertNotContains(notes, 'liked your post')

        self.client.post(reverse('unmute_user', kwargs={'username': 'bob'}), {'next': '/'})
        home_after = self.client.get('/')
        self.assertContains(home_after, 'bob feed post')

        self.alice.notify_likes = False
        self.alice.save(update_fields=['notify_likes'])
        own = Message.objects.create(author=self.alice, text='alice post')
        self.client.force_login(self.bob)
        self.client.post(f'/messages/{own.pk}/like/', {'next': '/'})
        self.assertFalse(
            Notification.objects.filter(
                recipient=self.alice,
                actor=self.bob,
                kind=Notification.KIND_LIKE,
                message=own,
            ).exists()
        )

        prefs = self.client.force_login(self.alice)
        save = self.client.post(
            reverse('save_notification_preferences'),
            {
                'notify_likes': 'on',
                'notify_replies': 'on',
                'notify_mentions': 'on',
                'notify_follows': 'on',
                'notify_quotes': 'on',
            },
        )
        self.assertEqual(save.status_code, 302)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.notify_likes)

    def test_inbox_search_pin_mute_and_unread_badge(self):
        first = PrivateMessage.objects.create(sender=self.bob, receiver=self.alice, text='find this needle')
        PrivateMessage.objects.create(sender=self.carol, receiver=self.alice, text='other chat')
        PrivateMessage.objects.create(sender=self.bob, receiver=self.carol, text='not alice needle')

        search = self.client.get('/inbox/?q=needle')
        self.assertContains(search, 'find this needle')
        self.assertNotContains(search, 'not alice needle')
        self.assertContains(search, f'around_id={first.pk}')

        self.assertEqual(unread_count_for(self.alice), 2)
        self.client.post(reverse('mute_conversation', kwargs={'username': 'bob'}), {})
        self.assertTrue(ConversationMute.objects.filter(user=self.alice, other=self.bob).exists())
        self.assertEqual(unread_count_for(User.objects.get(pk=self.alice.pk)), 1)

        jump = self.client.get(f'/inbox/bob/?around_id={first.pk}')
        self.assertEqual(jump.status_code, 200)
        self.assertContains(jump, 'find this needle')

        self.client.post(reverse('pin_conversation', kwargs={'username': 'carol'}), {})
        self.assertTrue(ConversationPin.objects.filter(user=self.alice, other=self.carol).exists())
        inbox = self.client.get('/inbox/')
        conversations = inbox.context['conversations']
        self.assertEqual(conversations[0]['user'].username, 'carol')
        self.assertTrue(conversations[0]['pinned'])

        self.client.force_login(self.carol)
        hidden = self.client.get('/inbox/?q=needle')
        self.assertContains(hidden, 'not alice needle')
        self.assertNotContains(hidden, 'find this needle')

    def test_hidden_quote_embed_does_not_leak_original(self):
        original = Message.objects.create(author=self.bob, text='hidden original text')
        quote = Message.objects.create(
            author=self.carol,
            text='carol quote',
            is_quote=True,
            quoted_message=original,
        )
        original.hidden_from.set([self.alice])
        page = self.client.get('/')
        self.assertContains(page, 'carol quote')
        self.assertContains(page, 'Post unavailable')
        self.assertNotContains(page, 'hidden original text')
        self.assertTrue(visible_messages_for(self.alice).filter(pk=quote.pk).exists())
        self.assertFalse(visible_messages_for(self.alice).filter(pk=original.pk).exists())

    def test_empty_quote_posts_can_be_edited(self):
        original = Message.objects.create(author=self.bob, text='quote source')
        created = self.client.post(
            reverse('quote_message', kwargs={'pk': original.pk}),
            {'text': '', 'next': '/'},
        )
        self.assertEqual(created.status_code, 302)
        quote = Message.objects.get(author=self.alice, is_quote=True, quoted_message=original)
        self.assertEqual(quote.text, '')

        edit_page = self.client.get(reverse('edit_message', kwargs={'pk': quote.pk}))
        self.assertEqual(edit_page.status_code, 200)
        self.assertNotIn('required', edit_page.context['form'].fields['text'].widget.attrs)

        saved = self.client.post(
            reverse('edit_message', kwargs={'pk': quote.pk}),
            {'text': '', 'hidden_from': [self.carol.pk], 'next': '/'},
        )
        self.assertEqual(saved.status_code, 302)
        quote.refresh_from_db()
        self.assertEqual(quote.text, '')
        self.assertTrue(quote.hidden_from.filter(pk=self.carol.pk).exists())
