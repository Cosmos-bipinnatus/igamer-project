from datetime import date
import ipaddress
import json
import re

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DataError, IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .constants import ALLOWED_GAME_FILES
from .models import Game, Profile

_USERNAME_VALIDATOR = UnicodeUsernameValidator()
_ISO_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_GAME_FRAME_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'self'"
)


def viewer(request):
    if not request.user.is_authenticated:
        return None
    profile = Profile.objects.filter(user=request.user).first()
    return {
        'username': request.user.username,
        'age': profile.age if profile else 0,
        'is_staff': bool(request.user.is_staff),
    }


def get_client_ip(request):
    """Return validated client IP; only trust X-Forwarded-For when behind a configured proxy."""
    if getattr(settings, 'USE_PROXY_SSL', False):
        forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
        if forwarded:
            parts = [p.strip() for p in forwarded.split(',') if p.strip()]
            if parts:
                # Take rightmost entry appended by the trusted reverse proxy
                candidate = parts[-1]
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    pass
    remote = (request.META.get('REMOTE_ADDR') or 'unknown').strip()
    try:
        return str(ipaddress.ip_address(remote))
    except ValueError:
        return 'unknown'


def is_rate_limited(bucket_key, limit, window_sec=60):
    """Lightweight cache-backed fixed-window rate limiter."""
    try:
        added = cache.add(bucket_key, 1, timeout=window_sec)
        if added:
            return False
        count = cache.incr(bucket_key)
        return count > limit
    except ValueError:
        cache.set(bucket_key, 1, timeout=window_sec)
        return False


def is_rate_limit_exceeded(bucket_key, limit):
    """Check counter without incrementing (used for failed-attempt-only limiters)."""
    try:
        return (cache.get(bucket_key) or 0) >= limit
    except Exception:
        return False


def record_rate_limit_hit(bucket_key, window_sec=60):
    try:
        if not cache.add(bucket_key, 1, timeout=window_sec):
            cache.incr(bucket_key)
    except ValueError:
        cache.set(bucket_key, 1, timeout=window_sec)


def reset_rate_limit(bucket_key):
    try:
        cache.delete(bucket_key)
    except Exception:
        pass


@ensure_csrf_cookie
def shell(request, page='home', game_id=0, viewer_data=None, use_cached_viewer=False):
    current_viewer = viewer_data if use_cached_viewer else viewer(request)
    track_phase = 'self_test' if (request.user.is_authenticated and request.user.is_staff) else 'live'
    return render(request, 'index.html', {
        'games_data': [g.as_dict() for g in Game.objects.all().order_by('-score', 'id')],
        'viewer_data': current_viewer,
        'page': page,
        'game_id': game_id,
        'track_phase': track_phase,
    })


@require_GET
def home(request):
    return shell(request)


@require_GET
def detail(request, pk):
    get_object_or_404(Game, pk=pk)
    return shell(request, 'detail', pk)


def allowed(request, game, current_viewer=None, viewer_provided=False):
    if game.rating_level < 12:
        return True, ''
    current = current_viewer if viewer_provided else viewer(request)
    if current is None:
        return False, '此遊戲需先註冊並登入符合年齡的會員。'
    if current['age'] < game.rating_level:
        return False, f'會員登記年齡未達 {game.rating_level} 歲，無法進入。'
    return True, ''


@require_GET
@never_cache
def play(request, pk):
    game = get_object_or_404(Game, pk=pk)
    current_viewer = viewer(request)
    granted, message = allowed(request, game, current_viewer=current_viewer, viewer_provided=True)
    if not granted:
        return HttpResponseForbidden(f'無法遊玩：{message}　請返回首頁。')
    return shell(request, 'play', pk, viewer_data=current_viewer, use_cached_viewer=True)


@require_GET
@never_cache
@xframe_options_sameorigin
def game_frame(request, pk):
    game = get_object_or_404(Game, pk=pk)
    granted, message = allowed(request, game)
    if not granted:
        return HttpResponseForbidden(message)
    # 只開放專案內白名單遊戲，避免由資料庫路徑讀取其他檔案。
    if game.game_file not in ALLOWED_GAME_FILES:
        return HttpResponse('尚未提供可遊玩檔案', status=404)
    file = settings.BASE_DIR / 'games_assets' / game.game_file
    if not file.is_file():
        return HttpResponse('找不到遊戲檔案', status=404)
    resp = HttpResponse(file.read_text(encoding='utf8'), content_type='text/html; charset=utf-8')
    resp['Content-Security-Policy'] = _GAME_FRAME_CSP
    return resp


@require_GET
def api_games(request):
    games = Game.objects.all()
    if q := request.GET.get('q', '').strip():
        games = games.filter(Q(title__icontains=q) | Q(en_title__icontains=q) | Q(tags__icontains=q))
    if c := request.GET.get('category', '').strip():
        if c != '全部':
            games = games.filter(category=c)
    if request.GET.get('sort') in ('rating', 'age'):
        games = games.order_by('rating_level', '-score', 'id')
    else:
        games = games.order_by('-score', 'id')
    return JsonResponse({'games': [g.as_dict() for g in games]})


@require_GET
@never_cache
def api_access(request, pk):
    game = Game.objects.filter(pk=pk).first()
    if game is None:
        return JsonResponse({'allowed': False, 'error': '找不到指定遊戲'}, status=404)
    granted, message = allowed(request, game)
    return JsonResponse({'allowed': granted, 'error': message}, status=200 if granted else 403)


