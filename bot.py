import os
import time
import asyncio
from datetime import datetime, timezone
from threading import Thread

import discord
from discord.ext import commands, tasks
from flask import Flask

# ==========================================
# AYARLAR (Kendi ID'lerini buraya gir)
# ==========================================
GUILD_NAME = "Gaming Hub TR"
PREFIX = "!"

# Geçici ses odalarının açılacağı kategori ID'si (int)
TEMP_VOICE_CATEGORY_ID = 1584533021627777187  # Örn: 1234567890123456789

# Geçici ses panelinin gönderileceği metin kanalı ID'si (int)
PANEL_CHANNEL_ID = 1584533044885323868  # Örn: 1234567890123456789

# Rapor loglarının düşeceği metin kanalı ID'si (int)
REPORT_LOG_CHANNEL_ID = 1584533267078578227 # Örn: 1234567890123456789

# 5 dakikada bir sunucu durumunun paylaşılacağı metin kanalı ID'si (int)
STATUS_CHANNEL_ID = 1584533528522006740 # Örn: 1234567890123456789

# Aktif yetkili sayımında baz alınacak yetkili rol ID'leri (liste)
STAFF_ROLE_IDS = 1584272086392897608
    # 1234567890123456789,
]

# 5 dakikalık durumda yeni mesaj atmak yerine tek mesajı düzenlemek istersen True yap
EDIT_STATUS_MESSAGE = True

# ==========================================
# FLASK KEEP-ALIVE (Render + UptimeRobot)
# ==========================================
app = Flask(__name__)

@app.route("/")
def home():
    return f"{GUILD_NAME} bot is alive!", 200

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

def keep_alive():
    Thread(target=run_flask, daemon=True).start()

# ==========================================
# DISCORD BOT KURULUMU
# ==========================================
intents = discord.Intents.default()
intents.members = True
intents.presences = True
intents.message_content = True

bot = commands.Bot(command_prefix=PREFIX, intents=intents)
START_TIME = time.time()

# Aktif geçici ses kanalı ID'leri ve son durum mesajı ID'si
temp_voice_channels: set[int] = set()
status_message_id: int | None = None

def format_uptime(seconds: float) -> str:
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}g")
    if hours:
        parts.append(f"{hours}s")
    if minutes:
        parts.append(f"{minutes}d")
    parts.append(f"{secs}sn")
    return " ".join(parts)

def build_server_status_embed(guild: discord.Guild) -> discord.Embed:
    total_members = guild.member_count or len(guild.members)
    online_members = sum(
        1 for m in guild.members
        if not m.bot and m.status != discord.Status.offline
    )

    staff_set = set(STAFF_ROLE_IDS)
    active_staff = sum(
        1 for m in guild.members
        if not m.bot
        and m.status != discord.Status.offline
        and any(r.id in staff_set for r in m.roles)
    )

    occupied_vcs = [
        vc for vc in guild.voice_channels
        if len([m for m in vc.members if not m.bot]) > 0
    ]
    vc_list_text = (
        "\n".join(
            f"• **{vc.name}** ({len([m for m in vc.members if not m.bot])} kişi)"
            for vc in occupied_vcs[:10]
        )
        if occupied_vcs
        else "Şu an dolu ses odası yok."
    )

    embed = discord.Embed(
        title=f"{GUILD_NAME} — Canlı Sunucu Durumu",
        color=discord.Color.blurple(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Aktif Üye", value=str(online_members), inline=True)
    embed.add_field(name="Aktif Yetkili", value=str(active_staff), inline=True)
    embed.add_field(name="Toplam Üye", value=str(total_members), inline=True)
    embed.add_field(
        name=f"Dolu Ses Odaları ({len(occupied_vcs)})",
        value=vc_list_text,
        inline=False,
    )
    embed.set_footer(text="Her 5 dakikada bir güncellenir")
    return embed

# ==========================================
# GEÇİCİ SES ODASI PANELİ (VIEW & BUTTONS)
# ==========================================
class UserLimitView(discord.ui.View):
    def __init__(self, author: discord.Member):
        super().__init__(timeout=120)
        self.author = author

        for limit in range(1, 11):
            button = discord.ui.Button(
                label=f"{limit} Kişi",
                style=discord.ButtonStyle.secondary,
                row=0 if limit <= 5 else 1,
            )
            button.callback = self.make_callback(limit)
            self.add_item(button)

    def make_callback(self, limit: int):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.author.id:
                await interaction.response.send_message(
                    "Bu menü sadece paneli açan kişiye özel.", ephemeral=True
                )
                return

            guild = interaction.guild
            category = guild.get_channel(TEMP_VOICE_CATEGORY_ID) if TEMP_VOICE_CATEGORY_ID else None
            if category is not None and not isinstance(category, discord.CategoryChannel):
                category = None

            channel_name = f"🔊 {interaction.user.display_name} Odası"
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(connect=True, view_channel=True),
                interaction.user: discord.PermissionOverwrite(
                    connect=True, manage_channels=True, move_members=True
                ),
            }

            try:
                vc = await guild.create_voice_channel(
                    name=channel_name,
                    category=category,
                    user_limit=limit,
                    overwrites=overwrites,
                    reason=f"Geçici ses odası ({interaction.user})",
                )
                temp_voice_channels.add(vc.id)

                moved_text = ""
                if interaction.user.voice and interaction.user.voice.channel:
                    try:
                        await interaction.user.move_to(vc)
                        moved_text = " Seni otomatik odaya taşıdım."
                    except discord.Forbidden:
                        moved_text = " (Taşıma yetkisi verilmedi, odaya elle geçebilirsin.)"

                await interaction.response.edit_message(
                    content=f"✅ {vc.mention} (**{limit} kişi**) oluşturuldu.{moved_text}",
                    view=None,
                )
            except discord.Forbidden:
                await interaction.response.edit_message(
                    content="❌ Ses kanalı oluşturmak için yetkim yok.", view=None
                )

        return callback

class VoicePanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Ses Kanalı Oluştur",
        style=discord.ButtonStyle.green,
        custom_id="gaming_hub_create_vc",
    )
    async def create_vc(self, interaction: discord.Interaction, button: discord.ui.Button):
        member = interaction.user
        if not isinstance(member, discord.Member):
            return

        view = UserLimitView(member)
        await interaction.response.send_message(
            "Kaç kişilik oda açmak istiyorsun? (1–10)",
            view=view,
            ephemeral=True,
        )

