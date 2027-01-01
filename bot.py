import asyncio
import io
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
RESET_ADMIN_ID = 1450590652420329604

# TICKET AYARLARI
TICKET_CATEGORY_ID = 1584296033553486038
TICKET_STAFF_ROLE_ID = 1584272086392897608
TICKET_LOG_CHANNEL_ID = 1588631288737300594
TICKET_EMOJI_ID = 1588630681221865555
TICKET_EMOJI_NAME = "talep"
TICKET_EMOJI_ANIMATED = False
TICKET_MARQUEE_SECONDS = 15
TICKETS_STATE_FILE = "tickets_state.json"

TICKET_MARQUEE_LINES = [
    "Gaming Hub TR Destek Talebi — Yardim gereken konuyu kisa ve net yaz.",
    "Gereksiz ticket acmak uyari sebebidir — Troll ve bos talepler isleme alinmaz.",
    "Yetkililer en kisa surede donus yapar — Lutfen ayni talebi tekrar acma.",
    "Tek seferde tek acik talep kurali gecerlidir — Mevcut talebin kapanmadan yeni acilmaz.",
    "Kapatma ve mesaj kayitlari otomatik loglanir — Transcript log kanalina duser.",
    "Gaming Hub TR Topluluk — Ses odalari, etkinlikler ve oyun komutlari ! ile calisir.",
]

INFO_REMINDER_CHANNEL_IDS = [
    1584301363234345163,
    1584301684371497131,
    1584650534936256624,
    1584301527580016781,
]
REGISTER_REMINDER_CHANNEL_ID = 1584272479524753408
REGISTER_ROLE_ID = 1584271561001537677

STAFF_ROLE_IDS = [
    1584272086392897608,
]

EDIT_STATUS_MESSAGE = True
DELETE_REPORT_COMMAND_MESSAGE = False
START_TIME = time.time()

SCORES_FILE = "scores.json"
VOICE_TIMES_FILE = "voice_times.json"
START_POINTS = 100
MIN_VOICE_DM_SECONDS = 5
VOICE_ONLY_TEMP_CATEGORY = False

ACTIVE_GUESS_GAMES: dict[int, tuple[int, int]] = {}  # channel_id: (secret_number, attempts)
ACTIVE_QUIZ_CHANNELS: set[int] = set()
VOICE_JOIN_TIMES: dict[int, float] = {}
VOICE_TOTAL_TIMES: dict[str, int] = {}
LAST_INFO_MESSAGE_IDS: dict[int, list[int]] = {}
LAST_REGISTER_MESSAGE_ID: int | None = None
TICKET_STATE_LOCK = asyncio.Lock()
TICKET_MARQUEE_FRAME = 0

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
# PUAN & SES SÜRESİ SİSTEMİ (JSON)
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


