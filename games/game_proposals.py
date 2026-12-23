from datetime import timedelta
import hashlib
import json
from typing import Any

from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .agent_policy import parse_bounded_int
from .constants import (
    ALLOWED_GAME_FILES,
    CONTROLS_LABELS,
    GAME_CATEGORIES,
    GRADIENT_RE,
    RATING_PRESETS,
)
from .models import AdminActionProposal, Game

PROPOSAL_TTL_MINUTES = 5
ALLOWED_AI_MODES = frozenset({'gemini', 'local_rule'})

PROPOSABLE_GAME_FIELDS = {
    'title': '遊戲名稱',
    'en_title': '英文名稱',
    'category': '分類',
    'players': '遊玩模式',
    'tags': '標籤',
    'description': '內容介紹',
    'controls_type': '控制方式',
    'cover_gradient': '封面漸層',
    'rating_level': '年齡下限',
    'rating_label': '分級標籤',
    'rating_desc': '分級說明',
    'game_file': '沙盒遊戲檔案',
}

_SINGLE_LINE_FIELDS = frozenset({
    'title',
    'en_title',
    'category',
    'players',
    'tags',
    'controls_type',
    'cover_gradient',
    'rating_label',
    'game_file',
})

ELEVATED_RISK_FIELDS = frozenset({'rating_level', 'rating_label', 'rating_desc', 'game_file'})

_SNAPSHOT_FIELDS = (
    'id',
    'title',
    'en_title',
    'category',
    'rating_level',
    'rating_label',
    'rating_desc',
    'score',
    'players',
    'tags',
    'description',
    'controls_type',
    'cover_gradient',
    'game_file',
)


class _ProposalRaceConflict(Exception):
    """Internal rollback signal when concurrent commit/reject wins the status lock."""


def serialize_game_snapshot(game: Game) -> dict[str, Any]:
    snap: dict[str, Any] = {}
    for fname in _SNAPSHOT_FIELDS:
        val = getattr(game, fname)
        if fname == 'score':
            snap[fname] = str(val)
        else:
            snap[fname] = val
    return snap


