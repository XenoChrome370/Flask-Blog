import json
from pathlib import Path

from django.conf import settings

from PIL import Image

from .base import BaseTestCase


class WebAppIconAndShellTests(BaseTestCase):
    def test_favicon_route_redirects_to_static_icon(self):
        response = self.client.get('/favicon.ico')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/static/', response['Location'])
        self.assertIn('favicon', response['Location'])

    def test_manifest_json_declares_web_app_icons(self):
        response = self.client.get('/manifest.webmanifest')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('application/manifest+json'))

        manifest = json.loads(response.content.decode('utf-8'))
        self.assertEqual(manifest['name'], 'Message Board')
        self.assertEqual(manifest['short_name'], 'Message Board')
        self.assertEqual(manifest['display'], 'standalone')
        self.assertEqual(manifest['start_url'], '/')
        self.assertEqual(manifest['theme_color'], '#070707')

        icons = manifest.get('icons', [])
        sizes = {icon['sizes'] for icon in icons}
        self.assertIn('192x192', sizes)
        self.assertIn('512x512', sizes)
        purposes = {icon.get('purpose') for icon in icons}
        self.assertIn('maskable', purposes)
        self.assertIn('any', purposes)

        for icon in icons:
            self.assertTrue(icon['src'].startswith('/static/'), icon['src'])
            relative = icon['src'].removeprefix('/static/')
            local_path = Path(settings.BASE_DIR) / 'static' / relative
            self.assertTrue(local_path.is_file(), f'Missing static icon file: {local_path}')

    def test_pages_reference_icons_manifest_and_liquid_glass_layer(self):
        user = self.create_user('iconfan')
        login_page = self.client.get('/login/')
        self.assertContains(login_page, 'rel="manifest"')
        self.assertContains(login_page, 'icons/icon.svg')
        self.assertContains(login_page, 'icons/mask-icon.svg')
        self.assertContains(login_page, 'apple-touch-icon.png')
        self.assertContains(login_page, 'css/liquid-glass.css')
        self.assertContains(login_page, 'js/liquid-glass.js')
        self.assertContains(login_page, 'class="logo-mark"')
        self.assertContains(login_page, 'brand-mark-svg')

        self.client.force_login(user)
        home = self.client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, 'class="logo-mark"')
        self.assertContains(home, 'brand-mark-svg')
        self.assertContains(home, 'rel="apple-touch-icon"')

    def test_static_icon_assets_exist_with_expected_dimensions(self):
        static_root = Path(settings.BASE_DIR) / 'static'
        expected_pngs = {
            'icon.png': (512, 512),
            'apple-touch-icon.png': (180, 180),
            'icons/icon-192.png': (192, 192),
            'icons/icon-maskable-192.png': (192, 192),
            'icons/icon-maskable-512.png': (512, 512),
        }
        for rel, dims in expected_pngs.items():
            path = static_root / rel
            self.assertTrue(path.is_file(), rel)
            with Image.open(path) as img:
                self.assertEqual(img.size, dims, rel)

        for rel in ('icons/icon.svg', 'icons/mask-icon.svg'):
            path = static_root / rel
            self.assertTrue(path.is_file(), rel)
            self.assertIn('<svg', path.read_text(encoding='utf-8'))

        with Image.open(static_root / 'apple-touch-icon.png') as touch:
            if touch.mode == 'RGBA':
                self.assertEqual(touch.getchannel('A').getextrema(), (255, 255))
            else:
                self.assertEqual(touch.mode, 'RGB')

        ico_path = static_root / 'favicon.ico'
        self.assertTrue(ico_path.is_file() and ico_path.stat().st_size > 0)
        with Image.open(ico_path) as ico:
            self.assertEqual(ico.format, 'ICO')

    def test_ajax_social_actions_do_not_queue_stale_flashes(self):
        from blog.models import Message

        user = self.create_user('socialuser')
        author = self.create_user('authoruser')
        post = Message.objects.create(author=author, text='ajax flash check')
        self.client.force_login(user)

        for url in (
            f'/messages/{post.pk}/like/',
            f'/messages/{post.pk}/favorite/',
            f'/messages/{post.pk}/unfavorite/',
        ):
            with self.subTest(ajax_url=url):
                resp = self.client.post(
                    url,
                    {'next': '/'},
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                )
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(len(list(resp.wsgi_request._messages)), 0)

        normal_resp = self.client.post(f'/messages/{post.pk}/like/', {'next': '/'})
        self.assertEqual(normal_resp.status_code, 302)
        self.assertGreater(len(list(normal_resp.wsgi_request._messages)), 0)