def load_voice_times() -> dict[str, int]:
    if not os.path.exists(VOICE_TIMES_FILE):
        return {}
    try:
        with open(VOICE_TIMES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {str(k): int(v) for k, v in data.items()}
    except Exception:
        return {}


def save_voice_times(data: dict[str, int]) -> None:
    try:
        with open(VOICE_TIMES_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def add_voice_seconds(user_id: int, seconds: int) -> int:
    if seconds <= 0:
        return VOICE_TOTAL_TIMES.get(str(user_id), 0)
    key = str(user_id)
    VOICE_TOTAL_TIMES[key] = VOICE_TOTAL_TIMES.get(key, 0) + seconds
    save_voice_times(VOICE_TOTAL_TIMES)
    return VOICE_TOTAL_TIMES[key]


def format_duration(seconds: int) -> str:
    hours, rem = divmod(max(0, seconds), 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours} saat {minutes} dakika"
    if minutes > 0:
        return f"{minutes} dakika {secs} saniye"
    return f"{secs} saniye"


def is_tracked_voice_channel(ch: discord.abc.Connectable | None) -> bool:
    if not isinstance(ch, discord.VoiceChannel):
        return False
    if VOICE_ONLY_TEMP_CATEGORY:
        return ch.category_id == TEMP_VOICE_CATEGORY_ID
    return True


def is_games_channel(ctx: commands.Context) -> bool:
    return ctx.channel.id == GAMES_CHANNEL_ID


# ==========================================
# TICKET STATE & YARDIMCILAR
# ==========================================
def load_tickets_state() -> dict:
    if not os.path.exists(TICKETS_STATE_FILE):
        return {"panel_channel_id": None, "panel_message_id": None, "active_tickets": {}}
    try:
        with open(TICKETS_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Invalid tickets state")
            data.setdefault("panel_channel_id", None)
            data.setdefault("panel_message_id", None)
            data.setdefault("active_tickets", {})
            return data
    except Exception:
        return {"panel_channel_id": None, "panel_message_id": None, "active_tickets": {}}


def save_tickets_state(data: dict) -> None:
    try:
        tmp_path = f"{TICKETS_STATE_FILE}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, TICKETS_STATE_FILE)
    except Exception:
        pass


def get_ticket_emoji() -> discord.PartialEmoji:
    return discord.PartialEmoji(
        name=TICKET_EMOJI_NAME,
        id=TICKET_EMOJI_ID,
        animated=TICKET_EMOJI_ANIMATED,
    )


def build_ticket_panel_embed(frame_index: int) -> discord.Embed:
    total = len(TICKET_MARQUEE_LINES)
    idx = frame_index % total
    prev_line = TICKET_MARQUEE_LINES[(idx - 1) % total]
    active_line = TICKET_MARQUEE_LINES[idx]
    next_line = TICKET_MARQUEE_LINES[(idx + 1) % total]

    embed = discord.Embed(
        title=f"{GUILD_NAME} • Destek & Ticket Merkezi",
        description=f"```\n  {prev_line}\n> {active_line} <\n  {next_line}\n```",
        color=discord.Color.blurple(),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(
        name="Kurallar",
        value=(
            "• Her kullanıcının **yalnızca 1 açık ticketi** olabilir.\n"
            "• Ticket kapanıp loga düştükten sonra yeniden talep açabilirsin.\n"
            "• Gereksiz / boş ticket açmak **uyarı sebebidir**."
        ),
        inline=False,
    )
    embed.set_footer(text=f"{GUILD_NAME} • Pano Akışı {idx + 1}/{total}")
    return embed


def is_ticket_staff(member: discord.abc.User | discord.Member) -> bool:
    if not isinstance(member, discord.Member):
        return False
    return (
        any(r.id == TICKET_STAFF_ROLE_ID or r.id in STAFF_ROLE_IDS for r in member.roles)
        or member.guild_permissions.administrator
    )


async def find_existing_ticket(guild: discord.Guild, user_id: int) -> discord.TextChannel | None:
    category = guild.get_channel(TICKET_CATEGORY_ID)
    if isinstance(category, discord.CategoryChannel):
        for ch in category.text_channels:
            if ch.topic and f"ticket_owner={user_id}" in ch.topic:
                return ch

    async with TICKET_STATE_LOCK:
        state = load_tickets_state()
        active: dict[str, int] = state.get("active_tickets", {})
        ch_id = active.get(str(user_id))
        if ch_id:
            ch = guild.get_channel(int(ch_id))
            if isinstance(ch, discord.TextChannel):
                return ch
            active.pop(str(user_id), None)
            state["active_tickets"] = active
            save_tickets_state(state)
    return None


async def build_ticket_transcript(channel: discord.TextChannel) -> tuple[str, int]:
    lines = [
        f"Guild: {channel.guild.name} ({channel.guild.id})",
        f"Channel: #{channel.name} ({channel.id})",
        f"Topic: {channel.topic or '-'}",
        f"Closed At (UTC): {discord.utils.utcnow().isoformat()}",
        "=" * 60,
    ]
    count = 0
    async for msg in channel.history(limit=None, oldest_first=True):
        count += 1
        ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        content = msg.content or ""
        if msg.attachments:
            att_urls = ", ".join(a.url for a in msg.attachments)
            content = f"{content} [Ekler: {att_urls}]".strip()
        if msg.embeds and not content:
            content = "[Embed mesaj]"
        lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {content}")
    return "\n".join(lines), count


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
        self.add_view(TicketPanelView())
        self.add_view(TicketCloseView())


bot = GamingHubBot()


# ==========================================
# TICKET SİSTEMİ
# ==========================================
class TicketReasonModal(discord.ui.Modal, title="Destek Talebi Aç"):
    konu = discord.ui.TextInput(
        label="Konu",
        placeholder="Örn: Yetkili başvurusu, ödeme, bug bildirimi",
        min_length=2,
        max_length=100,
        required=True,
    )
    detay = discord.ui.TextInput(
        label="Açıklama",
        style=discord.TextStyle.paragraph,
        placeholder="Sorununu net yaz. Gereksiz ticket uyarı sebebidir.",
        min_length=5,
        max_length=1000,
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Bu işlem sadece sunucuda çalışır.", ephemeral=True
            )
            return

        category = guild.get_channel(TICKET_CATEGORY_ID)
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "Ticket kategorisi bulunamadı.", ephemeral=True
            )
            return

        existing = await find_existing_ticket(guild, interaction.user.id)
        if existing is not None:
            await interaction.response.send_message(
                f"Zaten açık bir ticketin var: {existing.mention}. Kapanmadan yeni ticket açamazsın.",
                ephemeral=True,
            )
            return

        staff_role = guild.get_role(TICKET_STAFF_ROLE_ID)
        if staff_role is None:
            await interaction.response.send_message(
                "Yetkili rolü bulunamadı.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                attach_files=True,
                embed_links=True,
            ),
            staff_role: discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                attach_files=True,
                embed_links=True,
            ),
        }
        if guild.me is not None:
            overwrites[guild.me] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True,
                manage_messages=True,
            )

        clean_name = (
            "".join(c for c in interaction.user.name.lower() if c.isalnum() or c in "-_")[:20]
            or "uye"
        )
        channel = await guild.create_text_channel(
            name=f"ticket-{clean_name}-{str(interaction.user.id)[-4:]}",
            category=category,
            overwrites=overwrites,
            topic=f"ticket_owner={interaction.user.id} | konu={self.konu.value}",
            reason=f"Ticket açıldı: {interaction.user}",
        )

        async with TICKET_STATE_LOCK:
            state = load_tickets_state()
            state["active_tickets"][str(interaction.user.id)] = channel.id
            save_tickets_state(state)

        close_embed = discord.Embed(
            title="Talep Açıldı",
            description=(
                f"Sahibi: {interaction.user.mention}\n"
                f"Yetkili: {staff_role.mention}\n"
                f"Konu: **{self.konu.value}**\n\n"
                f"Açıklama:\n{self.detay.value}"
            ),
            color=discord.Color.green(),
            timestamp=discord.utils.utcnow(),
        )
        close_embed.set_footer(text="Kapat butonunu sadece yetkililer kullanabilir.")

        await channel.send(
            content=f"{interaction.user.mention} {staff_role.mention}",
            embed=close_embed,
            view=TicketCloseView(),
        )
        await interaction.followup.send(
            f"Ticketin açıldı: {channel.mention}", ephemeral=True
        )


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Talep Oluştur",
        style=discord.ButtonStyle.primary,
        custom_id="gh_ticket_create_v1",
        emoji=get_ticket_emoji(),
    )
    async def create_ticket_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.guild is None:
            await interaction.response.send_message(
                "Bu buton sadece sunucuda çalışır.", ephemeral=True
            )
            return

        existing = await find_existing_ticket(interaction.guild, interaction.user.id)
        if existing is not None:
            await interaction.response.send_message(
                f"Zaten açık bir ticketin var: {existing.mention}. Kapanmadan yeni ticket açamazsın.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(TicketReasonModal())


class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Kapat",
        style=discord.ButtonStyle.danger,
        custom_id="gh_ticket_close_v1",
    )
    async def close_ticket_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not is_ticket_staff(interaction.user):
            await interaction.response.send_message(
                "Bu butona sadece yetkililer basabilir.", ephemeral=True
            )
            return

        channel = interaction.channel
        guild = interaction.guild
        if not isinstance(channel, discord.TextChannel) or guild is None:
            await interaction.response.send_message("Kanal bulunamadı.", ephemeral=True)
            return

        await interaction.response.send_message(
            "Transcript alınıyor, loga gönderiliyor ve kanal kapatılıyor...",
            ephemeral=True,
        )

        owner_id: str | None = None
        if channel.topic and "ticket_owner=" in channel.topic:
            owner_id = channel.topic.split("ticket_owner=", 1)[1].split("|", 1)[0].strip()

        transcript_text, msg_count = await build_ticket_transcript(channel)
        log_channel = guild.get_channel(TICKET_LOG_CHANNEL_ID)

        if isinstance(log_channel, discord.TextChannel):
            log_embed = discord.Embed(
                title="Ticket Kapatıldı",
                color=discord.Color.red(),
                timestamp=discord.utils.utcnow(),
            )
            log_embed.add_field(
                name="Kanal", value=f"#{channel.name} (`{channel.id}`)", inline=True
            )
            log_embed.add_field(
                name="Kapatan Yetkili",
                value=f"{interaction.user.mention} (`{interaction.user.id}`)",
                inline=True,
            )
            log_embed.add_field(
                name="Ticket Sahibi ID", value=owner_id or "Bilinmiyor", inline=True
            )
            log_embed.add_field(name="Mesaj Sayısı", value=str(msg_count), inline=True)

            file_bytes = io.BytesIO(transcript_text.encode("utf-8"))
            transcript_file = discord.File(
                fp=file_bytes, filename=f"{channel.name}-transcript.txt"
            )
            await log_channel.send(embed=log_embed, file=transcript_file)

        async with TICKET_STATE_LOCK:
            state = load_tickets_state()
            active: dict[str, int] = state.get("active_tickets", {})
            if owner_id and owner_id in active:
                active.pop(owner_id, None)
            else:
                for k in [k for k, v in active.items() if v == channel.id]:
                    active.pop(k, None)
            state["active_tickets"] = active
            save_tickets_state(state)

        await channel.delete(reason=f"Ticket kapatıldı: {interaction.user}")


