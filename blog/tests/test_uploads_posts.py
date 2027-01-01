from io import BytesIO
from pathlib import Path
from unittest import mock

from django.test import override_settings
from PIL import Image

from blog.helpers import sync_message_tags_and_mentions, visible_messages_for
from blog.models import Hashtag, Message, MessageImage, Reply, User

from .base import BaseTestCase


class UploadAndPostTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def post_url(self):
        return '/messages/new/'

    def test_fake_extension_and_format_spoof_rejected_without_files_or_rows(self):
        uploads = [
            self.upload('evil.png', b'#!/bin/sh\necho pwned', 'image/png'),
            self.upload('tiff.jpg', self._tiff_bytes(), 'image/jpeg'),
            self.upload('vector.svg', b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 'image/svg+xml'),
        ]
        for fake in uploads:
            with self.subTest(name=fake.name):
                response = self.client.post(
                    self.post_url(),
                    {'text': f'try {fake.name}', 'images': fake, 'next': '/'},
                )
                self.assertEqual(response.status_code, 302)
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(MessageImage.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def _tiff_bytes(self):
        buf = BytesIO()
        Image.new('RGB', (20, 20)).save(buf, format='TIFF')
        return buf.getvalue()

    def test_image_size_limit_and_count_limit_enforced(self):
        with override_settings(MAX_IMAGE_FILE_SIZE=1024):
            big = self.upload('big.png', self.make_png_bytes(size=(400, 400)))
            self.assertGreater(big.size, 1024)
            self.client.post(self.post_url(), {'text': 'too big', 'images': big, 'next': '/'})
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

        with override_settings(MAX_IMAGES_PER_POST=2):
            files = [
                self.upload(f'img{i}.png', self.make_png_bytes(color=(i * 40, 0, 0, 255)))
                for i in range(3)
            ]
            response = self.client.post(
                self.post_url(),
                {'text': 'too many images', 'images': files, 'next': '/'},
            )
            self.assertEqual(response.status_code, 302)
            messages = list(response.wsgi_request._messages)
            self.assertTrue(any('up to 2 images' in str(m) for m in messages))
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def test_large_jpeg_exif_orientation_and_metadata_and_downscale(self):
        big_jpeg = self.upload('holiday.jpg', self.make_jpeg_bytes(size=(3000, 2000), orientation=6), 'image/jpeg')
        self.client.post(self.post_url(), {'text': 'vacation photo', 'images': big_jpeg, 'next': '/'})
        self.assertEqual(Message.objects.count(), 1)
        img_model = MessageImage.objects.get()
        self.assertTrue(img_model.image.name.endswith('.jpg'))
        self.assertNotIn('holiday', img_model.image.name)
        with img_model.image.open('rb') as f:
            saved = Image.open(f)
            self.assertEqual(saved.format, 'JPEG')
            self.assertLessEqual(max(saved.size), 1920)
            self.assertEqual(saved.size, (1280, 1920))
            self.assertEqual(len(saved.getexif()), 0)
        self.assertLess(Path(img_model.image.path).stat().st_size, 1_000_000)

    def test_transparent_png_keeps_alpha_and_gif_keeps_animation(self):
        png = self.upload('alpha.png', self.make_png_bytes(size=(2500, 100), color=(1, 2, 3, 0), mode='RGBA'))
        gif_bytes = self.make_gif_bytes(frames=3)
        with Image.open(BytesIO(gif_bytes)) as probe:
            self.assertEqual(probe.n_frames, 3)
        gif = self.upload('anim.gif', gif_bytes, 'image/gif')
        self.client.post(self.post_url(), {'text': 'two formats', 'images': [png, gif], 'next': '/'})
        imgs = list(MessageImage.objects.order_by('id'))
        self.assertEqual(len(imgs), 2)
        with imgs[0].image.open('rb') as f:
            p = Image.open(f)
            self.assertEqual(p.format, 'PNG')
            self.assertEqual(p.mode, 'RGBA')
            self.assertLessEqual(p.size[0], 1920)
        with imgs[1].image.open('rb') as f:
            saved_gif = f.read()
            g = Image.open(BytesIO(saved_gif))
            self.assertEqual(g.format, 'GIF')
            self.assertEqual(g.n_frames, 3)
        self.assertNotEqual(saved_gif, gif_bytes)

    def test_gif_polyglot_trailer_is_stripped_on_reencode(self):
        payload = self.make_gif_bytes(frames=2) + b'<script>alert(1)</script>'
        gif = self.upload('poly.gif', payload, 'image/gif')
        self.client.post(self.post_url(), {'text': 'gif upload', 'images': gif, 'next': '/'})
        img = MessageImage.objects.get()
        with img.image.open('rb') as stored:
            data = stored.read()
        self.assertNotIn(b'<script>alert(1)</script>', data)
        with Image.open(BytesIO(data)) as decoded:
            self.assertEqual(decoded.format, 'GIF')
            self.assertEqual(decoded.n_frames, 2)

    def test_atomic_rollback_cleans_db_rows_and_files_when_second_image_fails(self):
        original_save = MessageImage.save
        calls = {'n': 0}

        def flaky_save(self_model, *args, **kwargs):
            calls['n'] += 1
            if calls['n'] == 2:
                raise OSError('simulated disk failure on second image')
            return original_save(self_model, *args, **kwargs)

        files = [
            self.upload('one.png', self.make_png_bytes()),
            self.upload('two.png', self.make_png_bytes(color=(0, 255, 0, 255))),
        ]
        with mock.patch.object(MessageImage, 'save', new=flaky_save), self.assertLogs('blog.views', level='ERROR'):
            response = self.client.post(
                self.post_url(),
                {'text': 'atomic post', 'images': files, 'next': '/'},
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(MessageImage.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def test_atomic_rollback_when_tag_sync_fails_after_files_written(self):
        files = [self.upload('one.png', self.make_png_bytes())]
        with mock.patch('blog.views.sync_message_tags_and_mentions', side_effect=RuntimeError('boom')), self.assertLogs('blog.views', level='ERROR'):
            self.client.post(self.post_url(), {'text': 'tag fail #tag', 'images': files, 'next': '/'})
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(MessageImage.objects.count(), 0)
        self.assertEqual(self.media_files(), [])

    def test_delete_message_removes_image_files_after_commit_and_unused_hashtags(self):
        self.client.post(
            self.post_url(),
            {'text': 'delete me #ephemeral', 'images': self.upload('del.png', self.make_png_bytes()), 'next': '/'},
        )
        msg = Message.objects.get()
        img_path = Path(msg.images.get().image.path)
        self.assertTrue(img_path.exists())
        self.assertTrue(Hashtag.objects.filter(name='ephemeral').exists())

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f'/messages/{msg.pk}/delete/', {'next': '/'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Message.objects.filter(pk=msg.pk).exists())
        self.assertFalse(img_path.exists())
        self.assertFalse(Hashtag.objects.filter(name='ephemeral').exists())

    def test_edit_message_renders_errors_without_losing_input_or_images(self):
        self.client.post(
            self.post_url(),
            {'text': 'original text #oldtag', 'images': self.upload('a.png', self.make_png_bytes()), 'next': '/'},
        )
        msg = Message.objects.get()
        old_img = msg.images.get()
        old_path = Path(old_img.image.path)

        response = self.client.get(f'/messages/{msg.pk}/edit/?next=/favorites/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'original text #oldtag')

        new_img = self.upload('new.png', self.make_png_bytes(color=(0, 0, 255, 255)))
        response = self.client.post(
            f'/messages/{msg.pk}/edit/',
            {
                'text': '   ',
                'images': new_img,
                'remove_images': [str(old_img.pk)],
                'next': '/',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        msg.refresh_from_db()
        self.assertEqual(msg.text, 'original text #oldtag')
        self.assertTrue(MessageImage.objects.filter(pk=old_img.pk).exists())
        self.assertTrue(old_path.exists())
        self.assertEqual(len(list(Path(self.media_dir.name).rglob('*.*'))), 1)

    def test_edit_message_updates_text_tags_mentions_hidden_from_and_images(self):
        self.client.post(
            self.post_url(),
            {
                'text': 'before #oldtag',
                'images': self.upload('a.png', self.make_png_bytes()),
                'hidden_from': [self.carol.pk],
                'next': '/',
            },
        )
        msg = Message.objects.get()
        old_img = msg.images.get()

        response = self.client.post(
            f'/messages/{msg.pk}/edit/',
            {
                'text': 'after #NewTag hi @bob',
                'remove_images': [str(old_img.pk)],
                'images': self.upload('b.png', self.make_png_bytes(color=(0, 200, 0, 255))),
                'hidden_from': [],
                'next': '/',
            },
        )
        self.assertEqual(response.status_code, 302)
        msg.refresh_from_db()
        self.assertEqual(msg.text, 'after #NewTag hi @bob')
        self.assertEqual(list(msg.hashtags.values_list('name', flat=True)), ['newtag'])
        self.assertEqual(list(msg.mentions.values_list('username', flat=True)), ['bob'])
        self.assertEqual(msg.hidden_from.count(), 0)
        self.assertFalse(MessageImage.objects.filter(pk=old_img.pk).exists())
        self.assertEqual(msg.images.count(), 1)
        self.assertEqual(msg.images.get().image.name != old_img.image.name, True)

        bob_view = visible_messages_for(self.bob).get(pk=msg.pk)
        self.assertTrue(bob_view.mentions_me)
        self.assertTrue(bob_view.is_liked is False)
        self.assertEqual(self.client.get(f'/hashtags/newtag/').context['page_obj'].paginator.count, 1)
        self.assertEqual(self.client.get(f'/hashtags/oldtag/').context['page_obj'].paginator.count, 0)

    def test_edit_image_total_count_enforced_against_remaining_images(self):
        files = [
            self.upload(f'{i}.png', self.make_png_bytes(color=(i * 20, 0, 0, 255)))
            for i in range(1, 6)
        ]
        self.client.post(self.post_url(), {'text': 'five imgs', 'images': files, 'next': '/'})
        msg = Message.objects.get()
        self.assertEqual(msg.images.count(), 5)

        response = self.client.post(
            f'/messages/{msg.pk}/edit/',
            {
                'text': 'five plus one too many',
                'images': self.upload('6.png', self.make_png_bytes()),
                'next': '/',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(msg.images.count(), 5)
        msg.refresh_from_db()
        self.assertEqual(msg.text, 'five imgs')

        first_img_id = msg.images.first().pk
        ok = self.client.post(
            f'/messages/{msg.pk}/edit/',
            {
                'text': 'swap one image cleanly',
                'remove_images': [str(first_img_id)],
                'images': self.upload('replacement.png', self.make_png_bytes(color=(0, 0, 200, 255))),
                'next': '/',
            },
        )
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(msg.images.count(), 5)
        self.assertFalse(MessageImage.objects.filter(pk=first_img_id).exists())

    def test_unauthorized_edit_and_delete_blocked(self):
        msg = Message.objects.create(author=self.alice, text='owned by alice')
        self.client.force_login(self.bob)
        self.client.post(f'/messages/{msg.pk}/edit/', {'text': 'hacked', 'next': '/'})
        self.client.post(f'/messages/{msg.pk}/delete/', {'next': '/'})
        msg.refresh_from_db()
        self.assertEqual(msg.text, 'owned by alice')
        self.assertTrue(Message.objects.filter(pk=msg.pk).exists())
        self.assertEqual(self.client.get(f'/messages/{msg.pk}/edit/').status_code, 302)

    def test_reply_validation_permissions_and_edit_preserves_invalid_input(self):
        msg = Message.objects.create(author=self.alice, text='post for replies')
        self.client.post(f'/messages/{msg.pk}/reply/', {'text': '   ', 'next': '/'})
        self.assertEqual(Reply.objects.count(), 0)

        self.client.post(f'/messages/{msg.pk}/reply/', {'text': 'Nice post!', 'next': '/'})
        r = Reply.objects.get()
        response = self.client.post(f'/replies/{r.pk}/edit/', {'text': '  '})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reply cannot be empty!')
        r.refresh_from_db()
        self.assertEqual(r.text, 'Nice post!')

        self.client.post(f'/replies/{r.pk}/edit/', {'text': 'Updated reply'})
        r.refresh_from_db()
        self.assertEqual(r.text, 'Updated reply')

        self.client.force_login(self.bob)
        self.client.post(f'/replies/{r.pk}/edit/', {'text': 'bob cannot edit'})
        r.refresh_from_db()
        self.assertEqual(r.text, 'Updated reply')

    def test_hashtag_exact_matching_case_insensitive_and_profile_hashtag_show_replies(self):
        texts = [
            'Morning #Art show',
            'Second #ART post',
            '#artist gallery talk',
            '#artwork sketch',
            'foo#art inline',
        ]
        created = []
        for t in texts:
            m = Message.objects.create(author=self.bob, text=t)
            sync_message_tags_and_mentions(m)
            created.append(m)
        Reply.objects.create(message=created[0], author=self.alice, text='reply visible on hashtag page')

        response = self.client.get('/hashtags/art/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].paginator.count, 2)
        self.assertContains(response, 'reply visible on hashtag page')

        self.assertEqual(self.client.get('/hashtags/ART/').context['page_obj'].paginator.count, 2)
        self.assertEqual(self.client.get('/hashtags/artist/').context['page_obj'].paginator.count, 1)

    def test_exact_mentions_recent_list_links_and_hidden_from_privacy(self):
        ann = self.create_user('ann')
        anna = self.create_user('anna')
        m1 = Message.objects.create(author=self.bob, text='hello @ann!')
        sync_message_tags_and_mentions(m1)
        m2 = Message.objects.create(author=self.bob, text='hello @anna and mail@ann.com')
        sync_message_tags_and_mentions(m2)
        hidden_mention = Message.objects.create(author=self.bob, text='secret @ann')
        hidden_mention.hidden_from.set([ann])
        sync_message_tags_and_mentions(hidden_mention)

        self.assertEqual(list(m1.mentions.values_list('username', flat=True)), ['ann'])
        self.assertEqual(list(m2.mentions.values_list('username', flat=True)), ['anna'])

        self.client.force_login(ann)
        response = self.client.get(f'/users/{ann.username}/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([m.pk for m in response.context['recent_mentions']], [m1.pk])
        self.assertContains(response, f'href="/messages/{m1.pk}/"')
        self.assertNotContains(response, 'secret @ann')
        self.assertNotContains(response, 'mail@ann.com')

        visible_m1 = visible_messages_for(ann).get(pk=m1.pk)
        visible_m2 = visible_messages_for(ann).get(pk=m2.pk)
        self.assertTrue(visible_m1.mentions_me)
        self.assertFalse(visible_m2.mentions_me)

    def test_following_feed_tabs_search_and_pagination(self):
        for i in range(12):
            Message.objects.create(author=self.bob, text=f'bob post {i}')
        for i in range(8):
            Message.objects.create(author=self.carol, text=f'carol special needle {i}')
        own = Message.objects.create(author=self.alice, text='alice own status')
        self.alice.following.add(self.bob)

        with override_settings(POSTS_PER_PAGE=5):
            all_page = self.client.get('/')
            self.assertEqual(len(all_page.context['messages_list']), 5)
            self.assertEqual(all_page.context['page_obj'].paginator.count, 21)
            self.assertContains(all_page, '?page=2')

            p2 = self.client.get('/?page=2')
            self.assertEqual(p2.context['page_obj'].number, 2)
            self.assertEqual(len(p2.context['messages_list']), 5)
            overflow = self.client.get('/?page=9999')
            self.assertEqual(overflow.status_code, 200)
            self.assertEqual(overflow.context['page_obj'].number, overflow.context['page_obj'].paginator.num_pages)

            following = self.client.get('/?feed=following')
            self.assertEqual(following.context['page_obj'].paginator.count, 13)
            self.assertEqual(following.context['feed_filter'], 'following')
            self.assertEqual(self.client.get('/?feed=bogus').context['feed_filter'], 'all')

            search = self.client.get('/?q=special+needle&page=2')
            self.assertEqual(search.context['page_obj'].paginator.count, 8)
            self.assertEqual(search.context['page_obj'].number, 2)
            self.assertEqual(len(search.context['messages_list']), 3)

        self.assertIsNotNone(own)

    def test_search_respects_hidden_from(self):
        secret = Message.objects.create(author=self.bob, text='supersecret keyword')
        secret.hidden_from.set([self.alice])
        response = self.client.get('/?q=supersecret')
        self.assertEqual(response.context['page_obj'].paginator.count, 0)

    def test_profile_like_favorite_and_reply_all_work_via_shared_card(self):
        msg = Message.objects.create(author=self.bob, text='shared card post')
        self.client.post(f'/messages/{msg.pk}/like/', {'next': f'/users/{self.bob.username}/'})
        self.client.post(f'/messages/{msg.pk}/favorite/', {'next': '/'})
        self.client.post(f'/messages/{msg.pk}/reply/', {'text': 'reply via card', 'next': '/'})
        for url in [f'/users/{self.bob.username}/', '/favorites/', f'/messages/{msg.pk}/']:
            response = self.client.get(url)
            self.assertContains(response, 'reply via card', msg_prefix=url)
            self.assertContains(response, 'aria-pressed="true"', msg_prefix=url)

    def test_likes_annotations_avoid_loading_liker_rows_and_like_toggle(self):
        p0 = Message.objects.create(author=self.bob, text='zero likes')
        p1 = Message.objects.create(author=self.bob, text='many likes')
        users = [self.create_user(f'liker{i}') for i in range(30)]
        for u in users:
            p1.liked_by.add(u)
        p1.liked_by.add(self.alice)

        qs1 = visible_messages_for(self.alice).filter(pk=p0.pk)
        qs2 = visible_messages_for(self.alice).filter(pk=p1.pk)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        with CaptureQueriesContext(connection) as ctx1:
            row0 = qs1.get()
        with CaptureQueriesContext(connection) as ctx2:
            row1 = qs2.get()
        self.assertEqual(len(ctx1.captured_queries), len(ctx2.captured_queries))
        self.assertEqual(row0.likes_count, 0)
        self.assertEqual(row1.likes_count, 31)
        self.assertTrue(row1.is_liked)
        self.assertFalse(row0.is_liked)

        self.client.post(f'/messages/{p1.pk}/like/', {'next': '/'})
        self.assertFalse(p1.liked_by.filter(pk=self.alice.pk).exists())
        self.client.post(f'/messages/{p1.pk}/like/', {'next': '/'})
        self.assertTrue(p1.liked_by.filter(pk=self.alice.pk).exists())

    def test_directory_counts_not_multiplied_by_joins_and_self_follow_blocked(self):
        for i in range(3):
            u = self.create_user(f'follower{i}')
            u.following.add(self.bob)
        for i in range(2):
            u = self.create_user(f'followed{i}')
            self.bob.following.add(u)

        response = self.client.get('/users/')
        bob_row = [u for u in response.context['user_list'] if u.pk == self.bob.pk][0]
        self.assertEqual(bob_row.follower_count, 3)
        self.assertEqual(bob_row.following_count, 2)

        self.client.post('/users/alice/follow/', {'next': '/'})
        self.assertFalse(self.alice.following.filter(pk=self.alice.pk).exists())
        self.client.post('/users/bob/follow/', {'next': '/'})
        self.assertTrue(self.alice.following.filter(pk=self.bob.pk).exists())
        self.client.post('/users/bob/unfollow/', {'next': '/'})
        self.assertFalse(self.alice.following.filter(pk=self.bob.pk).exists())
