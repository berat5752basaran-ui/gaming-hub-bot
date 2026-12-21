import os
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

STAFF_ROLE_IDS = [
    1584272086392897608,
]

EDIT_STATUS_MESSAGE = True
START_TIME = time.time()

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
        self.synced = False

    async def setup_hook(self):
        self.add_view(TempVoicePanelView())
        if not self.status_loop.is_running():
            self.status_loop.start()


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
# RAPOR SİSTEMİ (MODAL + /rapor + !rapor)
# ==========================================
class ReportModal(discord.ui.Modal, title="Kullanıcı Raporla"):
    reason = discord.ui.TextInput(
        label="Sebep",
        placeholder="Örn: Küfür, reklam, toksiklik, spam...",
        style=discord.TextStyle.paragraph,
        required=True,
        min_length=3,
        max_length=500,
    )

    def __init__(self, target: discord.Member):
        super().__init__()
        self.target = target

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return

        log_channel = guild.get_channel(REPORT_LOG_CHANNEL_ID)
        if not isinstance(log_channel, discord.TextChannel):
            await interaction.response.send_message(
                "Rapor log kanalı bulunamadı.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title="Yeni Kullanıcı Raporu",
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(
            name="Raporlanan",
            value=f"{self.target.mention} (`{self.target.id}`)",
            inline=False,
        )
        embed.add_field(
            name="Raporlayan",
            value=f"{interaction.user.mention} (`{interaction.user.id}`)",
            inline=False,
        )
        embed.add_field(name="Sebep", value=self.reason.value, inline=False)

        await log_channel.send(embed=embed)
        await interaction.response.send_message(
            f"{self.target.mention} için raporun yetkililere iletildi.", ephemeral=True
        )


class OpenReportView(discord.ui.View):
    def __init__(self, target: discord.Member, author_id: int):
        super().__init__(timeout=180)
        self.target = target
        self.author_id = author_id

    @discord.ui.button(label="Sebep Yaz", style=discord.ButtonStyle.danger)
    async def open_modal(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Bu kutuyu sadece komutu yazan kişi açabilir.", ephemeral=True
            )
            return
        await interaction.response.send_modal(ReportModal(self.target))


@bot.tree.command(name="rapor", description="Bir kullanıcıyı sebep yazarak raporla")
async def rapor_slash(interaction: discord.Interaction, kullanici: discord.Member):
    if kullanici.bot:
        await interaction.response.send_message(
            "Botları raporlayamazsın.", ephemeral=True
        )
        return

    view = OpenReportView(kullanici, interaction.user.id)
    await interaction.response.send_message(
        f"**{kullanici.mention}** için rapor formunu açmak için **Sebep Yaz** butonuna bas.",
        view=view,
        ephemeral=True,
    )


@bot.command(name="rapor")
async def rapor_prefix(
    ctx: commands.Context, member: discord.Member, *, sebep: str | None = None
):
    try:
        await ctx.message.delete()
    except discord.Forbidden:
        pass

    if sebep is None:
        await ctx.send(
            f"{ctx.author.mention} Sebebi doğrudan yaz: `!rapor @kişi sebep` veya kutu için `/rapor @kişi` kullan.",
            delete_after=8,
        )
        return

    log_channel = ctx.guild.get_channel(REPORT_LOG_CHANNEL_ID) if ctx.guild else None
    if not isinstance(log_channel, discord.TextChannel):
        return

    embed = discord.Embed(
        title="Yeni Kullanıcı Raporu",
        color=discord.Color.red(),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="Raporlanan", value=f"{member.mention} (`{member.id}`)", inline=False
    )
    embed.add_field(
        name="Raporlayan",
        value=f"{ctx.author.mention} (`{ctx.author.id}`)",
        inline=False,
    )
    embed.add_field(name="Sebep", value=sebep, inline=False)
    await log_channel.send(embed=embed)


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

    if message.content.strip().lower() == "sa":
        await message.reply(f"Aleyküm selam {message.author.mention}", mention_author=False)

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
    if not bot.synced:
        try:
            await bot.tree.sync()
            bot.synced = True
            print("Slash komutları senkronize edildi.")
        except Exception as e:
            print(f"Slash sync hatası: {e}")


# ==========================================
# ÇALIŞTIRMA
# ==========================================
token = os.environ.get("DISCORD_TOKEN")
if not token:
    raise RuntimeError("DISCORD_TOKEN ortam değişkeni bulunamadı.")

keep_alive()
bot.run(token)
