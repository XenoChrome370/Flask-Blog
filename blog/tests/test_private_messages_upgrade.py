import json

from django.test import override_settings

from blog.constants import PRIVATE_MESSAGE_MAX_LENGTH
from blog.helpers import serialize_private_message, unread_count_for
from blog.models import Block, PrivateMessage, PrivateMessageImage

from .base import BaseTestCase


class PrivateMessagesUpgradeTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.alice = self.create_user('alice')
        self.bob = self.create_user('bob')
        self.carol = self.create_user('carol')
        self.client.force_login(self.alice)

    def api_post_json(self, payload):
        return self.client.post(
            '/api/private-messages/',
            data=json.dumps(payload),
            content_type='application/json',
        )

    def api_patch(self, pk, payload):
        return self.client.patch(
            f'/api/private-messages/{pk}/',
            data=json.dumps(payload),
            content_type='application/json',
        )

    def send_text(self, sender, receiver, text):
        return PrivateMessage.objects.create(sender=sender, receiver=receiver, text=text)

    def test_serializer_includes_contract_fields_and_deleted_payload(self):
        pm = self.send_text(self.alice, self.bob, 'hello bob')
        pm = PrivateMessage.objects.select_related('sender', 'receiver').prefetch_related('images').get(pk=pm.pk)
        data = serialize_private_message(pm)
        self.assertEqual(
            set(data),
            {
                'id', 'sender', 'receiver', 'message', 'images',
                'read', 'read_at', 'edited_at', 'deleted', 'created_at',
                'shared_post',
            },
        )
        self.assertEqual(data['message'], 'hello bob')
        self.assertEqual(data['images'], [])
        self.assertFalse(data['read'])
        self.assertIsNone(data['read_at'])
        self.assertIsNone(data['edited_at'])
        self.assertFalse(data['deleted'])
        self.assertEqual(data['created_at'], pm.created_at.isoformat())
        self.assertIsNone(data['shared_post'])

        listed = self.client.get('/api/private-messages/?with=bob').json()
        self.assertEqual(listed['receipts'], [])
        result = listed['results'][0]
        self.assertEqual(set(result), set(data))

        pm.deleted = True
        pm.text = 'secret leftover'
        pm.edited_at = pm.created_at
        serialized = serialize_private_message(pm)
        self.assertTrue(serialized['deleted'])
        self.assertEqual(serialized['message'], '')
        self.assertEqual(serialized['images'], [])
        self.assertIsNone(serialized['edited_at'])

    def test_edit_success_sets_edited_at_and_unchanged_is_noop(self):
        created = self.api_post_json({'receiver': 'bob', 'message': 'original'}).json()
        pk = created['id']
        self.assertIsNone(created['edited_at'])

        noop = self.api_patch(pk, {'message': '  original\r\n'})
        self.assertEqual(noop.status_code, 200)
        noop_body = noop.json()
        self.assertEqual(noop_body['status'], 'success')
        self.assertEqual(noop_body['message'], 'original')
        self.assertIsNone(noop_body['edited_at'])
        self.assertIsNone(PrivateMessage.objects.get(pk=pk).edited_at)

        edited = self.api_patch(pk, {'message': 'updated text'})
        self.assertEqual(edited.status_code, 200)
        body = edited.json()
        self.assertEqual(body['status'], 'success')
        self.assertEqual(body['message'], 'updated text')
        self.assertIsNotNone(body['edited_at'])
        self.assertFalse(body['deleted'])
        pm = PrivateMessage.objects.get(pk=pk)
        self.assertEqual(pm.text, 'updated text')
        self.assertIsNotNone(pm.edited_at)
        self.assertEqual(body['edited_at'], pm.edited_at.isoformat())

    def test_edit_auth_ownership_deleted_length_and_empty_rules(self):
        pk = self.api_post_json({'receiver': 'bob', 'message': 'mine'}).json()['id']

        anon = self.client.__class__()
        self.assertEqual(
            anon.patch(
                f'/api/private-messages/{pk}/',
                data=json.dumps({'message': 'nope'}),
                content_type='application/json',
            ).status_code,
            401,
        )
        self.assertEqual(self.api_patch(999999, {'message': 'missing'}).status_code, 404)

        carol_msg = self.send_text(self.carol, self.bob, 'not alice')
        self.assertEqual(self.api_patch(carol_msg.pk, {'message': 'hack'}).status_code, 404)

        self.client.force_login(self.bob)
        forbidden = self.api_patch(pk, {'message': 'bob edit'})
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(forbidden.json()['error'], 'you can only edit your own messages')

        self.client.force_login(self.alice)
        too_long = self.api_patch(pk, {'message': 'x' * (PRIVATE_MESSAGE_MAX_LENGTH + 1)})
        self.assertEqual(too_long.status_code, 400)
        self.assertEqual(too_long.json()['error'], 'message is too long')

        empty = self.api_patch(pk, {'message': '   '})
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(empty.json()['error'], 'message or image required')

        self.assertEqual(
            self.client.patch(
                f'/api/private-messages/{pk}/',
                data='{bad',
                content_type='application/json',
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.patch(
                f'/api/private-messages/{pk}/',
                data='[1,2]',
                content_type='application/json',
            ).status_code,
            400,
        )

        image_only = self.client.post(
            '/api/private-messages/',
            {'receiver': 'bob', 'message': '', 'images': self.upload('ok.png', self.make_png_bytes())},
        )
        self.assertEqual(image_only.status_code, 201)
        image_pk = image_only.json()['id']
        cleared = self.api_patch(image_pk, {'message': ''})
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()['message'], '')
        self.assertEqual(len(cleared.json()['images']), 1)

        self.client.delete(f'/api/private-messages/{pk}/')
        deleted_edit = self.api_patch(pk, {'message': 'revive'})
        self.assertEqual(deleted_edit.status_code, 400)
        self.assertEqual(deleted_edit.json()['error'], 'cannot edit a deleted message')

    def test_delete_soft_deletes_images_and_is_idempotent(self):
        created = self.client.post(
            '/api/private-messages/',
            {
                'receiver': 'bob',
                'message': 'with photo',
                'images': self.upload('keep.png', self.make_png_bytes()),
            },
        )
        self.assertEqual(created.status_code, 201)
        pk = created.json()['id']
        self.assertEqual(PrivateMessageImage.objects.filter(private_message_id=pk).count(), 1)

        anon = self.client.__class__()
        self.assertEqual(anon.delete(f'/api/private-messages/{pk}/').status_code, 401)

        self.client.force_login(self.bob)
        forbidden = self.client.delete(f'/api/private-messages/{pk}/')
        self.assertEqual(forbidden.status_code, 403)
        self.assertEqual(forbidden.json()['error'], 'you can only delete your own messages')

        self.client.force_login(self.alice)
        deleted = self.client.delete(f'/api/private-messages/{pk}/')
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {'status': 'success', 'id': pk, 'deleted': True})

        pm = PrivateMessage.objects.get(pk=pk)
        self.assertTrue(pm.deleted)
        self.assertEqual(pm.text, '')
        self.assertIsNone(pm.edited_at)
        self.assertEqual(PrivateMessageImage.objects.filter(private_message_id=pk).count(), 0)

        listed = self.client.get('/api/private-messages/?with=bob').json()['results']
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]['deleted'])
        self.assertEqual(listed[0]['message'], '')
        self.assertEqual(listed[0]['images'], [])
        self.assertIsNone(listed[0]['edited_at'])

        again = self.client.delete(f'/api/private-messages/{pk}/')
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json(), {'status': 'success', 'id': pk, 'deleted': True})
        self.assertEqual(self.client.delete('/api/private-messages/999999/').status_code, 404)

    def test_search_q_filters_thread_and_validates(self):
        self.send_text(self.alice, self.bob, 'Hello there')
        later = self.send_text(self.bob, self.alice, 'hello again')
        deleted = self.send_text(self.alice, self.bob, 'hello deleted secret')
        self.send_text(self.alice, self.carol, 'hello carol thread')
        deleted.deleted = True
        deleted.text = ''
        deleted.save(update_fields=['deleted', 'text'])

        unread_before = unread_count_for(self.alice)
        self.assertEqual(unread_before, 1)

        with override_settings(PM_PAGE_SIZE=1):
            first = self.client.get('/api/private-messages/?with=bob&q=HELLO').json()
            self.assertEqual([m['id'] for m in first['results']], [later.id])
            self.assertTrue(first['has_more'])
            self.assertEqual(first['receipts'], [])
            self.assertEqual(unread_count_for(self.alice), 1)

        found = self.client.get('/api/private-messages/?with=bob&q=hello').json()
        texts = [m['message'] for m in found['results']]
        self.assertEqual(texts, ['hello again', 'Hello there'])
        self.assertNotIn('hello deleted secret', texts)
        self.assertNotIn('hello carol thread', texts)
        self.assertFalse(found['has_more'])

        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=   ').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=' + ('a' * 101)).status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=hello&since_id=1').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=hello&before_id=9').status_code, 400)
        self.assertEqual(
            self.client.get(f'/api/private-messages/?with=bob&q=hello&around_id={later.id}').status_code,
            400,
        )

    def test_around_id_window_flags_and_isolation(self):
        ids = [self.send_text(self.alice, self.bob, f'm{i}').id for i in range(1, 12)]
        other_thread = self.send_text(self.alice, self.carol, 'carol only')
        unread = self.send_text(self.bob, self.alice, 'still unread')
        ids.append(unread.id)

        with override_settings(PM_PAGE_SIZE=5):
            mid = ids[5]
            body = self.client.get(f'/api/private-messages/?with=bob&around_id={mid}').json()
            self.assertEqual([m['id'] for m in body['results']], ids[3:8])
            self.assertTrue(body['has_older'])
            self.assertTrue(body['has_newer'])
            self.assertTrue(body['has_more'])
            self.assertEqual(body['has_more'], body['has_older'])
            self.assertEqual(unread_count_for(self.alice), 1)

            first = self.client.get(f'/api/private-messages/?with=bob&around_id={ids[0]}').json()
            self.assertEqual([m['id'] for m in first['results']], ids[:5])
            self.assertFalse(first['has_older'])
            self.assertTrue(first['has_newer'])
            self.assertFalse(first['has_more'])

            last = self.client.get(f'/api/private-messages/?with=bob&around_id={ids[-1]}').json()
            self.assertEqual([m['id'] for m in last['results']], ids[-5:])
            self.assertTrue(last['has_older'])
            self.assertFalse(last['has_newer'])
            self.assertTrue(last['has_more'])

        missing = self.client.get('/api/private-messages/?with=bob&around_id=999999')
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()['error'], 'message not found')
        isolated = self.client.get(f'/api/private-messages/?with=bob&around_id={other_thread.id}')
        self.assertEqual(isolated.status_code, 404)
        self.assertEqual(isolated.json()['error'], 'message not found')
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&around_id=abc').status_code, 400)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&around_id=0').status_code, 400)
        self.assertEqual(
            self.client.get(f'/api/private-messages/?with=bob&around_id={ids[0]}&since_id=1').status_code,
            400,
        )
        self.assertEqual(
            self.client.get(f'/api/private-messages/?with=bob&around_id={ids[0]}&before_id=9').status_code,
            400,
        )

    def test_receipt_ids_returns_own_sent_and_read_at_after_receiver_reads(self):
        own = self.send_text(self.alice, self.bob, 'from alice')
        incoming = self.send_text(self.bob, self.alice, 'from bob')
        other_thread = self.send_text(self.alice, self.carol, 'to carol')

        before = self.client.get(
            f'/api/private-messages/?with=bob&since_id=0&receipt_ids={own.id},{incoming.id},{other_thread.id}'
        ).json()
        self.assertEqual(len(before['receipts']), 1)
        self.assertEqual(before['receipts'][0]['id'], own.id)
        self.assertFalse(before['receipts'][0]['read'])
        self.assertIsNone(before['receipts'][0]['read_at'])
        self.assertEqual(before['receipts'], sorted(before['receipts'], key=lambda item: item['id']))

        self.client.force_login(self.bob)
        self.assertEqual(self.client.get('/api/private-messages/?with=alice').status_code, 200)
        own.refresh_from_db()
        self.assertTrue(own.read)
        self.assertIsNotNone(own.read_at)

        self.client.force_login(self.alice)
        after = self.client.get(
            f'/api/private-messages/?with=bob&around_id={own.id}&receipt_ids={incoming.id},{own.id}'
        ).json()
        self.assertEqual([item['id'] for item in after['receipts']], [own.id])
        self.assertTrue(after['receipts'][0]['read'])
        self.assertEqual(after['receipts'][0]['read_at'], own.read_at.isoformat())

        defaulted = self.client.get('/api/private-messages/?with=bob').json()
        self.assertEqual(defaulted['receipts'], [])

        for raw in ['', 'abc', '0', '-1', '1.5', '1,', ',2', '1,x']:
            resp = self.client.get(f'/api/private-messages/?with=bob&receipt_ids={raw}')
            self.assertEqual(resp.status_code, 400, raw)
            self.assertEqual(resp.json()['error'], 'invalid receipt_ids')
        too_many = ','.join(str(i) for i in range(1, 202))
        overflow = self.client.get(f'/api/private-messages/?with=bob&receipt_ids={too_many}')
        self.assertEqual(overflow.status_code, 400)
        self.assertEqual(overflow.json()['error'], 'invalid receipt_ids')

    def test_blocked_users_cannot_edit_delete_search_or_fetch_receipts(self):
        pk = self.send_text(self.alice, self.bob, 'pre-block').id
        Block.objects.create(blocker=self.alice, blocked=self.bob)

        self.assertEqual(self.client.get('/api/private-messages/?with=bob').status_code, 403)
        self.assertEqual(self.client.get('/api/private-messages/?with=bob&q=pre').status_code, 403)
        self.assertEqual(self.client.get(f'/api/private-messages/?with=bob&around_id={pk}').status_code, 403)
        self.assertEqual(
            self.client.get(f'/api/private-messages/?with=bob&receipt_ids={pk}').status_code,
            403,
        )
        self.assertEqual(self.api_patch(pk, {'message': 'after block'}).status_code, 403)
        self.assertEqual(self.client.delete(f'/api/private-messages/{pk}/').status_code, 403)
        self.assertEqual(PrivateMessage.objects.get(pk=pk).text, 'pre-block')