@bot.command(name="ticketpanel")
@commands.has_permissions(administrator=True)
async def ticket_panel_cmd(
    ctx: commands.Context, channel: discord.TextChannel | None = None
):
    target = channel or ctx.channel
    msg = await target.send(
        embed=build_ticket_panel_embed(TICKET_MARQUEE_FRAME),
        view=TicketPanelView(),
    )

    async with TICKET_STATE_LOCK:
        state = load_tickets_state()
        state["panel_channel_id"] = target.id
        state["panel_message_id"] = msg.id
        save_tickets_state(state)

    await ctx.reply(
        f"Ticket paneli {target.mention} kanalına kuruldu.", mention_author=False
    )


@tasks.loop(seconds=TICKET_MARQUEE_SECONDS)
async def ticket_marquee_loop():
    global TICKET_MARQUEE_FRAME
    TICKET_MARQUEE_FRAME += 1

    state = load_tickets_state()
    ch_id = state.get("panel_channel_id")
    msg_id = state.get("panel_message_id")
    if not ch_id or not msg_id:
        return

    channel = bot.get_channel(int(ch_id))
    if not isinstance(channel, discord.TextChannel):
        return

    try:
        msg = await channel.fetch_message(int(msg_id))
        await msg.edit(
            embed=build_ticket_panel_embed(TICKET_MARQUEE_FRAME),
            view=TicketPanelView(),
        )
    except discord.NotFound:
        async with TICKET_STATE_LOCK:
            fresh = load_tickets_state()
            fresh["panel_channel_id"] = None
            fresh["panel_message_id"] = None
            save_tickets_state(fresh)
    except discord.HTTPException:
        pass