def compute_game_state_hash(game: Game) -> str:
    canonical = json.dumps(serialize_game_snapshot(game), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _validate_and_normalize_changes(
    game: Game,
    raw_changes: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str], str]:
    """Validate candidate field updates against allowlist and model rules without saving."""
    if not isinstance(raw_changes, dict) or not raw_changes:
        raise ValueError('請提供至少一個欲修改的遊戲欄位。')

    unknown = [k for k in raw_changes if k not in PROPOSABLE_GAME_FIELDS]
    if unknown:
        raise ValueError(f"不允許由 AI 提議修改以下欄位：{', '.join(unknown)}。")

    normalized: dict[str, Any] = {}
    for field_name, raw_val in raw_changes.items():
        if field_name == 'rating_level':
            lvl, err_kind = parse_bounded_int(raw_val, min_val=0, max_val=99)
            if err_kind or lvl not in RATING_PRESETS:
                allowed = ', '.join(str(k) for k in sorted(RATING_PRESETS))
                raise ValueError(f'年齡下限必須為整數分級（{allowed}）。')
            normalized['rating_level'] = lvl
            continue

        if raw_val is None:
            raw_val = ''
        if not isinstance(raw_val, str):
            raise ValueError(f'欄位「{PROPOSABLE_GAME_FIELDS[field_name]}」必須為文字格式。')
        if '\x00' in raw_val:
            raise ValueError(f'欄位「{PROPOSABLE_GAME_FIELDS[field_name]}」不可包含空字元（NUL）。')
        if field_name in _SINGLE_LINE_FIELDS and ('\r' in raw_val or '\n' in raw_val):
            raise ValueError(f'欄位「{PROPOSABLE_GAME_FIELDS[field_name]}」不可包含換行字元。')
        val = raw_val.strip()

        if field_name == 'title':
            if not 1 <= len(val) <= 120:
                raise ValueError('遊戲名稱須為 1～120 字。')
            if val != game.title and Game.objects.exclude(pk=game.pk).filter(title=val).exists():
                raise ValueError(f'遊戲名稱「{val}」已被其他遊戲使用。')
        elif field_name == 'en_title':
            if len(val) > 120:
                raise ValueError('英文名稱不可超過 120 字。')
        elif field_name == 'category':
            if val not in GAME_CATEGORIES:
                raise ValueError(f"分類僅允許：{', '.join(GAME_CATEGORIES)}。")
        elif field_name == 'players':
            if not 1 <= len(val) <= 120:
                raise ValueError('遊玩模式須為 1～120 字。')
        elif field_name == 'tags':
            if len(val) > 255:
                raise ValueError('標籤不可超過 255 字。')
        elif field_name == 'description':
            if not 1 <= len(val) <= 2000:
                raise ValueError('內容介紹須為 1～2000 字。')
        elif field_name == 'controls_type':
            if val not in CONTROLS_LABELS:
                raise ValueError(f"控制方式僅允許：{', '.join(CONTROLS_LABELS.keys())}。")
        elif field_name == 'cover_gradient':
            if len(val) > 200 or 'url(' in val.lower() or not GRADIENT_RE.match(val):
                raise ValueError('封面漸層僅允許安全 CSS linear-gradient/radial-gradient（#HEX 色碼，不可含 url()）。')
        elif field_name == 'rating_label':
            if not 1 <= len(val) <= 60:
                raise ValueError('分級標籤須為 1～60 字。')
        elif field_name == 'rating_desc':
            if len(val) > 1000:
                raise ValueError('分級說明不可超過 1000 字。')
        elif field_name == 'game_file':
            if val:
                if val not in ALLOWED_GAME_FILES:
                    raise ValueError(f'「{val}」不在 catalog.json 安全白名單中，無法掛載。')
                asset_path = settings.BASE_DIR / 'games_assets' / val
                if not asset_path.is_file():
                    raise ValueError(f'找不到對應沙盒檔案：{val}。')
                if Game.objects.exclude(pk=game.pk).filter(game_file=val).exists():
                    raise ValueError(f'沙盒檔案「{val}」已被其他遊戲佔用，不可重複掛載。')

        normalized[field_name] = val

    # Auto-sync rating_label & rating_desc when rating_level changes and caller omitted them
    if 'rating_level' in normalized and normalized['rating_level'] != game.rating_level:
        preset_label, preset_desc = RATING_PRESETS[normalized['rating_level']]
        if 'rating_label' not in normalized:
            normalized['rating_label'] = preset_label
        if 'rating_desc' not in normalized:
            normalized['rating_desc'] = preset_desc

    # Keep only fields that actually differ from the current DB state
    effective_changes: dict[str, Any] = {}
    for fname, new_val in normalized.items():
        if getattr(game, fname) != new_val:
            effective_changes[fname] = new_val

    if not effective_changes:
        return {}, [], [], 'standard'

    # Validate rating_level / rating_label prefix whenever either is touched
    effective_level = effective_changes.get('rating_level', game.rating_level)
    effective_label = effective_changes.get('rating_label', game.rating_label)
    if 'rating_level' in effective_changes or 'rating_label' in effective_changes:
        if not (effective_label or '').strip().startswith(f'{effective_level}+'):
            raise ValueError(f'分級標籤須以「{effective_level}+」開頭，以與年齡下限保持一致。')

    # Dry-run on an unsaved in-memory clone; exclude untouched legacy fields if pre-existing DB row had legacy data
    candidate = Game(**{f.name: getattr(game, f.name) for f in Game._meta.concrete_fields})
    candidate._state.adding = False
    candidate._state.db = game._state.db
    for fname, new_val in effective_changes.items():
        setattr(candidate, fname, new_val)

    exclude_untouched: list[str] = []
    if 'cover_gradient' not in effective_changes and not GRADIENT_RE.match((game.cover_gradient or '').strip()):
        exclude_untouched.append('cover_gradient')
    if 'game_file' not in effective_changes and game.game_file and game.game_file not in ALLOWED_GAME_FILES:
        exclude_untouched.append('game_file')
    if 'rating_level' not in effective_changes and 'rating_label' not in effective_changes:
        if game.rating_level not in RATING_PRESETS or not (game.rating_label or '').startswith(f'{game.rating_level}+'):
            exclude_untouched.extend(['rating_level', 'rating_label'])

    try:
        candidate.clean_fields(exclude=exclude_untouched)
        if not exclude_untouched:
            candidate.clean()
        candidate.validate_unique(exclude=exclude_untouched)
    except ValidationError as exc:
        msgs = []
        if hasattr(exc, 'message_dict'):
            for _, field_msgs in exc.message_dict.items():
                msgs.extend(field_msgs)
        else:
            msgs.extend(exc.messages)
        raise ValueError('；'.join(msgs)) from exc

    diffs: list[dict[str, Any]] = []
    warnings: list[str] = []
    is_elevated = False

    for fname, new_val in effective_changes.items():
        old_val = getattr(game, fname)
        field_elevated = fname in ELEVATED_RISK_FIELDS
        if field_elevated:
            is_elevated = True
        diffs.append({
            'field': fname,
            'label': PROPOSABLE_GAME_FIELDS[fname],
            'before': '(空白／僅預覽)' if fname == 'game_file' and not old_val else str(old_val),
            'after': '(空白／僅預覽)' if fname == 'game_file' and not new_val else str(new_val),
            'is_elevated': field_elevated,
        })

    if 'rating_level' in effective_changes:
        old_lvl = game.rating_level
        new_lvl = effective_changes['rating_level']
        if new_lvl >= 12 and old_lvl < 12:
            warnings.append(f'高風險變更：年齡分級由 {old_lvl}+ 調升為 {new_lvl}+，將啟用三層年齡強制攔截（訪客與未達齡會員將無法進入遊玩）。')
        elif new_lvl < 12 and old_lvl >= 12:
            warnings.append(f'高風險變更：年齡分級由 {old_lvl}+ 調降為 {new_lvl}+，將解除 12+/18+ 登入與年齡攔截，請謹慎確認分級合規性。')
        else:
            warnings.append(f'年齡分級將由 {old_lvl}+ 變更為 {new_lvl}+，請確認分級標籤與說明一致。')

    if 'game_file' in effective_changes:
        old_gf = game.game_file
        new_gf = effective_changes['game_file']
        if not new_gf and old_gf:
            warnings.append(f'上下架影響：將卸載「{old_gf}」並切換為僅預覽展示模式，前台玩家將無法開啟遊戲 iframe。')
        elif new_gf and not old_gf:
            warnings.append(f'上下架影響：將掛載白名單沙盒檔案「{new_gf}」，前台將開放玩家直接遊玩。')
        else:
            warnings.append(f'上下架影響：沙盒檔案將由「{old_gf}」切換為「{new_gf}」。')

    risk_level = 'elevated' if is_elevated else 'standard'
    return effective_changes, diffs, warnings, risk_level


