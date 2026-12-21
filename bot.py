import json
import os
import random
import time
from threading import Thread

import discord
from discord.ext import commands, tasks
from flask import Flask

# ==========================================
# AYARLAR (ID'ler)
# ==========================================
GUILD_NAME = "Gaming Hub TR"
PREFIX = "!"

TEMP_VOICE_CATEGORY_ID = 1584533021627777187
PANEL_CHANNEL_ID = 1584533044885323868
REPORT_LOG_CHANNEL_ID = 1584533267078578227
STATUS_CHANNEL_ID = 1584533528522006740
GAMES_CHANNEL_ID = 1584650534936256624

STAFF_ROLE_IDS = [
    1584272086392897608,
]

EDIT_STATUS_MESSAGE = True
DELETE_REPORT_COMMAND_MESSAGE = False
START_TIME = time.time()

SCORES_FILE = "scores.json"
START_POINTS = 100
ACTIVE_GUESS_GAMES: dict[int, tuple[int, int]] = {}  # channel_id: (secret_number, attempts)
ACTIVE_QUIZ_CHANNELS: set[int] = set()

# ==========================================
# FLASK KEEP-ALIVE (Render + UptimeRobot)
# ==========================================
app = Flask(__name__)


@app.route("/")
def home():
    return "Gaming Hub TR bot is alive.", 200


def run_web():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)


def keep_alive():
    t = Thread(target=run_web, daemon=True)
    t.start()