@ticket_marquee_loop.before_loop
async def before_ticket_marquee_loop():
    await bot.wait_until_ready()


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
    if member.bot:
        return

    old_ch = before.channel
    new_ch = after.channel
    now = time.time()

    if not is_tracked_voice_channel(old_ch) and is_tracked_voice_channel(new_ch):
        VOICE_JOIN_TIMES[member.id] = now

    if is_tracked_voice_channel(old_ch) and old_ch != new_ch:
        joined_at = VOICE_JOIN_TIMES.pop(member.id, None)
        if joined_at is not None:
            elapsed = max(0, int(now - joined_at))
            add_voice_seconds(member.id, elapsed)
            if elapsed >= MIN_VOICE_DM_SECONDS:
                sure_text = format_duration(elapsed)
                kanal_adi = (
                    old_ch.name
                    if isinstance(old_ch, discord.VoiceChannel)
                    else "ses kanalı"
                )
                try:
                    await member.send(
                        f"🎮 **{GUILD_NAME}** sunucusunda **{kanal_adi}** kanalında "
                        f"**{sure_text}** aktif kaldın. Katılımın için teşekkürler!"
                    )
                except (discord.Forbidden, discord.HTTPException):
                    pass

        if is_tracked_voice_channel(new_ch):
            VOICE_JOIN_TIMES[member.id] = now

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


