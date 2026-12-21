from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

from .constants import (
    ALLOWED_GAME_FILES,
    CONTROLS_CHOICES,
    GAME_CATEGORY_CHOICES,
    GRADIENT_RE,
    sanitize_gradient,
)


def validate_birthdate(value):
    if value is None:
        return
    if value.year < 1900 or value > timezone.localdate():
        raise ValidationError('出生日期必須介於 1900 年至今之間。')


class Game(models.Model):
    title = models.CharField('遊戲名稱', max_length=120)
    en_title = models.CharField('英文名稱', max_length=120, blank=True)
    category = models.CharField('分類', max_length=60, choices=GAME_CATEGORY_CHOICES)
    rating_level = models.PositiveSmallIntegerField('年齡下限', default=0)
    rating_label = models.CharField('分級標籤', max_length=60)
    rating_desc = models.TextField('分級說明', blank=True)
    score = models.DecimalField(
        '展示評分',
        max_digits=3,
        decimal_places=1,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(5)],
    )
    players = models.CharField('遊玩模式', max_length=120)
    tags = models.CharField('標籤', max_length=255, blank=True)
    description = models.TextField('內容介紹')
    controls_type = models.CharField(
        '控制方式',
        max_length=40,
        choices=CONTROLS_CHOICES,
        default='SINGLE_WASD',
    )
    cover_gradient = models.CharField(
        '封面漸層',
        max_length=200,
        default='linear-gradient(135deg,#38bdf8,#1d4ed8)',
        validators=[
            RegexValidator(
                GRADIENT_RE,
                message='僅允許安全的 CSS linear-gradient 或 radial-gradient 語法。',
            )
        ],
    )
    game_file = models.CharField('遊戲 HTML 檔案名稱', max_length=100, blank=True)

    class Meta:
        verbose_name = '遊戲'
        verbose_name_plural = '遊戲清單'

    def __str__(self):
        return self.title

    def as_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'en_title': self.en_title,
            'category': self.category,
            'rating_level': self.rating_level,
            'rating_label': self.rating_label,
            'rating_desc': self.rating_desc,
            'score': float(self.score),
            'players': self.players,
            'tags': self.tags,
            'description': self.description,
            'controls_type': self.controls_type,
            'cover_gradient': sanitize_gradient(self.cover_gradient),
            'game_url': f'/games/{self.id}/frame/' if self.game_file in ALLOWED_GAME_FILES else '',
        }


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    birthdate = models.DateField('出生日期', validators=[validate_birthdate])

    class Meta:
        verbose_name = '會員年齡檔案'
        verbose_name_plural = '會員年齡檔案'

    @property
    def age(self) -> int:
        if not self.birthdate:
            return 0
        today = timezone.localdate()
        dob = self.birthdate
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def __str__(self):
        return self.user.username


class UIEvent(models.Model):
    event_id = models.CharField(max_length=100, unique=True)
    session_id = models.CharField(max_length=100, db_index=True)
    seq = models.PositiveIntegerField()
    event_type = models.CharField(max_length=100, db_index=True)
    page_id = models.CharField(max_length=100, db_index=True)
    target_id = models.CharField(max_length=100, blank=True)
    occurred_at = models.DateTimeField(db_index=True)
    ui_version = models.CharField(max_length=50, blank=True)
    test_phase = models.CharField(max_length=50, blank=True, db_index=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '行為事件紀錄'
        verbose_name_plural = '行為事件紀錄'
        indexes = [
            models.Index(fields=['test_phase', 'occurred_at']),
        ]

    def __str__(self):
        return self.event_id


class Feedback(models.Model):
    page_id = models.CharField(max_length=100, db_index=True)
    rating = models.CharField(max_length=10, choices=[('like', '按讚'), ('dislike', '倒讚')], db_index=True)
    comment = models.TextField(max_length=2000)
    test_phase = models.CharField('測試階段', max_length=50, blank=True, default='', db_index=True)
    game_id = models.PositiveIntegerField('關聯遊戲 ID', null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = '使用者回饋'
        verbose_name_plural = '使用者回饋'
        indexes = [
            models.Index(fields=['test_phase', 'created_at']),
        ]

    def __str__(self):
        return f'{self.page_id}: {self.rating}'