# ==========================================
# PUAN SİSTEMİ (JSON)
# ==========================================
def load_scores() -> dict[str, int]:
    if not os.path.exists(SCORES_FILE):
        return {}
    try:
        with open(SCORES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {str(k): int(v) for k, v in data.items()}
    except Exception:
        return {}


def save_scores(data: dict[str, int]) -> None:
    try:
        with open(SCORES_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def ensure_user(user_id: int, scores: dict[str, int]) -> int:
    key = str(user_id)
    if key not in scores:
        scores[key] = START_POINTS
        save_scores(scores)
    return scores[key]


def add_points(user_id: int, delta: int) -> int:
    scores = load_scores()
    current = ensure_user(user_id, scores)
    new_val = max(0, current + delta)
    scores[str(user_id)] = new_val
    save_scores(scores)
    return new_val


def is_games_channel(ctx: commands.Context) -> bool:
    return ctx.channel.id == GAMES_CHANNEL_ID


# ==========================================
# DISCORD BOT
# ==========================================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True
intents.voice_states = True


class GamingHubBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix=PREFIX, intents=intents)
        self.status_message: discord.Message | None = None

    async def setup_hook(self):
        self.add_view(TempVoicePanelView())


bot = GamingHubBot()


# ==========================================
# GEÇİCİ SES ODASI PANELİ
# ==========================================
class LimitModal(discord.ui.Modal, title="Özel Limitli Ses Odası"):
    user_limit = discord.ui.TextInput(
        label="Kişi Limiti (1 - 10)",
        placeholder="Örn: 5",
        required=True,
        min_length=1,
        max_length=2,
    )

    async def on_submit(self, interaction: discord.Interaction):
        try:
            limit = int(self.user_limit.value.strip())
            if limit < 1 or limit > 10:
                raise ValueError
        except ValueError:
            await interaction.response.send_message(
                "1 ile 10 arasında geçerli bir sayı gir.", ephemeral=True
            )
            return

        await create_temp_voice(interaction, limit=limit)


class TempVoicePanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Oda Aç (Limitsiz)",
        style=discord.ButtonStyle.success,
        custom_id="gh_vc_unlimited",
    )
    async def open_unlimited(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await create_temp_voice(interaction, limit=0)

    @discord.ui.button(
        label="Limitli Oda Aç",
        style=discord.ButtonStyle.primary,
        custom_id="gh_vc_limited",
    )
    async def open_limited(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(LimitModal())


async def create_temp_voice(interaction: discord.Interaction, limit: int = 0):
    guild = interaction.guild
    if guild is None:
        return

    category = guild.get_channel(TEMP_VOICE_CATEGORY_ID)
    if not isinstance(category, discord.CategoryChannel):
        await interaction.response.send_message(
            "Geçici ses kategorisi bulunamadı.", ephemeral=True
        )
        return

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(connect=True, view_channel=True),
        interaction.user: discord.PermissionOverwrite(
            connect=True,
            manage_channels=True,
            move_members=True,
        ),
    }

    channel_name = f"🎮・{interaction.user.display_name}"
    channel = await guild.create_voice_channel(
        name=channel_name,
        category=category,
        user_limit=limit,
        overwrites=overwrites,
    )

    if interaction.user.voice and interaction.user.voice.channel:
        try:
            await interaction.user.move_to(channel)
        except discord.Forbidden:
            pass

    limit_text = "Limitsiz" if limit == 0 else f"{limit} kişi"
    msg = f"{channel.mention} açıldı ({limit_text})."
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


@bot.event
async def on_voice_state_update(
    member: discord.Member,
    before: discord.VoiceState,
    after: discord.VoiceState,
):
    old_ch = before.channel
    if (
        isinstance(old_ch, discord.VoiceChannel)
        and old_ch.category_id == TEMP_VOICE_CATEGORY_ID
        and len(old_ch.members) == 0
    ):
        try:
            await old_ch.delete(reason="Geçici ses odası boşaldı")
        except (discord.Forbidden, discord.NotFound):
            pass


# ==========================================
# RAPOR SİSTEMİ (!rapor @kullanıcı -> Sebep Yaz -> Modal -> Log)
# ==========================================
async def send_report_embed(
    guild: discord.Guild | None,
    target: discord.Member,
    reporter: discord.abc.User,
    reason: str,
) -> bool:
    if guild is None:
        return False
    log_channel = guild.get_channel(REPORT_LOG_CHANNEL_ID)
    if not isinstance(log_channel, discord.TextChannel):
        return False

    embed = discord.Embed(
        title="Yeni Kullanıcı Raporu",
        color=discord.Color.red(),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="Raporlanan",
        value=f"{target.mention} (`{target.id}`)",
        inline=False,
    )
    embed.add_field(
        name="Raporlayan",
        value=f"{reporter.mention} (`{reporter.id}`)",
        inline=False,
    )
    embed.add_field(name="Sebep", value=reason, inline=False)
    await log_channel.send(embed=embed)
    return True


class ReportReasonModal(discord.ui.Modal, title="Rapor Sebebi"):
    reason = discord.ui.TextInput(
        label="Sebep ne?",
        placeholder="Rapor sebebini buraya yaz...",
        style=discord.TextStyle.paragraph,
        required=True,
        min_length=2,
        max_length=500,
    )

    def __init__(
        self,
        target: discord.Member,
        prompt_message: discord.Message,
        source_message: discord.Message,
    ):
        super().__init__()
        self.target = target
        self.prompt_message = prompt_message
        self.source_message = source_message

    async def on_submit(self, interaction: discord.Interaction):
        ok = await send_report_embed(
            interaction.guild,
            self.target,
            interaction.user,
            self.reason.value.strip(),
        )
        if not ok:
            await interaction.response.send_message(
                "Rapor log kanalı bulunamadı.", ephemeral=True
            )
            return

        try:
            await self.prompt_message.delete()
        except (discord.Forbidden, discord.NotFound):
            pass

        if DELETE_REPORT_COMMAND_MESSAGE:
            try:
                await self.source_message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass

        await interaction.response.send_message(
            "Rapor gönderildi.", ephemeral=True
        )


class ReportPromptView(discord.ui.View):
    def __init__(
        self,
        target: discord.Member,
        author_id: int,
        source_message: discord.Message,
    ):
        super().__init__(timeout=180)
        self.target = target
        self.author_id = author_id
        self.source_message = source_message
        self.prompt_message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Bu rapor butonunu sadece komutu yazan kişi kullanabilir.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="Sebep Yaz", style=discord.ButtonStyle.danger)
    async def write_reason(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if self.prompt_message is None:
            self.prompt_message = interaction.message
        await interaction.response.send_modal(
            ReportReasonModal(
                self.target,
                prompt_message=self.prompt_message,
                source_message=self.source_message,
            )
        )


@bot.command(name="rapor")
async def rapor_cmd(ctx: commands.Context, member: discord.Member):
    if member.bot:
        await ctx.reply("Botları raporlayamazsın.", mention_author=False)
        return

    view = ReportPromptView(member, ctx.author.id, ctx.message)
    msg = await ctx.reply(
        f"{ctx.author.mention}, **{member.mention}** için sebep ne? Butona basıp yaz.",
        view=view,
        mention_author=False,
    )
    view.prompt_message = msg


# ==========================================
# OYUNLAR & PUAN SİSTEMİ (YALNIZCA GAMES_CHANNEL_ID)
# ==========================================
TKM_CHOICES = {"tas": "Taş", "kagit": "Kağıt", "makas": "Makas"}


class TKMView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=60)
        self.author_id = author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.channel_id != GAMES_CHANNEL_ID:
            await interaction.response.send_message(
                "Oyunlar sadece oyun kanalında oynanabilir.", ephemeral=True
            )
            return False
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Bu oyunu sadece başlatan kişi oynayabilir.", ephemeral=True
            )
            return False
        return True

    async def resolve(self, interaction: discord.Interaction, user_pick: str):
        bot_pick = random.choice(["tas", "kagit", "makas"])
        beats = {"tas": "makas", "kagit": "tas", "makas": "kagit"}

        if user_pick == bot_pick:
            sonuc = "Berabere!"
            delta = 0
        elif beats[user_pick] == bot_pick:
            sonuc = "Kazandın! (+15 puan)"
            delta = 15
        else:
            sonuc = "Kaybettin! (-5 puan)"
            delta = -5

        new_pts = add_points(interaction.user.id, delta)
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True

        await interaction.response.edit_message(
            content=(
                f"Sen: **{TKM_CHOICES[user_pick]}** | Bot: **{TKM_CHOICES[bot_pick]}**\n"
                f"**{sonuc}** • Güncel puanın: **{new_pts}**"
            ),
            view=self,
        )

    @discord.ui.button(label="🪨 Taş", style=discord.ButtonStyle.secondary)
    async def tas_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.resolve(interaction, "tas")

    @discord.ui.button(label="📄 Kağıt", style=discord.ButtonStyle.secondary)
    async def kagit_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.resolve(interaction, "kagit")

    @discord.ui.button(label="✂️ Makas", style=discord.ButtonStyle.secondary)
    async def makas_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.resolve(interaction, "makas")