class TurnBattleView(discord.ui.View):
    def __init__(self, p1: discord.Member, p2: discord.Member, channel_id: int):
        super().__init__(timeout=300)
        self.p1 = p1
        self.p2 = p2
        self.channel_id = channel_id
        self.hp = {p1.id: 100, p2.id: 100}
        self.guard = {p1.id: False, p2.id: False}
        self.turn_id = p1.id
        self.turn_count = 1
        self.last_log = "Maç başladı! Sıra sende."
        self.message: discord.Message | None = None
        self.finished = False

    def _opponent_id(self, uid: int) -> int:
        return self.p2.id if uid == self.p1.id else self.p1.id

    def _build_embed(self) -> discord.Embed:
        turn_user = self.p1 if self.turn_id == self.p1.id else self.p2
        embed = discord.Embed(
            title=f"♟️ Sıra Tabanlı Düello • Tur {self.turn_count}",
            description=self.last_log,
            color=discord.Color.gold(),
        )
        embed.add_field(
            name=self.p1.display_name,
            value=f"❤️ **{self.hp[self.p1.id]} HP**",
            inline=True,
        )
        embed.add_field(
            name=self.p2.display_name,
            value=f"❤️ **{self.hp[self.p2.id]} HP**",
            inline=True,
        )
        if not self.finished:
            embed.set_footer(text=f"Sıra: {turn_user.display_name}")
        return embed

    async def _play_turn(self, interaction: discord.Interaction, move: str):
        if interaction.channel_id != self.channel_id:
            await interaction.response.send_message(
                "Bu maç sadece oyun kanalında oynanabilir.", ephemeral=True
            )
            return
        if self.finished:
            await interaction.response.send_message("Maç bitti.", ephemeral=True)
            return
        if interaction.user.id not in (self.p1.id, self.p2.id):
            await interaction.response.send_message(
                "Bu maçın oyuncusu değilsin.", ephemeral=True
            )
            return
        if interaction.user.id != self.turn_id:
            await interaction.response.send_message(
                "Sıra rakipte, hamleni bekle.", ephemeral=True
            )
            return

        actor = interaction.user
        opp_id = self._opponent_id(actor.id)
        opp = self.p2 if opp_id == self.p2.id else self.p1

        self.guard[actor.id] = False

        if move == "attack":
            dmg = random.randint(14, 24)
            if self.guard[opp_id]:
                dmg = max(4, dmg // 2)
                self.guard[opp_id] = False
                self.hp[opp_id] = max(0, self.hp[opp_id] - dmg)
                self.last_log = (
                    f"🛡️ {opp.mention} savunma yaptı! {actor.mention} **-{dmg} HP** vurdu."
                )
            else:
                self.hp[opp_id] = max(0, self.hp[opp_id] - dmg)
                self.last_log = (
                    f"⚔️ {actor.mention}, {opp.mention}'a **-{dmg} HP** vurdu."
                )

        elif move == "crit":
            if random.random() < 0.5:
                dmg = random.randint(26, 38)
                if self.guard[opp_id]:
                    dmg = max(8, dmg // 2)
                    self.guard[opp_id] = False
                self.hp[opp_id] = max(0, self.hp[opp_id] - dmg)
                self.last_log = (
                    f"💥 **KRİTİK!** {actor.mention}, {opp.mention}'a **-{dmg} HP** vurdu."
                )
            else:
                self.last_log = f"💨 {actor.mention} kritik vuruşu **ıskaladı**!"

        elif move == "guard":
            self.guard[actor.id] = True
            self.last_log = (
                f"🛡️ {actor.mention} **savunma** pozisyonuna geçti "
                "(sıradaki hasar yarıya iner)."
            )

        if self.hp[opp_id] <= 0:
            self.finished = True
            for child in self.children:
                if isinstance(child, discord.ui.Button):
                    child.disabled = True
            w_pts = add_points(actor.id, 25)
            add_points(opp_id, -10)
            self.last_log += (
                f"\n🏆 Kazanan: {actor.mention} (**+25 puan**, toplam {w_pts})"
            )
            await interaction.response.edit_message(embed=self._build_embed(), view=self)
            self.stop()
            return

        self.turn_id = opp_id
        self.turn_count += 1
        await interaction.response.edit_message(embed=self._build_embed(), view=self)

    @discord.ui.button(label="⚔️ Saldır", style=discord.ButtonStyle.danger)
    async def attack_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._play_turn(interaction, "attack")

    @discord.ui.button(label="💥 Kritik (50%)", style=discord.ButtonStyle.primary)
    async def crit_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._play_turn(interaction, "crit")

    @discord.ui.button(label="🛡️ Savun", style=discord.ButtonStyle.secondary)
    async def guard_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._play_turn(interaction, "guard")


class MatchSearchView(discord.ui.View):
    def __init__(self, searcher: discord.Member, channel_id: int):
        super().__init__(timeout=120)
        self.searcher = searcher
        self.channel_id = channel_id
        self.matched = False
        self.message: discord.Message | None = None

    @discord.ui.button(label="⚔️ Rakip Ol", style=discord.ButtonStyle.success)
    async def join_match(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.channel_id != self.channel_id:
            await interaction.response.send_message(
                "Eşleşme sadece oyun kanalında yapılabilir.", ephemeral=True
            )
            return
        if self.matched:
            await interaction.response.send_message(
                "Bu eşleşme zaten doldu.", ephemeral=True
            )
            return
        if interaction.user.id == self.searcher.id:
            await interaction.response.send_message(
                "Kendi aramanla eşleşemezsin.", ephemeral=True
            )
            return
        if not isinstance(interaction.user, discord.Member) or interaction.user.bot:
            return

        self.matched = True
        opponent = interaction.user

        scores = load_scores()
        ensure_user(self.searcher.id, scores)
        ensure_user(opponent.id, scores)

        battle_view = TurnBattleView(self.searcher, opponent, self.channel_id)
        await interaction.response.edit_message(
            content=f"♟️ Eşleşme bulundu: {self.searcher.mention} vs {opponent.mention}",
            embed=battle_view._build_embed(),
            view=battle_view,
        )
        battle_view.message = interaction.message
        self.stop()

    @discord.ui.button(label="İptal", style=discord.ButtonStyle.secondary)
    async def cancel_match(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.user.id != self.searcher.id:
            await interaction.response.send_message(
                "Aramayı sadece başlatan iptal edebilir.", ephemeral=True
            )
            return
        self.matched = True
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            content="❌ Rakip araması iptal edildi.", view=self
        )
        self.stop()

    async def on_timeout(self):
        if self.matched or self.message is None:
            return
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        try:
            await self.message.edit(
                content="⌛ Rakip bulunamadı, arama süresi doldu.", view=self
            )
        except (discord.Forbidden, discord.NotFound):
            pass


class ResetScoresConfirmView(discord.ui.View):
    def __init__(self, admin_id: int):
        super().__init__(timeout=30)
        self.admin_id = admin_id
        self.done = False

    @discord.ui.button(label="Evet, Sıfırla", style=discord.ButtonStyle.danger)
    async def confirm_reset(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.user.id != self.admin_id:
            await interaction.response.send_message(
                "Bu işlemi sadece yetkili yapabilir.", ephemeral=True
            )
            return
        if self.done:
            return
        self.done = True
        save_scores({})
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            content="🧹 Tüm kullanıcı puanları sıfırlandı.", view=self
        )
        self.stop()

    @discord.ui.button(label="İptal", style=discord.ButtonStyle.secondary)
    async def cancel_reset(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if interaction.user.id != self.admin_id:
            await interaction.response.send_message(
                "Bu işlemi sadece yetkili yapabilir.", ephemeral=True
            )
            return
        self.done = True
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            content="Sıfırlama iptal edildi.", view=self
        )
        self.stop()


@bot.command(name="ara")
@commands.check(is_games_channel)
async def ara_cmd(ctx: commands.Context):
    scores = load_scores()
    ensure_user(ctx.author.id, scores)
    view = MatchSearchView(ctx.author, ctx.channel.id)
    msg = await ctx.reply(
        f"🔎 {ctx.author.mention} **rakip aranıyor...** Sıra tabanlı düello için **Rakip Ol** butonuna bas!",
        view=view,
        mention_author=False,
    )
    view.message = msg


@bot.command(name="sıfırla", aliases=["sifirla"])
async def sifirla_cmd(ctx: commands.Context):
    if ctx.author.id != RESET_ADMIN_ID:
        return

    view = ResetScoresConfirmView(ctx.author.id)
    await ctx.reply(
        "⚠️ Herkesin puanı sıfırlanacak. Emin misin?",
        view=view,
        mention_author=False,
    )


@bot.command(name="sessıralama", aliases=["sessiralama"])
async def ses_siralama_cmd(ctx: commands.Context):
    if ctx.author.id != RESET_ADMIN_ID:
        return

    now = time.time()
    totals = dict(VOICE_TOTAL_TIMES)

    for uid, joined_at in VOICE_JOIN_TIMES.items():
        key = str(uid)
        totals[key] = totals.get(key, 0) + max(0, int(now - joined_at))

    sirali = sorted(
        ((uid, sec) for uid, sec in totals.items() if sec > 0),
        key=lambda x: x[1],
        reverse=True,
    )[:10]

    if not sirali:
        await ctx.reply("Henüz kayıtlı ses süresi yok.", mention_author=False)
        return

    lines = []
    for i, (uid, sec) in enumerate(sirali, start=1):
        member = ctx.guild.get_member(int(uid)) if ctx.guild else None
        name = member.mention if member else f"`{uid}`"
        lines.append(f"**{i}.** {name} — **{format_duration(sec)}**")

    embed = discord.Embed(
        title=f"🎙️ {GUILD_NAME} • Ses Süresi Sıralaması",
        description="\n".join(lines),
        color=discord.Color.blue(),
    )
    await ctx.reply(embed=embed, mention_author=False)


@bot.command(name="sessıfırla", aliases=["sessifirla"])
async def ses_sifirla_cmd(ctx: commands.Context):
    if ctx.author.id != RESET_ADMIN_ID:
        return

    VOICE_TOTAL_TIMES.clear()
    VOICE_JOIN_TIMES.clear()
    save_voice_times({})
    await ctx.reply("🧹 Tüm ses süresi kayıtları sıfırlandı.", mention_author=False)


@bot.command(name="sesaktif")
async def ses_aktif_cmd(ctx: commands.Context):
    if ctx.guild is None:
        return

    now = time.time()
    aktif_kanallar = [vc for vc in ctx.guild.voice_channels if len(vc.members) > 0]

    if not aktif_kanallar:
        await ctx.reply("Şu an hiçbir ses kanalında kimse yok.", mention_author=False)
        return

    embed = discord.Embed(
        title=f"🔊 {GUILD_NAME} • Aktif Ses Kanalları",
        color=discord.Color.green(),
        timestamp=discord.utils.utcnow(),
    )

    for vc in aktif_kanallar:
        uyeler = []
        for m in vc.members:
            joined_at = VOICE_JOIN_TIMES.get(m.id)
            if joined_at is not None:
                sure = format_duration(max(0, int(now - joined_at)))
                uyeler.append(f"• {m.mention} *({sure})*")
            else:
                uyeler.append(f"• {m.mention}")

        embed.add_field(
            name=f"🎙️ {vc.name} ({len(vc.members)} kişi)",
            value="\n".join(uyeler),
            inline=False,
        )

    await ctx.reply(embed=embed, mention_author=False)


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
# 10 DAKİKALIK BİLGİLENDİRME DÖNGÜSÜ
# ==========================================
async def clear_old_info_reminders(channel: discord.TextChannel, guild: discord.Guild) -> None:
    me = guild.me
    if me is None:
        return

    stored_ids = LAST_INFO_MESSAGE_IDS.pop(channel.id, [])
    for msg_id in stored_ids:
        try:
            msg = await channel.fetch_message(msg_id)
            if msg.author == me:
                await msg.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

    # Restart sonrası kalmış eski !rapor / !sesaktif hatırlatmalarını temizle
    async for msg in channel.history(limit=25):
        if msg.author == me and (
            "!rapor @kullanıcı" in msg.content
            or "`!sesaktif` yazarak sunucumuzdaki" in msg.content
        ):
            try:
                await msg.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass


@tasks.loop(minutes=10)
async def info_reminder_loop():
    if not bot.guilds:
        return

    guild = bot.guilds[0]
    for channel_id in INFO_REMINDER_CHANNEL_IDS:
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            continue

        try:
            await clear_old_info_reminders(channel, guild)
            msg1 = await channel.send(
                "Bir kullanıcıyı şikayet etmek için `!rapor @kullanıcı` yazarak ve sebebini butona basarak gönderirseniz yetkili ekibimiz ilgilenecektir."
            )
            msg2 = await channel.send(
                "`!sesaktif` yazarak sunucumuzdaki dolu ses kanallarına bakabilirsiniz."
            )
            LAST_INFO_MESSAGE_IDS[channel.id] = [msg1.id, msg2.id]
        except (discord.Forbidden, discord.HTTPException):
            continue


@info_reminder_loop.before_loop
async def before_info_reminder_loop():
    await bot.wait_until_ready()


# ==========================================
# 30 DAKİKALIK KAYIT HATIRLATMA DÖNGÜSÜ
# ==========================================
async def clear_old_register_reminder(channel: discord.TextChannel, guild: discord.Guild) -> None:
    global LAST_REGISTER_MESSAGE_ID
    me = guild.me
    if me is None:
        return

    old_id = LAST_REGISTER_MESSAGE_ID
    LAST_REGISTER_MESSAGE_ID = None
    if old_id is not None:
        try:
            msg = await channel.fetch_message(old_id)
            if msg.author == me:
                await msg.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

    # Restart sonrası kalmış eski kayıt hatırlatmasını temizle
    async for msg in channel.history(limit=25):
        if msg.author == me and "lütfen kayıt bilgilerinizi giriniz." in msg.content:
            try:
                await msg.delete()
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass


@tasks.loop(minutes=30)
async def register_reminder_loop():
    global LAST_REGISTER_MESSAGE_ID
    if not bot.guilds:
        return

    guild = bot.guilds[0]
    channel = guild.get_channel(REGISTER_REMINDER_CHANNEL_ID)
    if not isinstance(channel, discord.TextChannel):
        return

    try:
        await clear_old_register_reminder(channel, guild)
        sent = await channel.send(f"<@&{REGISTER_ROLE_ID}> lütfen kayıt bilgilerinizi giriniz.")
        LAST_REGISTER_MESSAGE_ID = sent.id
    except (discord.Forbidden, discord.HTTPException):
        return


@register_reminder_loop.before_loop
async def before_register_reminder_loop():
    await bot.wait_until_ready()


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
    VOICE_TOTAL_TIMES.clear()
    VOICE_TOTAL_TIMES.update(load_voice_times())
    if not status_loop.is_running():
        status_loop.start()
    if not info_reminder_loop.is_running():
        info_reminder_loop.start()
    if not register_reminder_loop.is_running():
        register_reminder_loop.start()
    if not ticket_marquee_loop.is_running():
        ticket_marquee_loop.start()


# ==========================================
# ÇALIŞTIRMA
# ==========================================
token = os.environ.get("DISCORD_TOKEN")
if not token:
    raise RuntimeError("DISCORD_TOKEN ortam değişkeni bulunamadı.")

keep_alive()
bot.run(token)