def create_game_update_proposal(
    user,
    game_id: Any,
    changes: dict[str, Any],
    reason: str = '',
    ai_mode: str = 'gemini',
) -> tuple[AdminActionProposal | None, dict[str, Any]]:
    """Dry-run validate and persist a pending AdminActionProposal (never mutates Game)."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        raise PermissionError('需要管理員權限。')
    if not user.has_perm('games.change_game'):
        raise PermissionError('缺少遊戲編輯權限（games.change_game），無法建立變更提案。')

    gid, err_kind = parse_bounded_int(game_id)
    if err_kind or gid is None:
        raise ValueError('目標遊戲編號無效。')

    game = Game.objects.filter(pk=gid).first()
    if game is None:
        raise ValueError(f'找不到編號 #{gid} 的遊戲。')

    raw_reason = '' if reason is None else str(reason)
    if '\x00' in raw_reason:
        raise ValueError('變更理由不可包含空字元（NUL）。')
    clean_reason = ' '.join(raw_reason.split())[:300] or '依管理員指令產生的受控遊戲欄位變更提案'
    safe_ai_mode = ai_mode if ai_mode in ALLOWED_AI_MODES else 'local_rule'

    effective_changes, diffs, warnings, risk_level = _validate_and_normalize_changes(game, changes)
    if not effective_changes:
        return None, {
            'no_op': True,
            'game_id': game.pk,
            'game_title': game.title,
            'message': f'遊戲「{game.title}」的目標欄位值已與目前資料庫設定相同，無須建立變更提案。',
        }

    before_snap = serialize_game_snapshot(game)
    after_snap = dict(before_snap)
    for k, v in effective_changes.items():
        after_snap[k] = v

    now = timezone.now()
    expires_at = now + timedelta(minutes=PROPOSAL_TTL_MINUTES)

    proposal = AdminActionProposal.objects.create(
        game=game,
        game_title_snapshot=game.title,
        proposed_by=user,
        status='pending',
        proposed_changes=effective_changes,
        before_snapshot=before_snap,
        after_snapshot=after_snap,
        base_hash=compute_game_state_hash(game),
        risk_level=risk_level,
        reason=clean_reason,
        ai_mode=safe_ai_mode,
        expires_at=expires_at,
    )

    card = {
        'kind': 'proposal_confirm',
        'proposal_id': proposal.pk,
        'status': proposal.status,
        'game_id': game.pk,
        'game_title': game.title,
        'risk_level': risk_level,
        'reason': clean_reason,
        'ttl_minutes': PROPOSAL_TTL_MINUTES,
        'expires_at': timezone.localtime(expires_at).strftime('%H:%M:%S'),
        'warnings': warnings,
        'diffs': diffs,
    }
    return proposal, card


def commit_game_proposal(user, proposal_id: Any) -> tuple[int, dict[str, Any]]:
    """Human-confirmed atomic commit with re-auth, TTL, OCC hash, cross-game lock, and dual audit."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        return 403, {'ok': False, 'error': '需要管理員權限'}

    pid, err_kind = parse_bounded_int(proposal_id)
    if err_kind or pid is None:
        return 404, {'ok': False, 'error': '找不到該變更提案'}

    try:
        with transaction.atomic():
            proposal = AdminActionProposal.objects.select_for_update().filter(pk=pid).first()
            if proposal is None:
                return 404, {'ok': False, 'error': '找不到該變更提案'}

            if proposal.proposed_by_id != user.pk:
                return 403, {'ok': False, 'error': '僅原提案管理員本人可確認套用此變更'}

            if not user.has_perm('games.change_game'):
                return 403, {'ok': False, 'error': '您的帳號目前缺少遊戲編輯權限（games.change_game）'}

            if proposal.status != 'pending':
                return 409, {
                    'ok': False,
                    'status': proposal.status,
                    'error': f'此提案已不可套用（目前狀態：{proposal.get_status_display()}）。',
                }

            now = timezone.now()
            if now > proposal.expires_at:
                AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                    status='expired',
                    resolved_at=now,
                    audit_note='超過 5 分鐘確認時限自動失效',
                )
                return 410, {
                    'ok': False,
                    'status': 'expired',
                    'error': '變更提案已超過 5 分鐘有效期限，請重新向 AI 產生提案。',
                }

            # Lock Game rows in PK order on PostgreSQL to serialize cross-game title/game_file checks
            list(Game.objects.select_for_update().order_by('pk').values_list('pk', flat=True))
            game = Game.objects.filter(pk=proposal.game_id).first()
            if game is None:
                AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                    status='conflict',
                    resolved_at=now,
                    audit_note='套用前目標遊戲已被刪除',
                )
                return 404, {'ok': False, 'status': 'conflict', 'error': '目標遊戲已不存在，提案已標記失效。'}

            if compute_game_state_hash(game) != proposal.base_hash:
                AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                    status='conflict',
                    resolved_at=now,
                    audit_note='樂觀鎖檢查失敗：遊戲資料在確認前已被其他操作修改',
                )
                return 409, {
                    'ok': False,
                    'status': 'conflict',
                    'error': '偵測到該遊戲在確認期間已被修改，為避免覆蓋資料已中止套用，請重新檢視後再提案。',
                }

            try:
                effective_changes, _, _, _ = _validate_and_normalize_changes(game, proposal.proposed_changes)
            except ValueError as exc:
                AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                    status='conflict',
                    resolved_at=now,
                    audit_note=f'二次校驗失敗：{exc}'[:300],
                )
                return 400, {'ok': False, 'status': 'conflict', 'error': f'二次校驗未通過：{exc}'}

            if not effective_changes:
                updated = AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                    status='committed',
                    resolved_at=now,
                    after_snapshot=serialize_game_snapshot(game),
                    audit_note='目標欄位已與資料庫一致',
                )
                if updated != 1:
                    raise _ProposalRaceConflict()
                return 200, {
                    'ok': True,
                    'proposal_id': proposal.pk,
                    'status': 'committed',
                    'game_id': game.pk,
                    'updated_fields': [],
                    'message': '目標資料已一致，無須寫入。',
                }

            for fname, new_val in effective_changes.items():
                setattr(game, fname, new_val)
            try:
                game.save(update_fields=list(effective_changes.keys()))
            except (ValidationError, IntegrityError) as exc:
                raise _ProposalRaceConflict(str(exc)) from exc

            after_snap = serialize_game_snapshot(game)
            updated = AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                status='committed',
                resolved_at=now,
                after_snapshot=after_snap,
                audit_note='管理員人工確認套用成功',
            )
            if updated != 1:
                raise _ProposalRaceConflict()

            changed_labels = [PROPOSABLE_GAME_FIELDS[k] for k in effective_changes]
            LogEntry.objects.create(
                user_id=user.pk,
                content_type_id=ContentType.objects.get_for_model(Game).pk,
                object_id=str(game.pk),
                object_repr=str(game)[:200],
                action_flag=CHANGE,
                change_message=f"經由 AI 提案 #{proposal.pk} 確認修改：{'、'.join(changed_labels)}。",
            )
    except _ProposalRaceConflict:
        return 409, {
            'ok': False,
            'status': 'conflict',
            'error': '偵測到同時套用或狀態衝突，已安全中止寫入，請重新整理後確認。',
        }

    return 200, {
        'ok': True,
        'proposal_id': pid,
        'status': 'committed',
        'game_id': game.pk,
        'game_title': game.title,
        'updated_fields': list(effective_changes.keys()),
        'message': f'已安全套用 {len(effective_changes)} 項變更至「{game.title}」，並寫入稽核紀錄（#{pid}）。',
    }