@bot.command(name="tkm")
@commands.check(is_games_channel)
async def tkm_cmd(ctx: commands.Context):
    scores = load_scores()
    ensure_user(ctx.author.id, scores)
    await ctx.reply(
        f"{ctx.author.mention} bir seçim yap:",
        view=TKMView(ctx.author.id),
        mention_author=False,
    )


@bot.command(name="tahmin")
@commands.check(is_games_channel)
async def tahmin_cmd(ctx: commands.Context):
    ch_id = ctx.channel.id
    if ch_id in ACTIVE_GUESS_GAMES:
        await ctx.reply("Bu kanalda zaten aktif bir sayı tahmini oyunu var.", mention_author=False)
        return
    secret = random.randint(1, 100)
    ACTIVE_GUESS_GAMES[ch_id] = (secret, 0)
    await ctx.reply(
        "1–100 arası sayı tuttum! Direkt sohbete sayı yazarak tahmin et (örnek: `42`).",
        mention_author=False,
    )


@bot.command(name="düello", aliases=["duello"])
@commands.check(is_games_channel)
async def duello_cmd(ctx: commands.Context, rakip: discord.Member):
    if rakip.bot or rakip.id == ctx.author.id:
        await ctx.reply("Geçerli bir rakip etiketle.", mention_author=False)
        return

    scores = load_scores()
    ensure_user(ctx.author.id, scores)
    ensure_user(rakip.id, scores)

    hp1, hp2 = 100, 100
    lines = []
    turn = 0
    while hp1 > 0 and hp2 > 0 and turn < 12:
        turn += 1
        dmg1 = random.randint(12, 28)
        hp2 = max(0, hp2 - dmg1)
        lines.append(f"Tur {turn}: {ctx.author.mention} → {rakip.mention} **-{dmg1} HP**")
        if hp2 == 0:
            break
        dmg2 = random.randint(12, 28)
        hp1 = max(0, hp1 - dmg2)
        lines.append(f"Tur {turn}: {rakip.mention} → {ctx.author.mention} **-{dmg2} HP**")

    if hp1 >= hp2:
        winner, loser = ctx.author, rakip
    else:
        winner, loser = rakip, ctx.author

    w_pts = add_points(winner.id, 25)
    add_points(loser.id, -10)

    embed = discord.Embed(
        title="⚔️ Düello Sonucu",
        description="\n".join(lines[-8:]),
        color=discord.Color.gold(),
    )
    embed.add_field(name="Kazanan", value=f"{winner.mention} (+25 puan, toplam {w_pts})", inline=False)
    await ctx.reply(embed=embed, mention_author=False)


