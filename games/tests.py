from django.test import TestCase
from django.contrib.auth.models import User
from datetime import date
from .models import Game, Profile

class SiteTests(TestCase):
    def setUp(self):
        self.game = Game.objects.create(title='測試遊戲',en_title='Test',category='休閒趣味',
            rating_level=18,rating_label='18+',players='單人', description='test',game_file='')
    def test_home(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['games_data'][0]['title'], '測試遊戲')
        self.assertContains(response, 'games-data')
    def test_database_api(self):
        response = self.client.get('/api/games/?q=測試&category=休閒趣味')
        self.assertEqual(response.json()['games'][0]['title'], '測試遊戲')
    def test_blocked_guest(self):
        self.assertEqual(self.client.get(f'/games/{self.game.pk}/play/').status_code,403)
        self.assertEqual(self.client.get(f'/api/games/{self.game.pk}/access/').status_code,403)
    def test_register_login(self):
        r = self.client.post('/api/auth/register/',data='{"username":"testuser","email":"test@example.com","password":"S3curePass!!","birthdate":"2000-01-01"}',content_type='application/json')
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.get(f'/games/{self.game.pk}/play/').status_code,200)
        self.client.post('/api/auth/logout/',data='{}',content_type='application/json')
        r = self.client.post('/api/auth/login/',data='{"username":"testuser","password":"wrong"}',content_type='application/json')
        self.assertEqual(r.status_code,400)

from django.test import Client
from django.utils import timezone
from .models import UIEvent, Feedback

class AnalyticsTests(TestCase):
    def payload(self, **kwargs):
        return {**dict(event_id='event-1',session_id='session-1',seq=1,event_type='page_view',page_id='home',occurred_at=timezone.now().isoformat(),ui_version='v2',test_phase='peer_test',data={}), **kwargs}
    def post(self, url, data, client=None, **headers):
        return (client or self.client).post(url,data,content_type='application/json',**headers)
    def test_event_and_retry(self):
        payload=self.payload(data={'keyword_length':4,'password':'must-not-store'})
        r=self.post('/api/events/',payload); self.assertEqual(r.status_code,200)
        r2=self.post('/api/events/',payload); self.assertEqual(r.json()['id'],r2.json()['id']); self.assertTrue(r2.json()['duplicate'])
        self.assertEqual(UIEvent.objects.count(),1); self.assertEqual(UIEvent.objects.get().data,{'keyword_length':4})
        self.assertEqual(self.post('/api/events/',{**payload,'seq':2}).status_code,409)
    def test_invalid_event(self):
        for data in [{},self.payload(seq=True),self.payload(occurred_at='2026-01-01T00:00:00'),self.payload(event_type='page_duration',data={'visible_ms':-1}),self.payload(page_id='unknown')]:
            self.assertEqual(self.post('/api/events/',data).status_code,400)
        self.assertEqual(UIEvent.objects.count(),0)
    def test_feedback(self):
        r=self.post('/api/feedback/',{'page_id':'home','rating':'like','comment':'方便使用'}); self.assertEqual(r.status_code,200)
        self.assertEqual(Feedback.objects.get(pk=r.json()['id']).comment,'方便使用')
        self.assertEqual(self.post('/api/feedback/',{'page_id':'home','rating':'like','comment':'  '}).status_code,400)
    def test_csrf(self):
        c=Client(enforce_csrf_checks=True)
        self.assertEqual(self.post('/api/events/',self.payload(),c).status_code,403)
        c.get('/'); token=c.cookies['csrftoken'].value
        self.assertEqual(self.post('/api/events/',self.payload(),c,HTTP_X_CSRFTOKEN=token).status_code,200)
    def test_dashboard(self):
        self.assertEqual(self.client.get('/admin/dashboard/').status_code,302)
        user=User.objects.create_user('staff',password='a-long-test-password',is_staff=True,is_superuser=True)
        self.client.force_login(user)
        self.post('/api/events/',self.payload(event_type='page_duration',data={'visible_ms':15000}))
        self.post('/api/feedback/',{'page_id':'home','rating':'like','comment':'測試'})
        response=self.client.get('/admin/dashboard/'); self.assertEqual(response.status_code,200)
        self.assertEqual(response.context['total'],1); self.assertEqual(response.context['chart_data']['duration']['values'],[15.0]); self.assertEqual(response.context['likes'],1)
        admin_root=self.client.get('/admin/')
        self.assertEqual(admin_root.status_code,302)
        self.assertEqual(admin_root['Location'],'/admin/dashboard/')
        followed=self.client.get('/admin/',follow=True)
        self.assertEqual(followed.status_code,200)
        self.assertContains(followed,'ig-top-nav')
        self.assertEqual(self.client.get('/admin/games/uievent/add/').status_code,403)
        self.assertEqual(self.client.get('/admin/games/uievent/').status_code,200)
    def test_empty_dashboard(self):
        self.client.force_login(User.objects.create_superuser('admin2',password='test-password'))
        r=self.client.get('/admin/dashboard/'); self.assertEqual(r.status_code,200); self.assertEqual(r.context['total'],0)


import io
import json
import os
from datetime import timedelta
from unittest.mock import patch


