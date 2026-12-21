from django.core.management.base import BaseCommand
from django.core.management.color import no_style
from django.db import connection
from games.models import Game

DEFAULT_GAMES = [{'id': 1,
  'title': '翻滾小球',
  'en_title': 'Rolling Ball 3D',
  'category': '休閒趣味',
  'rating_level': 6,
  'rating_label': '6+ 保護級',
  'rating_desc': '本遊戲無不良內容，適合 6 歲以上兒童與全齡玩家遊玩，建議注意遊玩時間。',
  'score': 4.5,
  'players': '單人闖關',
  'tags': '滾球,反應力,平衡挑戰',
  'description': '準備好接受這款超考驗手感的平衡挑戰了嗎？小心滾動變化多端的圓球，避開炸藥與擺錘陷阱，順利抵達終點！',
  'controls_type': 'SINGLE_WASD',
  'cover_gradient': 'linear-gradient(135deg, #f39c12, #27ae60)',
  'game_file': 'rolling_ball.html'},
 {'id': 2,
  'title': '冰火姊妹：神殿探險',
  'en_title': 'Fire & Ice Sisters',
  'category': '雙人同樂',
  'rating_level': 6,
  'rating_label': '6+ 保護級',
  'rating_desc': '本遊戲為雙人益智解謎合作遊戲，無暴力內容，適合 6 歲以上玩家與朋友同樂。',
  'score': 4.8,
  'players': '2P 雙人合作 (單機共用鍵盤)',
  'tags': '雙人同樂,解謎闖關,屬性機關,冰火',
  'description': '快找好友一起挑戰！一人操控火姊（紅）、一人操控冰妹（藍），透過雙人默契踩踏機關、避開水火屬性陷阱並收集寶石通關！',
  'controls_type': 'DUAL_KEYBOARD',
  'cover_gradient': 'linear-gradient(135deg, #ff512f, #1fa2ff)',
  'game_file': 'ice_and_fire.html'},
 {'id': 3,
  'title': '火力全開：特種交鋒',
  'en_title': 'Special Ops: Crossfire',
  'category': '射擊遊戲',
  'rating_level': 18,
  'rating_label': '18+ 限制級',
  'rating_desc': '警告：本遊戲包含擬真槍戰、暴力與血腥特效，未滿 18 歲之未成年人禁止遊玩。',
  'score': 4.7,
  'players': '單人 / 線上對戰',
  'tags': '3D射擊,特種部隊,生存競技',
  'description': '高擬真第一人稱戰術射擊遊戲，深入敵後執行高風險特種作戰任務，考驗極限槍法與戰術掩護。',
  'controls_type': 'SINGLE_WASD',
  'cover_gradient': 'linear-gradient(135deg, #c0392b, #2c3e50)',
  'game_file': ''},
 {'id': 4,
  'title': '賽博滾球 3D',
  'en_title': 'Cyber Sphere 3D',
  'category': '動腦益智',
  'rating_level': 12,
  'rating_label': '12+ 輔12級',
  'rating_desc': '本遊戲包含高速閃爍霓虹光影與輕微碰撞特效，12 歲以下兒童建議由家長陪同遊玩。',
  'score': 4.6,
  'players': '單人競速',
  'tags': '賽博龐克,滾球,極速反應,解謎',
  'description': '穿梭在霓虹閃爍的未來科技軌道上，利用物理慣性飛越斷橋與雷射障礙，刷新全球排行榜紀錄！',
  'controls_type': 'SINGLE_WASD',
  'cover_gradient': 'linear-gradient(135deg, #8e44ad, #00d2ff)',
  'game_file': ''},
 {'id': 5,
  'title': '2048',
  'en_title': '2048 Puzzle',
  'category': '休閒趣味',
  'rating_level': 0,
  'rating_label': '0+ 普通級',
  'rating_desc': '經典休閒益智遊戲，適合所有年齡層遊玩。',
  'score': 4.9,
  'players': '單人挑戰',
  'tags': '數字拼圖,經典,休閒,邏輯',
  'description': '控制方塊滑動合併，將相同數字的方塊合併成更大的數字，挑戰你的邏輯思維與策略能力，目標是達到 2048！',
  'controls_type': 'PUZZLE_SLIDE',
  'cover_gradient': 'linear-gradient(135deg, #10b981, #047857)',
  'game_file': '2048.html'}]

class Command(BaseCommand):
    help = 'Populate sample games without overwriting edits made in admin'
    def handle(self,*args,**kwargs):
        count=0
        for item in DEFAULT_GAMES:
            pk = item['id']
            if pk is None: continue
            _, created = Game.objects.get_or_create(pk=pk,defaults={k:v for k,v in item.items() if k != 'id'})
            if created: count += 1
        sequence_sql = connection.ops.sequence_reset_sql(no_style(), [Game])
        if sequence_sql:
            with connection.cursor() as cursor:
                for sql in sequence_sql:
                    cursor.execute(sql)
        self.stdout.write(self.style.SUCCESS(f'Loaded {count} new sample games'))