@bot.command(name="coinflip", aliases=["cf"])
@commands.check(is_games_channel)
async def coinflip_cmd(ctx: commands.Context, bahis: int = 20):
    scores = load_scores()
    pts = ensure_user(ctx.author.id, scores)
    if bahis <= 0 or bahis > pts:
        await ctx.reply(f"Geçerli bir bahis gir (puanın: **{pts}**).", mention_author=False)
        return

    win = random.choice([True, False])
    side = "Yazı" if win else "Tura"
    new_pts = add_points(ctx.author.id, bahis if win else -bahis)
    durum = f"Kazandın! **+{bahis}**" if win else f"Kaybettin! **-{bahis}**"
    await ctx.reply(f"🪙 **{side}** — {durum} • Güncel puan: **{new_pts}**", mention_author=False)


@bot.command(name="rulet")
@commands.check(is_games_channel)
async def rulet_cmd(ctx: commands.Context, secim: str, bahis: int = 25):
    secim = secim.lower()
    if secim not in {"kirmizi", "siyah", "yesil"}:
        await ctx.reply("Kullanım: `!rulet kirmizi|siyah|yesil <bahis>`", mention_author=False)
        return

    scores = load_scores()
    pts = ensure_user(ctx.author.id, scores)
    if bahis <= 0 or bahis > pts:
        await ctx.reply(f"Geçerli bir bahis gir (puanın: **{pts}**).", mention_author=False)
        return

    roll = random.choices(["kirmizi", "siyah", "yesil"], weights=[47, 47, 6], k=1)[0]
    if secim == roll:
        carpan = 10 if roll == "yesil" else 2
        kazanc = bahis * (carpan - 1)
        new_pts = add_points(ctx.author.id, kazanc)
        await ctx.reply(
            f"🎡 Top **{roll}** geldi! Kazandın (**+{kazanc}** puan) • Güncel: **{new_pts}**",
            mention_author=False,
        )
    else:
        new_pts = add_points(ctx.author.id, -bahis)
        await ctx.reply(
            f"🎡 Top **{roll}** geldi. Kaybettin (**-{bahis}** puan) • Güncel: **{new_pts}**",
            mention_author=False,
        )


QUIZ_BANK = [
    ("Valorant'ta Spike'ı kuran tarafa ne denir?", ["saldıran", "saldiran", "attacker"]),
    ("Valorant'ta Spike'ı etkisiz hale getirmek için kullanılan cihaz nedir?", ["defuse", "imha", "kit"]),
    ("CS2'de bombanın kod adı nedir?", ["c4"]),
    ("CS2'de Dust 2 haritasında en meşhur uzun koridor hangisidir?", ["long", "a long", "uzun"]),
    ("Discord botlarında slash komut senkronu hangi metotla yapılır?", ["sync"]),
    ("Python'da ekrana yazı yazdırmak için hangi fonksiyon kullanılır?", ["print", "print()"]),
    ("Türkiye'nin başkenti neresidir?", ["ankara"]),
    ("İstanbul'un plaka kodu kaçtır?", ["34"]),
    ("Fenerbahçe'nin maçlarını oynadığı stadyumun adı nedir?", ["şükrü saracoğlu", "sukru saracoglu", "saracoğlu", "saracoglu"]),
    ("Futbolda bir takımda sahada en fazla kaç oyuncu bulunur?", ["11", "on bir"]),
    ("Türk halk müziğinin efsane ismi 'Yolcu' türküsüyle bilinen sanatçı kimdir?", ["neşet ertaş", "neset ertas", "ertaş", "ertas"]),
    ("Güneş sistemindeki en büyük gezegen hangisidir?", ["jüpiter", "jupiter"]),
    ("HTML'de paragraf etiketi hangisidir?", ["p", "<p>"]),
    ("League of Legends'ta ana üssün adı nedir?", ["nexus"]),
    ("Minecraft'ta gece çıkan ve patlayan yeşil yaratık hangisidir?", ["creeper"]),
    ("GTA serisinde en çok satan oyun hangisidir?", ["gta 5", "gta v", "gtav"]),
    ("İnsan vücudundaki en büyük organ hangisidir?", ["deri", "cilt"]),
    ("Su hangi sıcaklıkta kaynar (deniz seviyesinde)?", ["100", "100 derece"]),
    ("Bir futbol maçı normal sürede kaç dakikadır?", ["90", "90 dakika"]),
    ("Kısayolda 'kopyala' komutu nedir?", ["ctrl+c", "ctrl c", "cmd+c"]),
]