def parse_json_or_error(request, max_bytes=16_384, error_payload=None, require_dict=False):
    body = request.body or b''
    if len(body) > max_bytes:
        payload = error_payload(False, '請求內容超過大小上限') if error_payload else {'error': '請求內容超過大小上限'}
        return None, JsonResponse(payload, status=413)
    try:
        parsed = json.loads(body.decode('utf8'))
    except (UnicodeError, ValueError):
        payload = error_payload(False, '資料格式錯誤') if error_payload else {'error': '資料格式錯誤'}
        return None, JsonResponse(payload, status=400)
    if require_dict and not isinstance(parsed, dict):
        payload = error_payload(False, '請求主體必須為 JSON 物件') if error_payload else {'error': '請求主體必須為 JSON 物件'}
        return None, JsonResponse(payload, status=400)
    return parsed, None


@require_POST
def api_register(request):
    ip = get_client_ip(request)
    if is_rate_limited(f'rl:reg:ip:{ip}', limit=15, window_sec=60):
        return JsonResponse({'error': '操作過於頻繁，請稍後再試'}, status=429)
    data, err = parse_json_or_error(request, max_bytes=8192)
    if err is not None:
        return err
    if not isinstance(data, dict):
        return JsonResponse({'error': '資料格式錯誤'}, status=400)
    raw_username = data.get('username')
    raw_email = data.get('email')
    raw_password = data.get('password')
    raw_birthdate = data.get('birthdate')
    if not all(isinstance(v, str) for v in (raw_username, raw_email, raw_password, raw_birthdate)):
        return JsonResponse({'error': '請填寫有效的帳號、Email、密碼與出生年月日'}, status=400)
    username = raw_username.strip()
    email = raw_email.strip()
    password = raw_password
    birthdate = raw_birthdate.strip()
    if not username or not email or not birthdate or not password:
        return JsonResponse({'error': '請填寫帳號、Email、密碼與出生年月日'}, status=400)
    if len(username) > 150 or len(email) > 254:
        return JsonResponse({'error': '帳號或 Email 長度超出上限'}, status=400)
    if len(password) > 128:
        return JsonResponse({'error': '密碼長度不可超過 128 字元'}, status=400)
    try:
        _USERNAME_VALIDATOR(username)
    except ValidationError as e:
        return JsonResponse({'error': '；'.join(e.messages)}, status=400)
    if not _ISO_DATE_RE.fullmatch(birthdate):
        return JsonResponse({'error': '出生日期格式須為 YYYY-MM-DD'}, status=400)
    try:
        dob = date.fromisoformat(birthdate)
        if dob > timezone.localdate() or dob.year < 1900:
            return JsonResponse({'error': '出生日期不合理'}, status=400)
    except ValueError:
        return JsonResponse({'error': '出生日期格式錯誤'}, status=400)
    try:
        validate_email(email)
    except ValidationError:
        return JsonResponse({'error': 'Email 格式不正確'}, status=400)
    try:
        validate_password(password, user=User(username=username, email=email))
    except ValidationError as e:
        return JsonResponse({'error': '；'.join(e.messages)}, status=400)
    if User.objects.filter(username=username).exists():
        return JsonResponse({'error': '帳號已被使用'}, status=400)
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=username, email=email, password=password)
            Profile.objects.create(user=user, birthdate=dob)
    except (IntegrityError, DataError, ValueError):
        return JsonResponse({'error': '帳號建立失敗，請換一組帳號'}, status=400)
    login(request, user)
    return JsonResponse({'user': viewer(request)})


@require_POST
def api_login(request):
    ip = get_client_ip(request)
    ip_fail_key = f'rl:login:fail:ip:{ip}'
    if is_rate_limit_exceeded(ip_fail_key, limit=30):
        return JsonResponse({'error': '登入失敗次數過多，請稍後再試'}, status=429)
    data, err = parse_json_or_error(request, max_bytes=4096)
    if err is not None:
        return err
    if not isinstance(data, dict):
        return JsonResponse({'error': '資料格式錯誤'}, status=400)
    username = data.get('username')
    password = data.get('password')
    if not isinstance(username, str) or not isinstance(password, str):
        return JsonResponse({'error': '帳號或密碼格式錯誤'}, status=400)
    username = username.strip()
    if not username or not password or len(username) > 150 or len(password) > 128:
        return JsonResponse({'error': '帳號或密碼錯誤'}, status=400)
    pair_fail_key = f'rl:login:fail:{ip}:{username.lower()}'
    if is_rate_limit_exceeded(pair_fail_key, limit=10):
        return JsonResponse({'error': '此帳號登入嘗試過於頻繁，請稍後再試'}, status=429)
    user = authenticate(request, username=username, password=password)
    if user is None:
        record_rate_limit_hit(ip_fail_key, window_sec=60)
        record_rate_limit_hit(pair_fail_key, window_sec=60)
        return JsonResponse({'error': '帳號或密碼錯誤'}, status=400)
    reset_rate_limit(pair_fail_key)
    login(request, user)
    return JsonResponse({'user': viewer(request)})


@require_POST
def api_logout(request):
    logout(request)
    return JsonResponse({'ok': True})