def reject_game_proposal(user, proposal_id: Any) -> tuple[int, dict[str, Any]]:
    """Allow the proposing admin to explicitly cancel a pending (non-expired) proposal."""
    if not user or not user.is_authenticated or not (user.is_active and user.is_staff):
        return 403, {'ok': False, 'error': '需要管理員權限'}

    pid, err_kind = parse_bounded_int(proposal_id)
    if err_kind or pid is None:
        return 404, {'ok': False, 'error': '找不到該變更提案'}

    with transaction.atomic():
        proposal = AdminActionProposal.objects.select_for_update().filter(pk=pid).first()
        if proposal is None:
            return 404, {'ok': False, 'error': '找不到該變更提案'}
        if proposal.proposed_by_id != user.pk:
            return 403, {'ok': False, 'error': '僅原提案管理員本人可取消此提案'}
        if proposal.status != 'pending':
            return 409, {
                'ok': False,
                'status': proposal.status,
                'error': f'此提案已結束（目前狀態：{proposal.get_status_display()}）。',
            }

        now = timezone.now()
        if now > proposal.expires_at:
            AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
                status='expired',
                resolved_at=now,
                audit_note='超過 5 分鐘確認時限自動失效',
            )
            return 410, {
                'ok': False,
                'status': 'expired',
                'error': '變更提案已超過 5 分鐘有效期限，已自動標記為逾時失效。',
            }

        updated = AdminActionProposal.objects.filter(pk=proposal.pk, status='pending').update(
            status='rejected',
            resolved_at=now,
            audit_note='管理員主動取消提案',
        )
        if updated != 1:
            return 409, {'ok': False, 'error': '提案狀態已變更，請重新確認。'}

    return 200, {
        'ok': True,
        'proposal_id': pid,
        'status': 'rejected',
        'message': f'已取消變更提案（#{pid}），未對遊戲資料進行任何修改。',
    }
