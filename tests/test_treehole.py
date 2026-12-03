from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from flask import Flask, request, abort
import requests

from backend.api.demo_pages import create_demo_pages
from backend.services.treehole_moderation import moderate_treehole


class TreeholeTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.database = Path(workspace.name) / 'test.sqlite3'
        self.client = self.open_database()
        self.author = self.new_author()
        self.other = self.new_author()

    def open_database(self, password='test-password'):
        app = Flask(__name__)
        def owner():
            token = request.headers.get('Authorization', '').removeprefix('Bearer ')
            if not token.startswith('test-user-'):
                abort(401, '请先登录')
            return token
        app.register_blueprint(create_demo_pages(
            self.database, password,
            lambda body: ('published', '自动审核通过') if body == '鼓励测试' else ('pending', '待复核'),
            diary_owner=owner,
        ))
        return app.test_client()

    def new_author(self):
        from uuid import uuid4
        return {'Authorization': 'Bearer test-user-' + uuid4().hex}

    def post(self, body):
        response = self.client.post('/api/demo/posts', json={'kind': '鼓励', 'body': body}, headers=self.author)
        self.assertEqual(response.status_code, 200)
        return response.json['id']

    def lists(self, headers):
        return self.client.get('/api/demo/posts', headers=headers).json

    def test_pending_post_is_private_and_author_only(self):
        item_id = self.post('待审测试')
        self.assertIn(item_id, [row['id'] for row in self.lists(self.author)['mine']])
        self.assertNotIn(item_id, [row['id'] for row in self.lists(self.other)['public']])
        self.assertEqual(self.lists(self.other)['mine'], [])
        url = f'/api/demo/posts/{item_id}/withdraw'
        self.assertEqual(self.client.post(url, headers=self.other).status_code, 404)
        self.assertEqual(self.client.post(url, headers=self.author).status_code, 200)

    def test_remove_checks_reviewer_and_records_audit(self):
        item_id = self.post('鼓励测试')
        url = f'/api/demo/review/posts/{item_id}'
        action = {'action': 'remove', 'reason': '测试下架'}
        self.assertIn(item_id, [row['id'] for row in self.lists(self.other)['public']])
        self.assertEqual(self.client.post(url, json=action, headers=self.other).status_code, 401)
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        self.assertEqual(self.client.post(url, json=action, headers=reviewer).status_code, 200)
        self.assertNotIn(item_id, [row['id'] for row in self.lists(self.other)['public']])
        self.assertEqual(self.lists(self.author)['mine'][0]['state'], 'removed')
        history = self.client.get('/api/demo/review/history', headers=reviewer).json
        self.assertEqual((history[0]['post_id'], history[0]['action'], history[0]['reason']),
                         (item_id, 'remove', '测试下架'))
        self.assertEqual(self.client.post('/api/demo/review/logout', headers=reviewer).status_code, 200)
        self.assertEqual(self.client.get('/api/demo/review/history', headers=reviewer).status_code, 401)

    def test_posts_and_author_survive_restart_and_old_login_expires_on_password_change(self):
        item_id = self.post('鼓励测试')
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}

        self.client = self.open_database(password='new-password')
        self.assertIn(item_id, [row['id'] for row in self.lists(self.other)['public']])
        self.assertIn(item_id, [row['id'] for row in self.lists(self.author)['mine']])
        self.assertEqual(self.client.get('/api/demo/review/history', headers=reviewer).status_code, 401)
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'new-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        history = self.client.get('/api/demo/review/history', headers=reviewer).json
        self.assertEqual(history[0]['post_id'], item_id)

    def test_comments_follow_moderation_and_only_published_are_public(self):
        post_id = self.post('鼓励测试')
        url = f'/api/demo/posts/{post_id}/comments'
        approved = self.client.post(url, json={'body': '鼓励测试'}, headers=self.other)
        pending = self.client.post(url, json={'body': '需要复核'}, headers=self.other)
        self.assertEqual((approved.json['state'], pending.json['state']), ('published', 'pending'))
        public = next(row for row in self.lists(self.author)['public'] if row['id'] == post_id)
        self.assertEqual([row['id'] for row in public['comments']], [approved.json['id']])
        self.assertEqual(len(self.lists(self.author)['mine_comments']), 0)
        self.assertEqual(len(self.lists(self.other)['mine_comments']), 2)
        self.assertEqual(self.client.post(url, json={'body': '测试'}).status_code, 401)
        self.assertEqual(self.client.post(url, json={'body': ' '}, headers=self.other).status_code, 400)
        self.assertEqual(self.client.post('/api/demo/posts/9999/comments', json={'body': '鼓励测试'},
                                          headers=self.other).status_code, 404)

        comment_id = pending.json['id']
        review_url = f'/api/demo/review/comments/{comment_id}'
        self.assertEqual(self.client.post(review_url, json={'action': 'approve'}, headers=self.other).status_code, 401)
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        self.assertEqual(self.client.post(review_url, json={'action': 'approve'}, headers=reviewer).status_code, 200)
        self.assertEqual(len(next(row for row in self.lists(self.author)['public'] if row['id'] == post_id)['comments']), 2)
        self.assertEqual(self.client.post(f'/api/demo/comments/{comment_id}/withdraw', headers=self.author).status_code, 404)
        self.assertEqual(self.client.post(f'/api/demo/comments/{comment_id}/withdraw', headers=self.other).status_code, 200)
        self.assertEqual(len(next(row for row in self.lists(self.author)['public'] if row['id'] == post_id)['comments']), 1)
        history = self.client.get('/api/demo/review/history', headers=reviewer).json
        self.assertTrue(any(row['target_type'] == 'comment' and row['comment_id'] == comment_id
                            and row['action'] == 'withdraw' for row in history))

        self.client = self.open_database()
        self.assertEqual(self.lists(self.other)['mine_comments'][0]['state'], 'withdrawn')
        self.assertEqual(self.client.post(f'/api/demo/review/posts/{post_id}',
                                          json={'action': 'remove'}, headers=reviewer).status_code, 200)
        self.assertNotIn(post_id, [row['id'] for row in self.lists(self.author)['public']])
        self.assertEqual(self.client.post(url, json={'body': '鼓励测试'}, headers=self.other).status_code, 404)

    def test_replies_to_comments_require_a_public_target_under_the_same_post(self):
        post_id = self.post('鼓励测试')
        other_post_id = self.post('鼓励测试')
        url = f'/api/demo/posts/{post_id}/comments'
        parent_id = self.client.post(url, json={'body': '鼓励测试'}, headers=self.author).json['id']
        pending_id = self.client.post(url, json={'body': '需要复核'}, headers=self.author).json['id']
        reply = {'body': '鼓励测试', 'parent_comment_id': parent_id}
        self.assertEqual(self.client.post(f'/api/demo/posts/{other_post_id}/comments',
                                          json=reply, headers=self.other).status_code, 404)
        self.assertEqual(self.client.post(url, json=reply | {'parent_comment_id': pending_id},
                                          headers=self.other).status_code, 404)
        nested_id = self.client.post(url, json=reply, headers=self.other).json['id']
        pending_reply = self.client.post(url, json=reply | {'body': '需要复核'}, headers=self.other)
        self.assertEqual(pending_reply.json['state'], 'pending')

        def public_comments():
            return next(row['comments'] for row in self.lists(self.other)['public'] if row['id'] == post_id)

        self.assertEqual([row['id'] for row in public_comments()], [parent_id, nested_id])
        self.assertEqual(public_comments()[-1]['parent_comment_id'], parent_id)
        self.assertEqual(public_comments()[-1]['parent_body'], '鼓励测试')
        self.assertEqual(self.client.post(f'/api/demo/comments/{parent_id}/withdraw',
                                          headers=self.author).status_code, 200)
        self.assertEqual(self.client.post(url, json=reply, headers=self.other).status_code, 404)
        self.assertEqual([row['id'] for row in public_comments()], [nested_id])
        self.assertIsNone(public_comments()[0]['parent_body'])

    def test_reviewer_can_reject_or_remove_replies_without_affecting_parent(self):
        post_id = self.post('鼓励测试')
        url = f'/api/demo/posts/{post_id}/comments'
        pending_id = self.client.post(url, json={'body': '需要复核'}, headers=self.other).json['id']
        public_id = self.client.post(url, json={'body': '鼓励测试'}, headers=self.other).json['id']
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        comments = self.client.get('/api/demo/review/comments', headers=reviewer).json
        self.assertEqual({row['id'] for row in comments}, {pending_id, public_id})
        self.assertEqual(self.client.post(f'/api/demo/review/comments/{pending_id}',
                                          json={'action': 'reject'}, headers=reviewer).status_code, 400)
        self.assertEqual(self.client.post(f'/api/demo/review/comments/{pending_id}',
                                          json={'action': 'reject', 'reason': '测试原因'},
                                          headers=reviewer).status_code, 200)
        self.assertEqual(self.client.post(f'/api/demo/review/comments/{public_id}',
                                          json={'action': 'remove'}, headers=reviewer).status_code, 200)
        parent = next(row for row in self.lists(self.author)['public'] if row['id'] == post_id)
        self.assertEqual(parent['comments'], [])
        self.assertEqual({row['state'] for row in self.lists(self.other)['mine_comments']},
                         {'removed', 'rejected'})

    @patch('backend.services.treehole_moderation.requests.post')
    def test_rule_blocks_without_model_and_timeout_requires_review(self, request):
        self.assertEqual(moderate_treehole('访问 https://example.test', 'http://local', 'qwen')[0], 'blocked')
        request.assert_not_called()
        request.side_effect = requests.Timeout
        self.assertEqual(moderate_treehole('今天有点难受', 'http://local', 'qwen')[0], 'pending')

    @patch('backend.services.treehole_moderation.requests.post')
    def test_only_valid_moderation_result_can_publish(self, request):
        response = request.return_value
        response.json.return_value = {'message': {'content': '{"decision":"allow","category":"safe"}'}}
        self.assertEqual(moderate_treehole('今天有点难受', 'http://local', 'qwen')[0], 'published')
        response.json.return_value = {'message': {'content': '{"decision":"allow","category":"privacy"}'}}
        self.assertEqual(moderate_treehole('今天有点难受', 'http://local', 'qwen')[0], 'pending')

    def test_review_missing_post_returns_404(self):
        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        missing = self.client.post('/api/demo/review/posts/99999', json={'action': 'approve'}, headers=reviewer)
        self.assertEqual(missing.status_code, 404)

    def test_mine_items_include_created_at_while_public_schema_stays_minimal(self):
        post_id = self.post('鼓励测试')
        self.client.post(f'/api/demo/posts/{post_id}/comments', json={'body': '鼓励测试'}, headers=self.author)
        data = self.lists(self.author)
        self.assertTrue(data['mine'][0]['created_at'])
        self.assertTrue(data['mine_comments'][0]['created_at'])
        public = next(row for row in data['public'] if row['id'] == post_id)
        self.assertEqual(set(public), {'id', 'kind', 'body', 'day', 'comments'})
        self.assertEqual(set(public['comments'][0]), {'id', 'post_id', 'body', 'day', 'parent_comment_id', 'parent_body'})

    def test_pagination_for_diaries_posts_and_review_endpoints(self):
        for day, body in (('2026-11-10', 'd1'), ('2026-11-11', 'd2'), ('2026-11-12', 'd3'), ('2026-11-13', 'd4')):
            self.assertEqual(self.client.post('/api/demo/diaries', json={'day': day, 'mood': '平静', 'body': body}, headers=self.author).status_code, 200)
        d_p1 = self.client.get('/api/demo/diaries?limit=2&offset=0', headers=self.author)
        self.assertEqual([r['body'] for r in d_p1.json], ['d4', 'd3'])
        self.assertEqual(d_p1.headers['X-Has-More'], '1')
        self.assertEqual(d_p1.headers['X-Next-Offset'], '2')
        d_p2 = self.client.get('/api/demo/diaries?limit=2&offset=2', headers=self.author)
        self.assertEqual([r['body'] for r in d_p2.json], ['d2', 'd1'])
        self.assertEqual(d_p2.headers['X-Has-More'], '0')
        d_filtered = self.client.get('/api/demo/diaries?from_day=2026-11-12&to_day=2026-11-13', headers=self.author)
        self.assertEqual([r['body'] for r in d_filtered.json], ['d4', 'd3'])

        post_ids = [self.post('鼓励测试') for _ in range(4)]
        for idx in range(3):
            self.client.post(f'/api/demo/posts/{post_ids[-1]}/comments', json={'body': '鼓励测试' if idx % 2 == 0 else '待审'}, headers=self.author)
        p1 = self.client.get('/api/demo/posts?limit=2&mine_limit=2', headers=self.author).json
        self.assertEqual(len(p1['public']), 2)
        self.assertTrue(p1['public_has_more'])
        self.assertEqual(len(p1['mine']), 2)
        self.assertTrue(p1['mine_has_more'])
        p2 = self.client.get(f"/api/demo/posts?limit=2&before_id={p1['public_next_before_id']}", headers=self.author).json
        self.assertEqual(len(p2['public']), 2)
        self.assertTrue(set(r['id'] for r in p1['public']).isdisjoint(r['id'] for r in p2['public']))

        login = self.client.post('/api/demo/review/login', json={'username': 'admin', 'password': 'test-password'})
        reviewer = {'Authorization': 'Bearer ' + login.json['token']}
        rp1 = self.client.get('/api/demo/review/posts?limit=2', headers=reviewer)
        self.assertEqual(len(rp1.json), 2)
        self.assertEqual(rp1.headers['X-Has-More'], '1')
        rp2 = self.client.get(f"/api/demo/review/posts?limit=2&before_id={rp1.headers['X-Next-Before-Id']}", headers=reviewer)
        self.assertEqual(len(rp2.json), 2)
        rc1 = self.client.get('/api/demo/review/comments?limit=2', headers=reviewer)
        self.assertEqual(len(rc1.json), 2)
        self.assertEqual(rc1.headers['X-Has-More'], '1')
        rh1 = self.client.get('/api/demo/review/history?limit=2&offset=0', headers=reviewer)
        self.assertEqual(len(rh1.json), 2)
        self.assertEqual(rh1.headers['X-Has-More'], '1')
        self.assertEqual(rh1.headers['X-Next-Offset'], '2')