@bot.command(name="quiz")
@commands.check(is_games_channel)
async def quiz_cmd(ctx: commands.Context):
    ch_id = ctx.channel.id
    if ch_id in ACTIVE_QUIZ_CHANNELS:
        await ctx.reply("Bu kanalda zaten aktif bir quiz var.", mention_author=False)
        return

    question, answers = random.choice(QUIZ_BANK)
    ACTIVE_QUIZ_CHANNELS.add(ch_id)
    await ctx.reply(f"🧠 **Quiz:** {question} *(30 sn içinde ilk doğru cevap +20 puan)*", mention_author=False)

    def check(m: discord.Message) -> bool:
        return (
            m.channel.id == ch_id
            and not m.author.bot
            and m.content.strip().lower() in answers
        )

    try:
        winner_msg = await bot.wait_for("message", timeout=30.0, check=check)
        new_pts = add_points(winner_msg.author.id, 20)
        await winner_msg.reply(
            f"Doğru! {winner_msg.author.mention} **+20 puan** kazandı (toplam: **{new_pts}**).",
            mention_author=False,
        )
    except TimeoutError:
        await ctx.send(f"Süre doldu! Doğru cevap: **{answers[0]}**")
    finally:
        ACTIVE_QUIZ_CHANNELS.discard(ch_id)


@bot.command(name="puan")
@commands.check(is_games_channel)
async def puan_cmd(ctx: commands.Context, member: discord.Member | None = None):
    target = member or ctx.author
    scores = load_scores()
    pts = ensure_user(target.id, scores)
    await ctx.reply(f"{target.mention} puanı: **{pts}**", mention_author=False)


@bot.command(name="top")
@commands.check(is_games_channel)
async def top_cmd(ctx: commands.Context):
    scores = load_scores()
    if not scores:
        await ctx.reply("Henüz puan kaydı yok.", mention_author=False)
        return

    sirali = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:5]
    lines = []
    for i, (uid, pts) in enumerate(sirali, start=1):
        member = ctx.guild.get_member(int(uid)) if ctx.guild else None
        name = member.mention if member else f"`{uid}`"
        lines.append(f"**{i}.** {name} — **{pts}** puan")

    embed = discord.Embed(
        title=f"🏆 {GUILD_NAME} • Puan Sıralaması",
        description="\n".join(lines),
        color=discord.Color.purple(),
    )
    await ctx.reply(embed=embed, mention_author=False)


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    if isinstance(error, commands.CheckFailure):
        return
    if isinstance(error, commands.CommandNotFound):
        return
    raise error


