from django.urls import reverse

from .base import BaseTestCase


class NotFoundPageTests(BaseTestCase):
    def test_custom_404_page_offers_recovery_and_game(self):
        response = self.client.get('/this-page-does-not-exist-xyz/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Page not found', status_code=404)
        self.assertContains(response, 'Lost Dispatch', status_code=404)
        self.assertContains(response, 'id="lostDispatchCanvas"', status_code=404)
        self.assertContains(response, 'css/not-found.css', status_code=404)
        self.assertContains(response, 'js/not_found_game.js', status_code=404)
        self.assertContains(response, reverse('about'), status_code=404)
        self.assertContains(response, 'Log in', status_code=404)
        self.assertNotContains(response, 'id="notFoundSearch"', status_code=404)
        self.assertNotContains(response, 'onclick=', status_code=404)
        self.assertNotContains(response, '<style', status_code=404)
        self.assertNotContains(response, 'style="', status_code=404)

    def test_authenticated_404_includes_search_and_people_link(self):
        user = self.create_user('alice')
        self.client.force_login(user)
        response = self.client.get('/missing-thread/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'id="notFoundSearch"', status_code=404)
        self.assertContains(response, reverse('users_directory'), status_code=404)
        self.assertContains(response, 'Go back to the homepage', status_code=404)
        self.assertNotContains(response, 'Sign up', status_code=404)