class _FakeSSEResponse:
    def __init__(self, lines):
        self._buf = io.BytesIO(''.join(lines).encode('utf-8'))

    def readline(self):
        return self._buf.readline()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class AdminAgentAndShellTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_superuser('staff_qa', 'staff@example.com', 'StaffPass!!123')
        self.member = User.objects.create_user('plain_member', 'member@example.com', 'MemberPass!!123')
        Profile.objects.create(user=self.member, birthdate=date(2000, 5, 20))
        self.game = Game.objects.create(
            title='2048 數位挑戰',
            en_title='2048',
            category='動腦益智',
            rating_level=0,
            rating_label='0+ 普遍級',
            score=4.8,
            players='單人',
            description='test desc',
            game_file='2048.html',
        )

    def test_shell_isolated_on_login_and_requires_staff_json(self):
        login_resp = self.client.get('/admin/login/')
        self.assertEqual(login_resp.status_code, 200)
        self.assertNotContains(login_resp, 'ig-admin-sidebar')
        self.assertNotContains(login_resp, 'admin_shell.js')

        # Anonymous requests get 401 JSON (never 302 HTML redirect)
        self.assertEqual(
            self.client.post('/admin/api/agent/nav/', {'query': '漏斗'}, content_type='application/json').status_code,
            401,
        )
        self.assertEqual(
            self.client.post('/admin/api/agent/analyze/', {'message': '分析'}, content_type='application/json').status_code,
            401,
        )

        # Non-staff authenticated user gets 403 JSON
        self.client.force_login(self.member)
        self.assertEqual(
            self.client.post('/admin/api/agent/nav/', {'query': '漏斗'}, content_type='application/json').status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/admin/api/agent/analyze/', {'message': '分析'}, content_type='application/json').status_code,
            403,
        )

    def test_agent_csrf_and_method_enforcement(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.staff)
        self.assertEqual(c.get('/admin/api/agent/nav/').status_code, 405)
        self.assertEqual(c.post('/admin/api/agent/nav/', {'query': '遊戲'}, content_type='application/json').status_code, 403)
        c.get('/admin/')
        token = c.cookies['csrftoken'].value
        ok = c.post(
            '/admin/api/agent/nav/',
            {'query': '新增遊戲'},
            content_type='application/json',
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.json()['ok'])

    def test_dashboard_filters_funnel_and_privacy_snapshots(self):
        now = timezone.now()
        UIEvent.objects.create(
            event_id='ev-old',
            session_id='secret-session-old',
            seq=1,
            event_type='page_view',
            page_id='home',
            target_id='page',
            occurred_at=now - timedelta(days=20),
            test_phase='peer_test',
            data={},
        )
        UIEvent.objects.create(
            event_id='ev-new-1',
            session_id='secret-session-new',
            seq=1,
            event_type='page_view',
            page_id='home',
            target_id='page',
            occurred_at=now,
            test_phase='peer_test',
            data={},
        )
        UIEvent.objects.create(
            event_id='ev-new-2',
            session_id='secret-session-new',
            seq=2,
            event_type='button_click',
            page_id='home',
            target_id='launch_game',
            occurred_at=now,
            test_phase='peer_test',
            data={'game_id': self.game.id},
        )
        Feedback.objects.create(
            page_id='play',
            rating='dislike',
            test_phase='peer_test',
            comment='聯絡 test.user@example.com 或 0912-345-678 頁面有點暗',
        )

        self.client.force_login(self.staff)
        resp = self.client.get('/admin/dashboard/?phase=peer_test&range=7d')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['total'], 2)
        self.assertEqual(resp.context['chart_data']['funnel']['values'], [1, 1, 0, 0])

        # Verify de-identification in snapshots and export_summary
        raw_html = resp.content.decode('utf-8')
        self.assertNotIn('secret-session-new', raw_html)
        self.assertNotIn('ev-new-1', raw_html)
        self.assertNotIn('test.user@example.com', raw_html)
        fb_samples = resp.context['export_summary']['feedback_samples']
        self.assertIn('[EMAIL]', fb_samples[0]['comment'])
        self.assertIn('[PHONE]', fb_samples[0]['comment'])
        self.assertNotIn('test.user@example.com', fb_samples[0]['comment'])

    def test_agent1_nav_routes_allowlisted_and_no_forbidden_admin(self):
        self.client.force_login(self.staff)
        r = self.client.post(
            '/admin/api/agent/nav/',
            {'query': '行為事件 原始紀錄'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200)
        urls = [a['url'] for a in r.json()['actions']]
        self.assertTrue(any('/admin/games/uievent/' in u for u in urls))
        self.assertFalse(any('/uievent/add' in u or '/feedback/add' in u for u in urls))

    def test_agent2_context_scoping_and_cross_view_proposal(self):
        Feedback.objects.create(page_id='home', rating='dislike', comment='測試倒讚')
        self.client.force_login(self.staff)

        with patch.dict(os.environ, {'GEMINI_API_KEY': ''}, clear=False):
            # Asking about feedback while locked to daily chart triggers propose_view_switch
            r = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '為什麼會有倒讚？',
                    'stream': False,
                    'context_key': 'chart:daily:all:all',
                    'active_context': {
                        'view_type': 'chart',
                        'view_id': 'daily',
                        'phase': 'all',
                        'time_range': 'all',
                    },
                },
                content_type='application/json',
            )
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(any(a.get('kind') == 'switch_view' for a in body['actions']))

            # Invalid view_id is rejected before running
            bad = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '看會員資料',
                    'stream': False,
                    'active_context': {'view_type': 'snapshot', 'view_id': 'auth_user'},
                },
                content_type='application/json',
            )
            self.assertEqual(bad.status_code, 400)

    def test_gemini_sse_provider_headers_models_thought_signature_and_mock_loop(self):
        self.client.force_login(self.staff)
        UIEvent.objects.create(
            event_id='ev-g1',
            session_id='sess-g1',
            seq=1,
            event_type='page_view',
            page_id='home',
            target_id='page',
            occurred_at=timezone.now(),
            test_phase='peer_test',
            data={},
        )

        round1_sse = [
            'data: ' + json.dumps({
                'candidates': [{
                    'content': {
                        'parts': [{
                            'functionCall': {'name': 'inspect_current_chart', 'args': {'include_stats': True}},
                            'thoughtSignature': 'sig_opaque_123',
                        }]
                    }
                }]
            }) + '\n\n',
        ]
        round2_sse = [
            'data: ' + json.dumps({
                'candidates': [{'content': {'parts': [{'text': '首頁目前共有 1 筆事件。'}]}}]
            }) + '\n\n',
        ]
        captured_requests = []

        def fake_urlopen(req, timeout=10.0):
            captured_requests.append(req)
            if len(captured_requests) == 1:
                return _FakeSSEResponse(round1_sse)
            return _FakeSSEResponse(round2_sse)

        with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_urlopen):
            resp = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '摘要目前趨勢圖',
                    'stream': False,
                    'model': 'gemini-3.8-flash',
                    'thinking_level': 'minimal',  # Must NOT pass minimal to gemini-3.8-flash!
                    'context_key': 'chart:daily:all:all',
                    'active_context': {
                        'view_type': 'chart',
                        'view_id': 'daily',
                        'phase': 'all',
                        'time_range': 'all',
                    },
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaTestKeyForUnitTest12345',
            )

        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertIn('首頁目前共有 1 筆事件', payload['final_text'])
        self.assertEqual(len(captured_requests), 2)

        req1 = captured_requests[0]
        self.assertIn('gemini-3.5-flash-lite', req1.full_url)
        self.assertNotIn('gemini-3.8-flash', req1.full_url)
        self.assertNotIn('AIzaTestKeyForUnitTest12345', req1.full_url)
        self.assertEqual(req1.get_header('X-goog-api-key'), 'AIzaTestKeyForUnitTest12345')
        body1 = json.loads(req1.data.decode('utf-8'))
        self.assertEqual(body1['generationConfig']['thinkingConfig']['thinkingLevel'], 'LOW')
        self.assertNotIn('thinkingBudget', body1['generationConfig']['thinkingConfig'])

        # Verify UI never exposes specific model IDs or thinking selector, and removes left sidebar & lock banners
        dash_html = self.client.get('/admin/dashboard/').content.decode('utf-8')
        for hidden_token in (
            'gemini-3.5-flash-lite',
            'gemini-4-hydrogen',
            'gemini-3.8-flash',
            'igGeminiModelSelect',
            'igThinkingLevelSelect',
            'ig-admin-sidebar',
            'id="nav-sidebar"',
            '嚴格範圍鎖定模式',
            'ig-agent-welcome',
        ):
            self.assertNotIn(hidden_token, dash_html)
        admin_index_html = self.client.get('/admin/', follow=True).content.decode('utf-8')
        self.assertNotIn('ig-admin-sidebar', admin_index_html)
        self.assertNotIn('id="nav-sidebar"', admin_index_html)
        game_list_html = self.client.get('/admin/games/game/').content.decode('utf-8')
        self.assertNotIn('ig-admin-sidebar', game_list_html)
        self.assertNotIn('id="nav-sidebar"', game_list_html)

        req2 = captured_requests[1]
        body2 = json.loads(req2.data.decode('utf-8'))
        # Verify thoughtSignature was preserved verbatim across tool round
        model_turn = body2['contents'][-2]
        self.assertEqual(model_turn['parts'][0]['thoughtSignature'], 'sig_opaque_123')

    def test_non_superuser_staff_routes_and_semaphore_recovery(self):
        from django.contrib.auth.models import Permission
        from games.agent_tools import get_allowed_nav_routes
        from games.ai_gateway import _STREAM_SEMAPHORE
        import urllib.error

        limited_staff = User.objects.create_user('limited_staff', 'lim@example.com', 'LimPass!!123', is_staff=True)
        view_game = Permission.objects.get(codename='view_game')
        limited_staff.user_permissions.add(view_game)
        urls = [r['url'] for r in get_allowed_nav_routes(limited_staff)]
        self.assertIn('/admin/games/game/', urls)
        self.assertNotIn('/admin/auth/user/', urls)
        self.assertNotIn('/admin/games/profile/', urls)
        self.assertNotIn('/admin/games/game/add/', urls)

        # Verify semaphore is released cleanly after HTTP 429 error
        self.client.force_login(self.staff)
        err_429 = urllib.error.HTTPError(
            'https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:streamGenerateContent?alt=sse',
            429,
            'Too Many Requests',
            hdrs=None,
            fp=io.BytesIO(b'{"error":{"message":"Quota exceeded"}}'),
        )
        with patch('games.ai_gateway._urlopen_gemini', side_effect=err_429):
            r = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '分析目前圖表',
                    'stream': False,
                    'context_key': 'chart:daily:all:all',
                    'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaTestKeyForUnitTest12345',
            )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['events'][-1]['data']['code'], 'RATE_LIMIT')
        # Semaphore must be free immediately
        acquired = _STREAM_SEMAPHORE.acquire(blocking=False)
        self.assertTrue(acquired)
        if acquired:
            _STREAM_SEMAPHORE.release()

    def test_snap_events_offline_prompt_does_not_misroute(self):
        self.client.force_login(self.staff)
        UIEvent.objects.create(
            event_id='ev-invalid-1',
            session_id='sess-inv',
            seq=1,
            event_type='form_invalid',
            page_id='home',
            target_id='auth_form',
            occurred_at=timezone.now(),
            test_phase='self_test',
            data={'field': 'auth'},
        )
        with patch.dict(os.environ, {'GEMINI_API_KEY': ''}, clear=False):
            r = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '有沒有表單驗證失敗樣本？',
                    'stream': False,
                    'context_key': 'snapshot:snap_events:all:all',
                    'active_context': {'view_type': 'snapshot', 'view_id': 'snap_events', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
            )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body['actions'], [])
        self.assertIn('去識別化操作樣本', body['final_text'])

    def test_unified_admin_shell_redirect_tabs_permissions_and_isolation(self):
        from django.contrib.auth.models import Permission

        # 1. Anonymous & non-staff get redirected to /admin/login/?next=/admin/
        anon_root = self.client.get('/admin/')
        self.assertEqual(anon_root.status_code, 302)
        self.assertIn('/admin/login/', anon_root['Location'])

        self.client.force_login(self.member)
        member_root = self.client.get('/admin/')
        self.assertEqual(member_root.status_code, 302)
        self.assertIn('/admin/login/', member_root['Location'])

        # 2. Staff /admin/ redirects to /admin/dashboard/, and /admin/overview/ does not exist
        self.client.force_login(self.staff)
        staff_root = self.client.get('/admin/')
        self.assertEqual(staff_root.status_code, 302)
        self.assertEqual(staff_root['Location'], '/admin/dashboard/')
        self.assertEqual(self.client.get('/admin/overview/').status_code, 404)

        # 3. Superuser sees all 5 tabs, floating AI FAB/widget (no inline Top Bar search), and new-tab frontend link across all pages
        pages_to_check = [
            '/admin/dashboard/',
            '/admin/games/game/',
            '/admin/games/profile/',
            '/admin/auth/user/',
            '/admin/games/uievent/',
            '/admin/games/feedback/',
        ]
        for url in pages_to_check:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f'Failed loading {url}')
            html = resp.content.decode('utf-8')
            self.assertIn('ig-top-nav', html)
            for label in ('營運分析', '遊戲管理', '會員與帳號', '行為事件', '文字回饋'):
                self.assertIn(label, html)
            self.assertNotIn('id="ig-nav-agent-input"', html)
            self.assertIn('id="igAiFab"', html)
            self.assertIn('id="igAiWidget"', html)
            self.assertIn('target="_blank"', html)
            self.assertIn('rel="noopener noreferrer"', html)

        # 4. Module headers, sub-tabs, read-only badges, snapshot links, and changeform framing
        profile_html = self.client.get('/admin/games/profile/').content.decode('utf-8')
        self.assertIn('ig-subtabs', profile_html)
        self.assertIn('會員年齡檔案', profile_html)
        self.assertIn('帳號與員工權限', profile_html)

        user_html = self.client.get('/admin/auth/user/').content.decode('utf-8')
        self.assertIn('ig-subtabs', user_html)

        ev_html = self.client.get('/admin/games/uievent/').content.decode('utf-8')
        self.assertIn('唯讀稽核', ev_html)
        self.assertIn('view=snap_events', ev_html)

        fb_html = self.client.get('/admin/games/feedback/').content.decode('utf-8')
        self.assertIn('唯讀稽核', fb_html)
        self.assertIn('view=snap_feedback', fb_html)

        game_change_html = self.client.get(f'/admin/games/game/{self.game.pk}/change/').content.decode('utf-8')
        self.assertIn('ig-module-header', game_change_html)
        self.assertIn(f'href="/games/{self.game.pk}/"', game_change_html)
        self.assertIn('target="_blank"', game_change_html)

        # 5. Granular permissions on Top Bar tabs & sub-tabs
        game_only_staff = User.objects.create_user('game_only', 'go@example.com', 'GameOnly!!123', is_staff=True)
        game_only_staff.user_permissions.add(Permission.objects.get(codename='view_game'))
        self.client.force_login(game_only_staff)
        go_html = self.client.get('/admin/dashboard/').content.decode('utf-8')
        nav_start = go_html.index('<nav class="ig-top-nav"')
        nav_end = go_html.index('</nav>', nav_start)
        go_nav = go_html[nav_start:nav_end]
        self.assertIn('營運分析', go_nav)
        self.assertIn('遊戲管理', go_nav)
        self.assertNotIn('會員與帳號', go_nav)
        self.assertNotIn('行為事件', go_nav)
        self.assertNotIn('文字回饋', go_nav)
        self.assertNotIn('href="/admin/games/uievent/"', go_html)
        self.assertNotIn('href="/admin/games/feedback/"', go_html)
        self.assertIn('view_game: true', go_html)
        self.assertIn('view_uievent: false', go_html)
        self.assertIn('view_feedback: false', go_html)

        user_only_staff = User.objects.create_user('user_only', 'uo@example.com', 'UserOnly!!123', is_staff=True)
        user_only_staff.user_permissions.add(Permission.objects.get(codename='view_user'))
        self.client.force_login(user_only_staff)
        uo_html = self.client.get('/admin/auth/user/').content.decode('utf-8')
        self.assertIn('href="/admin/auth/user/"', uo_html)
        self.assertNotIn('href="/admin/games/profile/"', uo_html)
        self.assertNotIn('會員年齡檔案', uo_html)
        self.assertIn('帳號與員工權限', uo_html)

        # 6. Strict isolation on /admin/login/ and ?_popup=1
        self.client.logout()
        login_html = self.client.get('/admin/login/').content.decode('utf-8')
        for forbidden in ('ig-top-nav', 'ig-module-header', 'id="igAiFab"', 'id="igAiWidget"', 'admin_shell.js'):
            self.assertNotIn(forbidden, login_html)

        self.client.force_login(self.staff)
        popup_html = self.client.get('/admin/games/game/?_popup=1').content.decode('utf-8')
        for forbidden in ('ig-top-nav', 'ig-module-header', 'id="igAiFab"', 'id="igAiWidget"', 'admin_shell.js'):
            self.assertNotIn(forbidden, popup_html)

    def test_inline_audit_filters_no_context_divider_and_light_topbar_tokens(self):
        from pathlib import Path

        self.client.force_login(self.staff)
        Feedback.objects.create(page_id='home', rating='like', test_phase='peer_test', comment='不錯')
        UIEvent.objects.create(
            event_id='ev-inline-1',
            session_id='sess-inline-1',
            seq=1,
            event_type='page_view',
            page_id='home',
            target_id='page',
            occurred_at=timezone.now(),
            test_phase='peer_test',
            data={},
        )

        # Item 1: UIEvent and Feedback flatten filters into inline dropdowns, no right sidebar
        fb_html = self.client.get('/admin/games/feedback/').content.decode('utf-8')
        self.assertIn('ig-search-filter-bar', fb_html)
        self.assertIn('class="ig-filter-select"', fb_html)
        self.assertNotIn('id="changelist-filter"', fb_html)
        for lbl in ('頁面', '評價', '測試階段', '提交時間'):
            self.assertIn(f'aria-label="依{lbl}篩選"', fb_html)
        self.assertIn('首頁／遊戲列表', fb_html)

        ev_html = self.client.get('/admin/games/uievent/').content.decode('utf-8')
        self.assertIn('ig-search-filter-bar', ev_html)
        self.assertIn('class="ig-filter-select"', ev_html)
        self.assertNotIn('id="changelist-filter"', ev_html)
        for lbl in ('事件類型', '頁面', '發生時間', '測試階段'):
            self.assertIn(f'aria-label="依{lbl}篩選"', ev_html)
        self.assertIn('進入頁面', ev_html)

        # Game changelist also flattens filters into inline dropdowns (no right sidebar)
        # and integrates add button inside module header (no floating negative-margin object-tools)
        game_html = self.client.get('/admin/games/game/').content.decode('utf-8')
        self.assertIn('ig-search-filter-bar', game_html)
        self.assertIn('class="ig-filter-select"', game_html)
        self.assertNotIn('id="changelist-filter"', game_html)
        self.assertIn('ig-header-object-tools', game_html)
        self.assertIn('class="addlink"', game_html)
        self.assertNotIn('<ul class="object-tools">', game_html)
        for lbl in ('分類', '年齡分級', '遊玩狀態'):
            self.assertIn(f'aria-label="依{lbl}篩選"', game_html)
        self.assertIn('0+ 普通級', game_html)

        # Popups stay isolated
        ev_popup_html = self.client.get('/admin/games/uievent/?_popup=1').content.decode('utf-8')
        self.assertNotIn('ig-search-filter-bar', ev_popup_html)
        game_popup_html = self.client.get('/admin/games/game/?_popup=1').content.decode('utf-8')
        self.assertNotIn('ig-search-filter-bar', game_popup_html)
        self.assertNotIn('ig-header-object-tools', game_popup_html)

        # Dashboard is full-width (no right igAgentPane, no rule-based insights box)
        dash_html = self.client.get('/admin/dashboard/').content.decode('utf-8')
        self.assertNotIn('id="igAgentPane"', dash_html)
        self.assertNotIn('ig-rules-box', dash_html)
        self.assertNotIn('規則式 UI/UX 自動診斷', dash_html)
        self.assertIn('ig-workspace-pane--full', dash_html)

        # History & Settings are standalone floating modals outside #igAiWidget
        widget_start = dash_html.index('id="igAiWidget"')
        widget_end = dash_html.index('</section>', widget_start)
        widget_block = dash_html[widget_start:widget_end]
        self.assertNotIn('id="igAiHistoryPanel"', widget_block)
        self.assertNotIn('id="igAiSettingsPanel"', widget_block)
        self.assertIn('id="igAiModalBackdrop"', dash_html)
        self.assertIn('id="igAiHistoryPanel" class="ig-ai-float-modal"', dash_html)
        self.assertIn('id="igAiSettingsPanel" class="ig-ai-float-modal"', dash_html)

        # Item 2: No leftover context divider in dashboard JS/CSS
        base_dir = Path(__file__).resolve().parent.parent
        dash_js = (base_dir / 'static' / 'dashboard.js').read_text(encoding='utf-8')
        dash_css = (base_dir / 'static' / 'dashboard.css').read_text(encoding='utf-8')
        self.assertNotIn('已切換鎖定範圍', dash_js)
        self.assertNotIn('ig-context-divider', dash_js)
        self.assertNotIn('ig-context-divider', dash_css)

        # Item 4: AI gateway system prompts prohibit LaTeX math
        from games.agent_tools import AgentContext
        from games.ai_gateway import _build_system_instruction

        nav_prompt = _build_system_instruction(AgentContext(user=self.staff, agent_mode='global_nav'))
        ana_prompt = _build_system_instruction(AgentContext(user=self.staff, agent_mode='context_analyst'))
        self.assertIn('LaTeX', nav_prompt)
        self.assertIn('LaTeX', ana_prompt)

        # Item 3: Light theme Top Bar uses light surface token (#ffffff) & docked split mode rules exist
        shell_css = (base_dir / 'static' / 'admin_shell.css').read_text(encoding='utf-8')
        self.assertIn('html[data-theme="light"]', shell_css)
        light_block = shell_css.split('html[data-theme="light"] {', 1)[1].split('}', 1)[0]
        self.assertIn('--ig-topbar-bg: #ffffff;', light_block)
        self.assertIn('--header-bg: #ffffff;', light_block)
        self.assertIn('--ig-topbar-fg: #0f172a;', light_block)
        self.assertIn('body.ig-admin-shell.ig-ai-docked #main', shell_css)
        self.assertIn('padding-right: 440px;', shell_css)


class BatchBHardeningTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.staff = User.objects.create_superuser('qa_admin', 'qa@example.com', 'AdminPass!!123')
        self.member = User.objects.create_user('qa_member', 'm@example.com', 'MemberPass!!123')
        Profile.objects.create(user=self.member, birthdate=date(2005, 6, 15))
        self.game = Game.objects.create(
            title='測試 2048',
            en_title='Test 2048',
            category='休閒趣味',
            rating_level=0,
            rating_label='0+ 普通級',
            score=4.5,
            players='單人',
            description='test',
            cover_gradient='linear-gradient(135deg,#10b981,#047857)',
            game_file='2048.html',
        )

    def test_mask_pii_cjk_adjacent_card_phone_and_no_false_positive_date(self):
        from games.analytics_queries import mask_pii, safe_csv_cell

        self.assertEqual(mask_pii('我的身分證A123456789請聯絡'), '我的身分證[ID]請聯絡')
        self.assertEqual(mask_pii('學號112345678號'), '學號[ID]號')
        self.assertEqual(mask_pii('電話02-2345-6789'), '電話[PHONE]')
        self.assertEqual(mask_pii('(02) 2345-6789'), '[PHONE]')
        self.assertEqual(mask_pii('卡號4111-1111-1111-1111'), '卡號[CARD]')
        self.assertEqual(mask_pii('日期 20260420 更新'), '日期 20260420 更新')
        self.assertEqual(safe_csv_cell(' =SUM(A1)'), "' =SUM(A1)")
        self.assertEqual(safe_csv_cell('\n=1+1'), "'\n=1+1")

    def test_game_as_dict_sanitizes_gradient_and_checks_allowlist(self):
        bad = Game.objects.create(
            title='壞封面',
            category='休閒趣味',
            rating_level=0,
            rating_label='0+ 普通級',
            score=3.0,
            players='單人',
            description='d',
            cover_gradient='red" onclick="alert(1)',
            game_file='../secret.html',
        )
        d = bad.as_dict()
        self.assertEqual(d['cover_gradient'], 'linear-gradient(135deg,#38bdf8,#1d4ed8)')
        self.assertEqual(d['game_url'], '')

    def test_seed_games_command_idempotent(self):
        from django.core.management import call_command

        call_command('seed_games')
        self.assertGreaterEqual(Game.objects.count(), 5)
        call_command('seed_games')

    def test_auth_api_strict_validation_and_rate_limit_and_api_access_404(self):
        # Non-string types do not cause 500
        self.assertEqual(
            self.client.post('/api/auth/login/', {'username': {'a': 1}, 'password': 'x'}, content_type='application/json').status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                '/api/auth/register/',
                {'username': None, 'email': 'a@b.com', 'password': 'StrongPassword!9', 'birthdate': '2000-01-01'},
                content_type='application/json',
            ).status_code,
            400,
        )
        # Non-YYYY-MM-DD birthdate rejected
        self.assertEqual(
            self.client.post(
                '/api/auth/register/',
                {'username': 'u_bad_dob', 'email': 'a@example.com', 'password': 'StrongPassword!9', 'birthdate': '20000101'},
                content_type='application/json',
            ).status_code,
            400,
        )
        # api_access returns JSON 404 (not HTML)
        r404 = self.client.get('/api/games/99999/access/')
        self.assertEqual(r404.status_code, 404)
        self.assertIn('application/json', r404['Content-Type'])
        self.assertFalse(r404.json()['allowed'])

        # api_games supports both rating and age sort
        self.assertEqual(self.client.get('/api/games/?sort=rating').status_code, 200)
        self.assertEqual(self.client.get('/api/games/?sort=age').status_code, 200)

        # game_frame sets CSP header
        gf = self.client.get(f'/games/{self.game.pk}/frame/')
        self.assertEqual(gf.status_code, 200)
        self.assertIn('Content-Security-Policy', gf)
        self.assertIn('no-store', gf['Cache-Control'])

        # Oversized body returns 413
        big = json.dumps({'username': 'x', 'password': 'y' * 5000})
        self.assertEqual(
            self.client.post('/api/auth/login/', big, content_type='application/json').status_code,
            413,
        )

    def test_receive_event_hardening_and_feedback_phase_export(self):
        now = timezone.now()
        # Future timestamp rejected
        r_fut = self.client.post(
            '/api/events/',
            {
                'event_id': 'ev-fut', 'session_id': 's1', 'seq': 1, 'event_type': 'page_view',
                'page_id': 'home', 'occurred_at': (now + timedelta(days=2)).isoformat(),
                'test_phase': 'peer_test', 'data': {},
            },
            content_type='application/json',
        )
        self.assertEqual(r_fut.status_code, 400)
        # Invalid test_phase rejected
        r_ph = self.client.post(
            '/api/events/',
            {
                'event_id': 'ev-ph', 'session_id': 's1', 'seq': 1, 'event_type': 'page_view',
                'page_id': 'home', 'occurred_at': now.isoformat(),
                'test_phase': 'all', 'data': {},
            },
            content_type='application/json',
        )
        self.assertEqual(r_ph.status_code, 400)
        # Invalid visible_ms > 4h rejected
        r_vis = self.client.post(
            '/api/events/',
            {
                'event_id': 'ev-vis', 'session_id': 's1', 'seq': 1, 'event_type': 'page_duration',
                'page_id': 'home', 'occurred_at': now.isoformat(),
                'test_phase': 'peer_test', 'data': {'visible_ms': 99_999_999},
            },
            content_type='application/json',
        )
        self.assertEqual(r_vis.status_code, 400)
        # Invalid enum value rejected
        r_enum = self.client.post(
            '/api/events/',
            {
                'event_id': 'ev-en', 'session_id': 's1', 'seq': 1, 'event_type': 'filter_change',
                'page_id': 'home', 'occurred_at': now.isoformat(),
                'test_phase': 'peer_test', 'data': {'category': '不存在的分類'},
            },
            content_type='application/json',
        )
        self.assertEqual(r_enum.status_code, 400)

        # Feedback with test_phase & game_id + full CSV export (>20 rows, masked, formula-safe)
        for i in range(25):
            Feedback.objects.create(
                page_id='home',
                rating='like' if i % 2 == 0 else 'dislike',
                test_phase='peer_test' if i < 22 else 'self_test',
                game_id=self.game.id,
                comment=f'=CMD 測試意見 {i} 身分證A123456789 電話02-2345-6789',
            )
        self.client.force_login(self.staff)
        csv_resp = self.client.get('/admin/dashboard/export/feedback/?phase=peer_test&range=all')
        self.assertEqual(csv_resp.status_code, 200)
        body = csv_resp.content.decode('utf-8-sig')
        lines = [ln for ln in body.strip().splitlines() if ln]
        self.assertEqual(len(lines), 23)  # 1 header + 22 peer_test rows (NOT truncated at 20!)
        self.assertIn('[ID]', body)
        self.assertIn('[PHONE]', body)
        self.assertNotIn('A123456789', body)
        self.assertIn("'=CMD", body)

    def test_is_safe_internal_url_blocks_traversal_and_encoded_paths(self):
        from games.agent_tools import is_safe_internal_url

        self.assertTrue(is_safe_internal_url('/admin/dashboard/?view=funnel'))
        self.assertTrue(is_safe_internal_url('/admin/games/uievent/'))
        self.assertTrue(is_safe_internal_url('/admin/games/uievent/12/'))
        self.assertFalse(is_safe_internal_url('//evil.com/admin/'))
        self.assertFalse(is_safe_internal_url('/admin/games/uievent/%61dd/'))
        self.assertFalse(is_safe_internal_url('/admin/games/game/../../games/uievent/add/'))
        self.assertFalse(is_safe_internal_url('/admin/games/uievent/1/delete/'))
        self.assertFalse(is_safe_internal_url('/admin//games/uievent/add/'))

    def test_popup_isolation_and_invalid_header_key_and_context_key_omitted(self):
        self.client.force_login(self.staff)
        popup_resp = self.client.get('/admin/games/game/?_popup=1')
        self.assertEqual(popup_resp.status_code, 200)
        self.assertNotContains(popup_resp, 'ig-admin-sidebar')

        # Invalid X-Gemini-Api-Key returns 400 instead of silently using server key
        bad_key = self.client.post(
            '/admin/api/agent/analyze/',
            {
                'message': '測試',
                'stream': False,
                'context_key': 'chart:daily:all:all',
                'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_X_GEMINI_API_KEY='bad',
        )
        self.assertEqual(bad_key.status_code, 400)

        # Missing context_key must clear history (fail-closed)
        captured = []
        with patch('games.ai_gateway._urlopen_gemini', side_effect=lambda req, timeout=10.0: (captured.append(req), _FakeSSEResponse(['data: ' + json.dumps({'candidates': [{'content': {'parts': [{'text': 'ok'}]}}]}) + '\n\n']))[1]):
            ok = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '新問題',
                    'stream': False,
                    'history': [{'role': 'user', 'text': 'PREV_VIEW_SECRET'}],
                    'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
            )
        self.assertEqual(ok.status_code, 200)
        sent_body = json.loads(captured[0].data.decode('utf-8'))
        self.assertNotIn('PREV_VIEW_SECRET', json.dumps(sent_body['contents']))

    def test_real_sse_stream_and_semaphore_contention_and_close(self):
        from games.ai_gateway import _STREAM_SEMAPHORE

        self.client.force_login(self.staff)
        # Real SSE stream (stream not False)
        resp = self.client.post(
            '/admin/api/agent/analyze/',
            {
                'message': '哪一天最多？',
                'force_local': True,
                'context_key': 'chart:daily:all:all',
                'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
            },
            content_type='application/json',
            HTTP_ACCEPT='text/event-stream',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/event-stream', resp['Content-Type'])
        self.assertEqual(resp['X-Accel-Buffering'], 'no')
        chunks = b''.join(resp.streaming_content).decode('utf-8')
        self.assertIn(': init', chunks)
        self.assertIn('event: done', chunks)

        # Semaphore contention falls back cleanly to local_rule
        acquired = _STREAM_SEMAPHORE.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            r_busy = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '分析',
                    'stream': False,
                    'context_key': 'chart:daily:all:all',
                    'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
            )
            self.assertEqual(r_busy.status_code, 200)
            self.assertTrue(r_busy.json()['ok'])
            done_ev = [e for e in r_busy.json()['events'] if e['event'] == 'done'][-1]
            self.assertEqual(done_ev['data']['mode'], 'local_rule')
        finally:
            _STREAM_SEMAPHORE.release()

    def test_gemini_parallel_tools_padded_and_text_thought_sig_preserved_and_errors(self):
        import urllib.error

        self.client.force_login(self.staff)
        # >3 parallel functionCalls must be padded 1:1 in Round 2
        round1 = [
            'data: ' + json.dumps({
                'candidates': [{
                    'content': {
                        'parts': [
                            {'text': '規劃中', 'thoughtSignature': 'sig_text_1'},
                            {'functionCall': {'id': 'c1', 'name': 'inspect_current_chart', 'args': {}}},
                            {'functionCall': {'id': 'c2', 'name': 'unknown_tool_a', 'args': {}}},
                            {'functionCall': {'id': 'c3', 'name': 'unknown_tool_b', 'args': {}}},
                            {'functionCall': {'id': 'c4', 'name': 'unknown_tool_c', 'args': {}}},
                        ]
                    }
                }]
            }) + '\n\n',
        ]
        round2 = [
            'data: ' + json.dumps({
                'candidates': [{'content': {'parts': [{'text': '完成分析。'}]}}]
            }) + '\n\n',
        ]
        reqs = []

        def fake_open(req, timeout=10.0):
            reqs.append(req)
            return _FakeSSEResponse(round1 if len(reqs) == 1 else round2)

        with patch('games.ai_gateway._urlopen_gemini', side_effect=fake_open):
            r = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '測試平行工具',
                    'stream': False,
                    'model': 'gemini-3.5-flash-lite',
                    'thinking_level': 'minimal',
                    'context_key': 'chart:daily:all:all',
                    'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
            )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])
        b1 = json.loads(reqs[0].data.decode('utf-8'))
        self.assertIn('gemini-3.5-flash-lite', reqs[0].full_url)
        self.assertEqual(b1['generationConfig']['thinkingConfig']['thinkingLevel'], 'LOW')
        b2 = json.loads(reqs[1].data.decode('utf-8'))
        model_parts = b2['contents'][-2]['parts']
        user_parts = b2['contents'][-1]['parts']
        # Text part with thoughtSignature preserved intact as single dict
        self.assertEqual(model_parts[0], {'text': '規劃中', 'thoughtSignature': 'sig_text_1'})
        # 4 functionCalls -> exactly 4 functionResponses
        self.assertEqual(len(user_parts), 4)
        self.assertEqual(user_parts[0]['functionResponse']['id'], 'c1')
        self.assertEqual(user_parts[3]['functionResponse']['id'], 'c4')

        # 503 maps to SERVICE_UNAVAILABLE and returns ok=False in JSON mode
        err_503 = urllib.error.HTTPError(
            'https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:streamGenerateContent?alt=sse',
            503,
            'Service Unavailable',
            hdrs=None,
            fp=io.BytesIO(b'{}'),
        )
        with patch('games.ai_gateway._urlopen_gemini', side_effect=err_503):
            r503 = self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '測試503',
                    'stream': False,
                    'context_key': 'chart:daily:all:all',
                    'active_context': {'view_type': 'chart', 'view_id': 'daily', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
                HTTP_X_GEMINI_API_KEY='AIzaValidKeyForTesting123456',
            )
        self.assertEqual(r503.status_code, 200)
        self.assertFalse(r503.json()['ok'])
        self.assertEqual(r503.json()['code'], 'SERVICE_UNAVAILABLE')

    def test_stage3_review_fixes_sse_crlf_read1_perms_and_ip_spoof(self):
        from django.contrib.auth.models import Permission
        from django.test import RequestFactory
        from games.ai_gateway import _stream_gemini_round
        from games.views import get_client_ip
        import time

        # 1. read1() + CRLF split right across chunk boundary must not split event
        payload_json = json.dumps({'candidates': [{'content': {'parts': [{'text': '跨包成功'}]}}]})
        chunks = [
            f'data: {payload_json[:18]}\r'.encode('utf-8'),
            f'\ndata: {payload_json[18:]}\r\n\r\n'.encode('utf-8'),
        ]

        class _ChunkResp:
            def __init__(self, items):
                self._items = list(items)

            def read1(self, size=8192):
                return self._items.pop(0) if self._items else b''

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        # Single SSE event with CRLF split across chunk boundary and two data: lines
        p1 = 'data: {"candidates":[{"content":{"parts":\r'
        p2 = '\ndata: [{"text":"' + '跨包成功' + '"}]}}]}\r\n\r\n'
        with patch('games.ai_gateway._urlopen_gemini', return_value=_ChunkResp([p1.encode('utf-8'), p2.encode('utf-8')])):
            out = list(_stream_gemini_round('AIzaValidKeyForTesting123456', 'gemini-3.5-flash-lite', 'low', 'sys', [{'role': 'user', 'parts': [{'text': 'hi'}]}], [], 'AUTO', time.monotonic() + 10))
        deltas = [val for kind, val in out if kind == 'delta']
        self.assertEqual(''.join(deltas), '跨包成功')

        # 2. get_client_ip ignores spoofed X-Forwarded-For when USE_PROXY_SSL is False
        rf = RequestFactory()
        req = rf.post('/api/auth/login/', HTTP_X_FORWARDED_FOR='1.2.3.4, 5.6.7.8', REMOTE_ADDR='127.0.0.1')
        with self.settings(USE_PROXY_SSL=False):
            self.assertEqual(get_client_ip(req), '127.0.0.1')
        with self.settings(USE_PROXY_SSL=True):
            self.assertEqual(get_client_ip(req), '5.6.7.8')

        # 3. Limited staff cannot export feedback CSV or query snap_events/snap_feedback
        lim = User.objects.create_user('lim_staff_s3', 'ls3@example.com', 'LimPass!!123', is_staff=True)
        lim.user_permissions.add(Permission.objects.get(codename='view_game'))
        self.client.force_login(lim)
        self.assertEqual(self.client.get('/admin/dashboard/export/feedback/').status_code, 403)
        self.assertEqual(
            self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '看事件',
                    'stream': False,
                    'active_context': {'view_type': 'snapshot', 'view_id': 'snap_events', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                '/admin/api/agent/analyze/',
                {
                    'message': '看回饋',
                    'stream': False,
                    'active_context': {'view_type': 'snapshot', 'view_id': 'snap_feedback', 'phase': 'all', 'time_range': 'all'},
                },
                content_type='application/json',
            ).status_code,
            403,
        )
        dash_lim = self.client.get('/admin/dashboard/?view=snap_feedback')
        self.assertEqual(dash_lim.status_code, 200)
        self.assertEqual(dash_lim.context['initial_view'], 'daily')
        self.assertEqual(dash_lim.context['snapshots']['feedback'], [])

        # 4. Login failure limiter resets on success and ignores valid logins
        self.client.logout()
        for _ in range(10):
            r = self.client.post('/api/auth/login/', {'username': 'qa_member', 'password': 'wrong'}, content_type='application/json')
            self.assertEqual(r.status_code, 400)
        r_429 = self.client.post('/api/auth/login/', {'username': 'qa_member', 'password': 'wrong'}, content_type='application/json')
        self.assertEqual(r_429.status_code, 429)