# ==========================================
# DİĞER KOMUTLAR & OTO-YANIT
# ==========================================
@bot.command(name="panel")
@commands.has_permissions(administrator=True)
async def panel_cmd(ctx: commands.Context):
    channel = ctx.guild.get_channel(PANEL_CHANNEL_ID) if ctx.guild else None
    target_channel = channel if isinstance(channel, discord.TextChannel) else ctx.channel

    embed = discord.Embed(
        title=f"{GUILD_NAME} • Geçici Ses Odası Paneli",
        description=(
            "Aşağıdaki butonlardan kendi ses odanı açabilirsin.\n"
            "• **Oda Aç (Limitsiz):** Sınırsız kişi\n"
            "• **Limitli Oda Aç:** 1–10 kişi arası özel limit\n"
            "Odadaki herkes çıkınca oda otomatik silinir."
        ),
        color=discord.Color.blurple(),
    )
    await target_channel.send(embed=embed, view=TempVoicePanelView())


@bot.command(name="durum")
async def durum_cmd(ctx: commands.Context):
    uptime_sec = int(time.time() - START_TIME)
    hours, rem = divmod(uptime_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    ping_ms = round(bot.latency * 1000)

    embed = discord.Embed(title="Bot Durumu", color=discord.Color.green())
    embed.add_field(name="Gecikme", value=f"{ping_ms} ms", inline=True)
    embed.add_field(
        name="Çalışma Süresi", value=f"{hours}s {minutes}d {seconds}sn", inline=True
    )
    await ctx.send(embed=embed)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    content = message.content.strip().lower()
    if content == "sa":
        await message.reply(f"Aleyküm selam {message.author.mention}", mention_author=False)

    # Aktif !tahmin oyunu kontrolü (yalnızca oyun kanalı)
    ch_id = message.channel.id
    if ch_id == GAMES_CHANNEL_ID and ch_id in ACTIVE_GUESS_GAMES and content.isdigit():
        secret, attempts = ACTIVE_GUESS_GAMES[ch_id]
        guess = int(content)
        attempts += 1
        if guess == secret:
            del ACTIVE_GUESS_GAMES[ch_id]
            new_pts = add_points(message.author.id, 30)
            await message.reply(
                f"🎯 Bildin! Sayı **{secret}**'ti ({attempts}. deneme). **+30 puan** • Toplam: **{new_pts}**",
                mention_author=False,
            )
        else:
            ACTIVE_GUESS_GAMES[ch_id] = (secret, attempts)
            ipucu = "Daha büyük" if guess < secret else "Daha küçük"
            await message.reply(f"{ipucu} bir sayı dene.", mention_author=False)

    await bot.process_commands(message)


# ==========================================
# 5 DAKİKALIK DURUM DÖNGÜSÜ
# ==========================================
@tasks.loop(minutes=5)
async def status_loop():
    if not bot.guilds:
        return

    guild = bot.guilds[0]
    total_members = guild.member_count or len(guild.members)
    active_staff = sum(
        1
        for m in guild.members
        if not m.bot
        and m.status != discord.Status.offline
        and any(r.id in STAFF_ROLE_IDS for r in m.roles)
    )
    active_vcs = sum(
        1
        for ch in guild.voice_channels
        if ch.category_id == TEMP_VOICE_CATEGORY_ID and len(ch.members) > 0
    )

    await bot.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.watching,
            name=f"{total_members} üye • {GUILD_NAME}",
        )
    )

    status_channel = guild.get_channel(STATUS_CHANNEL_ID)
    if not isinstance(status_channel, discord.TextChannel):
        return

    embed = discord.Embed(
        title=f"{GUILD_NAME} • Canlı Durum",
        color=discord.Color.teal(),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="Toplam Üye", value=str(total_members), inline=True)
    embed.add_field(name="Aktif Yetkili", value=str(active_staff), inline=True)
    embed.add_field(name="Dolu Ses Odası", value=str(active_vcs), inline=True)

    if EDIT_STATUS_MESSAGE and bot.status_message is not None:
        try:
            await bot.status_message.edit(embed=embed)
            return
        except discord.NotFound:
            bot.status_message = None

    bot.status_message = await status_channel.send(embed=embed)


@bot.event
async def on_ready():
    print(f"Giriş yapıldı: {bot.user} ({bot.user.id})")
    if not status_loop.is_running():
        status_loop.start()


# ==========================================
# ÇALIŞTIRMA
# ==========================================
token = os.environ.get("DISCORD_TOKEN")
if not token:
    raise RuntimeError("DISCORD_TOKEN ortam değişkeni bulunamadı.")

keep_alive()
bot.run(token)