# ==========================================
# RAPOR SİSTEMİ (VIEW & BUTTONS)
# ==========================================
class ReportReasonView(discord.ui.View):
    def __init__(self, reporter: discord.Member, target: discord.Member):
        super().__init__(timeout=180)
        self.reporter = reporter
        self.target = target

    async def send_report(self, interaction: discord.Interaction, reason: str):
        log_channel = interaction.guild.get_channel(REPORT_LOG_CHANNEL_ID) if REPORT_LOG_CHANNEL_ID else None
        if not isinstance(log_channel, discord.TextChannel):
            await interaction.response.edit_message(
                content="❌ Rapor log kanalı ayarlanmamış (`REPORT_LOG_CHANNEL_ID`).",
                view=None,
            )
            return

        embed = discord.Embed(
            title="🚨 Yeni Kullanıcı Raporu",
            color=discord.Color.red(),
            timestamp=datetime.now(timezone.utc),
        )
        embed.add_field(name="Raporlanan", value=f"{self.target.mention} (`{self.target.id}`)", inline=False)
        embed.add_field(name="Raporlayan", value=f"{self.reporter.mention} (`{self.reporter.id}`)", inline=False)
        embed.add_field(name="Sebep", value=reason, inline=False)
        embed.add_field(name="Kanal", value=interaction.channel.mention if interaction.channel else "Bilinmiyor", inline=False)

        await log_channel.send(embed=embed)
        await interaction.response.edit_message(
            content=f"✅ Rapor gönderildi (**Sebep:** {reason}).",
            view=None,
        )

    @discord.ui.button(label="Reklam", style=discord.ButtonStyle.danger)
    async def ads(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.reporter.id:
            await interaction.response.send_message("Bu menü sana ait değil.", ephemeral=True)
            return
        await self.send_report(interaction, "Reklam")

    @discord.ui.button(label="Toksiklik", style=discord.ButtonStyle.danger)
    async def toxicity(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.reporter.id:
            await interaction.response.send_message("Bu menü sana ait değil.", ephemeral=True)
            return
        await self.send_report(interaction, "Toksiklik")

    @discord.ui.button(label="Uygunsuz Sohbet", style=discord.ButtonStyle.secondary)
    async def inappropriate(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.reporter.id:
            await interaction.response.send_message("Bu menü sana ait değil.", ephemeral=True)
            return
        await self.send_report(interaction, "Uygunsuz Sohbet")

# ==========================================
# ARKA PLAN GÖREVLERİ
# ==========================================
@tasks.loop(minutes=5)
async def periodic_status_task():
    global status_message_id

    for guild in bot.guilds:
        # 1) Bot Presence güncelleme
        total_members = guild.member_count or len(guild.members)
        online_members = sum(
            1 for m in guild.members
            if not m.bot and m.status != discord.Status.offline
        )
        activity = discord.Activity(
            type=discord.ActivityType.watching,
            name=f"{GUILD_NAME} | {online_members}/{total_members} aktif",
        )
        await bot.change_presence(status=discord.Status.online, activity=activity)

        # 2) Belirlenen kanala 5 dakikada bir durum paylaşımı
        if STATUS_CHANNEL_ID:
            channel = guild.get_channel(STATUS_CHANNEL_ID)
            if isinstance(channel, discord.TextChannel):
                embed = build_server_status_embed(guild)
                try:
                    if EDIT_STATUS_MESSAGE and status_message_id:
                        msg = await channel.fetch_message(status_message_id)
                        await msg.edit(embed=embed)
                    else:
                        msg = await channel.send(embed=embed)
                        status_message_id = msg.id
                except discord.NotFound:
                    msg = await channel.send(embed=embed)
                    status_message_id = msg.id
                except discord.Forbidden:
                    pass

@periodic_status_task.before_loop
async def before_periodic_status():
    await bot.wait_until_ready()

# ==========================================
# EVENTLER & KOMUTLAR
# ==========================================
@bot.event
async def on_ready():
    bot.add_view(VoicePanelView())
    if not periodic_status_task.is_running():
        periodic_status_task.start()
    print(f"Giriş yapıldı: {bot.user} ({bot.user.id})")

@bot.event
async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
    if before.channel and before.channel.id in temp_voice_channels:
        remaining = [m for m in before.channel.members if not m.bot]
        if len(remaining) == 0:
            try:
                await before.channel.delete(reason="Geçici ses odası boşaldı")
                temp_voice_channels.discard(before.channel.id)
            except (discord.Forbidden, discord.NotFound):
                temp_voice_channels.discard(before.channel.id)

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    if message.content.strip().lower() == "sa":
        await message.channel.send(f"Aleyküm selam {message.author.mention}")

    await bot.process_commands(message)

@bot.command(name="panel")
@commands.has_permissions(administrator=True)
async def send_panel(ctx: commands.Context):
    target_channel = ctx.guild.get_channel(PANEL_CHANNEL_ID) if PANEL_CHANNEL_ID else ctx.channel
    if not isinstance(target_channel, discord.TextChannel):
        target_channel = ctx.channel

    embed = discord.Embed(
        title=f"{GUILD_NAME} — Geçici Ses Kanalı Paneli",
        description="Aşağıdaki butona basarak **1–10 kişilik** özel ses odası açabilirsin. Oda boşalınca otomatik silinir.",
        color=discord.Color.green(),
    )
    await target_channel.send(embed=embed, view=VoicePanelView())
    if target_channel.id != ctx.channel.id:
        await ctx.reply(f"✅ Panel {target_channel.mention} kanalına gönderildi.")

@bot.command(name="rapor")
async def report_user(ctx: commands.Context, member: discord.Member | None = None):
    if member is None:
        await ctx.reply("Kullanım: `!rapor @kullanıcı`")
        return
    if member.bot:
        await ctx.reply("Botları raporlayamazsın.")
        return

    view = ReportReasonView(ctx.author, member)
    await ctx.reply(
        f"{member.mention} için rapor sebebini seç:",
        view=view,
        mention_author=False,
    )

@bot.command(name="durum")
async def bot_status(ctx: commands.Context):
    latency_ms = round(bot.latency * 1000)
    uptime_str = format_uptime(time.time() - START_TIME)
    render_service = os.environ.get("RENDER_SERVICE_NAME", "Yerel / Belirtilmedi")

    embed = discord.Embed(
        title=f"{GUILD_NAME} Bot — Sistem Durumu",
        color=discord.Color.gold(),
        timestamp=datetime.now(timezone.utc),
    )
    embed.add_field(name="Gecikme (Ping)", value=f"{latency_ms} ms", inline=True)
    embed.add_field(name="Çalışma Süresi", value=uptime_str, inline=True)
    embed.add_field(name="Ortam", value=render_service, inline=True)
    await ctx.reply(embed=embed, mention_author=False)

# ==========================================
# ÇALIŞTIRMA
# ==========================================
if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN ortam değişkeni bulunamadı!")
    keep_alive()
    bot.run(token)
