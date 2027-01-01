import discord
from discord.ext import commands
import random
import os
import asyncio
import io
from datetime import datetime
from flask import Flask
from threading import Thread

# ---------------------------------------------------------
# FLASK WEB SERVER (Render 7/24 Aktif Tutmak İçin)
# ---------------------------------------------------------
app = Flask('')

@app.route('/')
def home():
    return "OwO Türkçe Bot Aktif!"

def run():
    app.run(host='0.0.0.0', port=8080)

def keep_alive():
    t = Thread(target=run)
    t.start()

# ---------------------------------------------------------
# DISCORD BOT AYARLARI
# ---------------------------------------------------------
intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# İZİN VERİLEN KANAL ID
IZINLI_KANAL_ID = 1547637622455672902

# YETKİLİ ROL ID (Sadece bu rol !sıfırla kullanabilir)
YETKILI_ROL_ID = 1547635239658987600

# TİCKET AYARLARI
TICKET_KATEGORI_ID = 1584296033553486038
TICKET_YETKILI_ROL_ID = 1584272086392897608
TICKET_LOG_KANAL_ID = 1588631288737300594

# TÜM KOMUTLAR İÇİN KANAL KONTROLÜ (!ticket-kur hariç)
@bot.check
async def kanal_kontrol(ctx):
    if ctx.command and ctx.command.name == "ticket-kur":
        return True
    if ctx.channel.id != IZINLI_KANAL_ID:
        await ctx.send(f"❌ Komutlar sadece <#{IZINLI_KANAL_ID}> kanalında kullanılabilir!")
        return False
    return True

users = {}

# JACKPOT SİSTEMİ VERİ YAPISI
jackpot_havuzu = {
    "aktif": False,
    "katilimcilar": {},  # {user_id: yatirilan_miktar}
    "toplam_miktar": 0,
    "mesaj": None
}

def get_user(user_id):
    if user_id not in users:
        users[user_id] = {
            "bakiye": 100,
            "av_sayisi": 0,
            "kazanilan_yt": 0,
            "envanter": {
                "Köpek": 0,
                "Kedi": 0,
                "Tilki": 0,
                "Panda": 0,
                "Ejderha": 0
            }
        }
    return users[user_id]

HAYVAN_FIYATLARI = {
    "Köpek": 5,
    "Kedi": 10,
    "Tilki": 25,
    "Panda": 50,
    "Ejderha": 200
}

@bot.event
async def on_ready():
    bot.add_view(TicketLaunchView())
    bot.add_view(TicketCloseView())
    print(f"🤖 {bot.user.name} başarıyla Discord'a bağlandı!")

# ---------------------------------------------------------
# EKONOMİ & OYUN KOMUTLARI
# ---------------------------------------------------------

# 1. Avlanma (!av)
@bot.command(name="av", aliases=["h", "avlan", "hunt"])
@commands.cooldown(1, 15, commands.BucketType.user)
async def av(ctx):
    user = get_user(ctx.author.id)
    hayvanlar = ["Köpek", "Kedi", "Tilki", "Panda", "Ejderha"]
    sanslar = [40, 30, 18, 10, 2]
    yakalanan = random.choices(hayvanlar, weights=sanslar, k=1)[0]
    user["envanter"][yakalanan] += 1
    user["av_sayisi"] += 1
    await ctx.send(f"🌿 **{ctx.author.display_name}**, ormanda iz sürdün ve bir **{yakalanan}** yakaladın! 🐾")

@av.error
async def av_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(f"⏳ Biraz dinlen! `{round(error.retry_after, 1)}` saniye sonra tekrar avlanabilirsin.")

# 2. Envanter (!envanter)
@bot.command(name="envanter", aliases=["env", "zoo", "z"])
async def envanter(ctx):
    user = get_user(ctx.author.id)
    embed = discord.Embed(title=f"🐾 {ctx.author.display_name} - Hayvan Bahçesi", color=discord.Color.green())
    toplam_deger = 0
    metin = ""
    for hayvan, adet in user["envanter"].items():
        if adet > 0:
            fiyat = HAYVAN_FIYATLARI[hayvan]
            toplam_deger += fiyat * adet
            metin += f"• **{hayvan}**: {adet} adet *(Tanesi: {fiyat} Dinar)*\n"
    if not metin:
        metin = "Henüz hiç hayvanın yok! `!av` yazarak avlanmaya başla."
    embed.add_field(name="Yakaladıkların", value=metin, inline=False)
    embed.set_footer(text=f"Envanterdeki Toplam Değer: {toplam_deger} Dinar")
    await ctx.send(embed=embed)

# 3. Günlük Ödül (!gunluk)
@bot.command(name="gunluk", aliases=["günlük", "daily"])
@commands.cooldown(1, 86400, commands.BucketType.user)
async def gunluk(ctx):
    user = get_user(ctx.author.id)
    odul = random.randint(200, 500)
    user["bakiye"] += odul
    await ctx.send(f"💰 Günlük ödülünü aldın! **+{odul} Dinar** hesabına eklendi. (Toplam: {user['bakiye']} Dinar)")

@gunluk.error
async def gunluk_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        saat = int(error.retry_after // 3600)
        dakika = int((error.retry_after % 3600) // 60)
        await ctx.send(f"⏳ Günlük ödülünü zaten aldın! Tekrar almak için `{saat} saat {dakika} dakika` beklemelisin.")

# 4. Bakiye (!bakiye)
@bot.command(name="bakiye", aliases=["para", "bal", "cash"])
async def bakiye(ctx):
    user = get_user(ctx.author.id)
    await ctx.send(f"💳 **{ctx.author.display_name}**, cüzdanında **{user['bakiye']} Dinar** var.")

# 5. Hediye (!hediye)
@bot.command(name="hediye", aliases=["ver", "gonder", "give", "pay"])
async def hediye(ctx, alici: discord.Member = None, miktar: int = None):
    if alici is None or miktar is None or miktar <= 0 or alici.id == ctx.author.id:
        await ctx.send("❌ Geçersiz hediye komutu! Örn: `!hediye @Kullanıcı 100`")
        return
    gonderen = get_user(ctx.author.id)
    if gonderen["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return
    alici_user = get_user(alici.id)
    gonderen["bakiye"] -= miktar
    alici_user["bakiye"] += miktar
    await ctx.send(f"💸 **{ctx.author.display_name}**, {alici.mention} kullanıcısına **{miktar} Dinar** gönderdi!")

# 6. Satma (!sat)
@bot.command(name="sat", aliases=["sell"])
async def sat(ctx, *, secim: str = None):
    if secim is None:
        await ctx.send("❌ Satmak istediğin hayvanı veya 'hepsi' yaz! Örn: `!sat Kedi` veya `!sat hepsi`")
        return
    user = get_user(ctx.author.id)
    secim = secim.title()
    if secim in ["Hepsi", "All"]:
        toplam = sum(user["envanter"][h] * HAYVAN_FIYATLARI[h] for h in user["envanter"])
        if toplam == 0:
            await ctx.send("❌ Satacak hayvanın yok!")
            return
        user["envanter"] = {h: 0 for h in user["envanter"]}
        user["bakiye"] += toplam
        await ctx.send(f"🏷️ Tüm hayvanlarını sattın ve **+{toplam} Dinar** kazandın!")
    elif secim in HAYVAN_FIYATLARI and user["envanter"][secim] > 0:
        user["envanter"][secim] -= 1
        fiyat = HAYVAN_FIYATLARI[secim]
        user["bakiye"] += fiyat
        await ctx.send(f"🏷️ 1 adet **{secim}** sattın ve **+{fiyat} Dinar** kazandın!")

# 7. Animasyonlu Yazı Tura (!yt)
@bot.command(name="yazitura", aliases=["yt", "cf"])
async def yazitura(ctx, miktar: int = None, secim: str = "yazı"):
    if miktar is None or miktar <= 0:
        await ctx.send("❌ Miktar gir! Örn: `!yt 50`")
        return
    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return

    msg = await ctx.send(f"🪙 **{ctx.author.display_name}** parayı havaya fırlattı... 🟡")
    await asyncio.sleep(0.7)
    await msg.edit(content=f"🪙 **{ctx.author.display_name}** parayı havaya fırlattı... 🔄 *Dönüyor...*")
    await asyncio.sleep(0.8)

    kazandi = random.randint(1, 100) <= 60
    if kazandi:
        user["bakiye"] += miktar
        user["kazanilan_yt"] += miktar
        await msg.edit(content=f"🪙 **YAZI** geldi! 🎉 **+{miktar} Dinar** kazandın! (Bakiye: {user['bakiye']})")
    else:
        user["bakiye"] -= miktar
        await msg.edit(content=f"🪙 **TURA** geldi! 💀 **-{miktar} Dinar** kaybettin. (Bakiye: {user['bakiye']})")

# 8. Zar Atma (!zar)
@bot.command(name="zar", aliases=["dice"])
async def zar(ctx, miktar: int = None, tahmin: int = None):
    if miktar is None or miktar <= 0 or tahmin is None or not (1 <= tahmin <= 6):
        await ctx.send("❌ Doğru kullanım: `!zar <miktar> <1-6_tahmin>` (Örn: `!zar 100 4`)")
        return
    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return
    gelen = random.randint(1, 6)
    if gelen == tahmin:
        kazanc = miktar * 5
        user["bakiye"] += kazanc
        await ctx.send(f"🎲 Zar: **[{gelen}]** | 🎯 Mükemmel! **+{kazanc} Dinar** (6 Katı) kazandın!")
    else:
        user["bakiye"] -= miktar
        await ctx.send(f"🎲 Zar: **[{gelen}]** | 💥 Tüh! Tahminin `{tahmin}` idi. **-{miktar} Dinar** kaybettin.")

# 9. Animasyonlu Slot Makinesi (!slot)
@bot.command(name="slot", aliases=["slots"])
async def slot(ctx, miktar: int = None):
    if miktar is None or miktar <= 0:
        await ctx.send("❌ Lütfen bahis miktarını gir! Örn: `!slot 100`")
        return
    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return

    semboller = ["🍒", "🍋", "🍇", "💎", "7️⃣"]
    s1, s2, s3 = random.choice(semboller), random.choice(semboller), random.choice(semboller)

    msg = await ctx.send(f"🎰 **[ 🎰 | 🎰 | 🎰 ]** | **{ctx.author.display_name}** çarkı çeviriyor...")
    await asyncio.sleep(0.7)
    await msg.edit(content=f"🎰 **[ {s1} | 🎰 | 🎰 ]** | **{ctx.author.display_name}** çarkı çeviriyor...")
    await asyncio.sleep(0.7)
    await msg.edit(content=f"🎰 **[ {s1} | {s2} | 🎰 ]** | **{ctx.author.display_name}** çarkı çeviriyor...")
    await asyncio.sleep(0.7)

    ekran = f"🎰 **[ {s1} | {s2} | {s3} ]**\n"

    if s1 == s2 == s3:
        if s1 == "7️⃣" or s1 == "💎":
            kazanc = miktar * 10
            user["bakiye"] += kazanc
            await msg.edit(content=f"{ekran}🔥 **JACKPOT!** **+{kazanc} Dinar** (10 Katı) kazandın!")
        else:
            kazanc = miktar * 4
            user["bakiye"] += kazanc
            await msg.edit(content=f"{ekran}🎉 **3 Üçlü!** **+{kazanc} Dinar** (4 Katı) kazandın!")
    elif s1 == s2 or s2 == s3 or s1 == s3:
        kazanc = int(miktar * 1.5)
        user["bakiye"] += kazanc
        await msg.edit(content=f"{ekran}✨ **İkili Yakaladın!** **+{kazanc} Dinar** kazandın!")
    else:
        user["bakiye"] -= miktar
        await msg.edit(content=f"{ekran}💀 Hiçbiri tutmadı! **-{miktar} Dinar** kaybettin.")

# 10. Taş Kağıt Makas (!tkm)
@bot.command(name="tkm", aliases=["rps"])
async def tkm(ctx, miktar: int = None, secim: str = None):
    secimler = {"taş": "🪨", "tas": "🪨", "kağıt": "📄", "kagit": "📄", "makas": "✂️"}
    if miktar is None or miktar <= 0 or secim is None or secim.lower() not in secimler:
        await ctx.send("❌ Doğru kullanım: `!tkm <miktar> <taş/kağıt/makas>` (Örn: `!tkm 100 taş`)")
        return
    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return

    oyuncu_secim = secim.lower()
    bot_secim = random.choice(["taş", "kağıt", "makas"])
    msg = f"Sen: {secimler[oyuncu_secim]} vs Bot: {secimler[bot_secim]}\n"

    if (oyuncu_secim in ["taş", "tas"] and bot_secim == "taş") or \
       (oyuncu_secim in ["kağıt", "kagit"] and bot_secim == "kağıt") or \
       (oyuncu_secim == "makas" and bot_secim == "makas"):
        await ctx.send(f"{msg}🤝 **Berabere!** Paran iade edildi.")
    elif (oyuncu_secim in ["taş", "tas"] and bot_secim == "makas") or \
         (oyuncu_secim in ["kağıt", "kagit"] and bot_secim == "taş") or \
         (oyuncu_secim == "makas" and bot_secim == "kağıt"):
        user["bakiye"] += miktar
        await ctx.send(f"{msg}🎉 **Kazandın!** **+{miktar} Dinar** hesabına eklendi!")
    else:
        user["bakiye"] -= miktar
        await ctx.send(f"{msg}💀 **Kaybettin!** **-{miktar} Dinar** gitti.")

# 11. Animasyonlu Şanslı Kutu (!kutu)
@bot.command(name="kutu", aliases=["box"])
async def kutu(ctx, miktar: int = None):
    if miktar is None or miktar <= 0:
        await ctx.send("❌ Miktar gir! Örn: `!kutu 200`")
        return
    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return

    msg = await ctx.send(f"📦 **{ctx.author.display_name}** kutuyu açıyor... ❓")
    await asyncio.sleep(0.8)
    await msg.edit(content=f"📦 **{ctx.author.display_name}** kutunun kapağı aralanıyor... 📦💥")
    await asyncio.sleep(0.8)

    kutular = ["🎁 Ödül", "🎁 Ödül", "💣 Bomba"]
    random.shuffle(kutular)
    secilen = kutular[0]

    if "Ödül" in secilen:
        kazanc = int(miktar * 2)
        user["bakiye"] += kazanc
        await msg.edit(content=f"📦 Kutudan **{secilen}** çıktı!\n🎉 **+{kazanc} Dinar** kazandın!")
    else:
        user["bakiye"] -= miktar
        await msg.edit(content=f"📦 Kutuyu açtın... **{secilen}** GÜM!\n💥 **-{miktar} Dinar** kaybettin.")

# 12. Profil (!profil)
@bot.command(name="profil", aliases=["stat", "p"])
async def profil(ctx, hedef: discord.Member = None):
    hedef = hedef or ctx.author
    user = get_user(hedef.id)
    toplam_hayvan = sum(user["envanter"].values())
    embed = discord.Embed(title=f"📊 {hedef.display_name} Profili", color=discord.Color.blue())
    embed.add_field(name="💳 Bakiye", value=f"{user['bakiye']} Dinar", inline=True)
    embed.add_field(name="🏹 Avlanma", value=f"{user['av_sayisi']} defa", inline=True)
    embed.add_field(name="🐾 Toplam Hayvan", value=f"{toplam_hayvan} adet", inline=True)
    await ctx.send(embed=embed)

# 13. Jackpot (!jackpot) - CANLI GERİ SAYIM (120 Saniye / Spam Yok)
@bot.command(name="jackpot", aliases=["jp"])
async def jackpot(ctx, miktar: int = None):
    global jackpot_havuzu

    if miktar is None:
        await ctx.send("❌ Lütfen yatırmak istediğin miktarı gir! Örn: `!jackpot 1000`")
        return

    if miktar < 500 or miktar > 2000:
        await ctx.send("❌ Jackpot katılım miktarı **en az 500**, **en fazla 2000 Dinar** olabilir!")
        return

    user = get_user(ctx.author.id)
    if user["bakiye"] < miktar:
        await ctx.send("❌ Yetersiz bakiye!")
        return

    if ctx.author.id in jackpot_havuzu["katilimcilar"]:
        await ctx.send("❌ Bu Jackpot turuna zaten katıldın! Bir sonraki turu beklemelisin.")
        return

    user["bakiye"] -= miktar
    jackpot_havuzu["katilimcilar"][ctx.author.id] = miktar
    jackpot_havuzu["toplam_miktar"] += miktar

    if not jackpot_havuzu["aktif"]:
        jackpot_havuzu["aktif"] = True
        embed = discord.Embed(title="🎰 JACKPOT TURU BAŞLADI!", color=discord.Color.gold())
        embed.add_field(name="👑 Turu Başlatan", value=ctx.author.display_name, inline=True)
        embed.add_field(name="👥 Katılımcı", value="1 kişi", inline=True)
        embed.add_field(name="💰 Toplam Havuz", value=f"**{jackpot_havuzu['toplam_miktar']} Dinar**", inline=True)
        embed.add_field(name="⏳ Kalan Süre", value="⏱️ **02:00**", inline=False)
        embed.set_footer(text="Katılmak için: !jackpot <miktar>")

        msg = await ctx.send(embed=embed)
        jackpot_havuzu["mesaj"] = msg
        bot.loop.create_task(jackpot_geri_sayim(ctx))
    else:
        toplam = jackpot_havuzu["toplam_miktar"]
        sans = (miktar / toplam) * 100
        await ctx.send(
            f"🎟️ **{ctx.author.display_name}**, **{miktar} Dinar** yatırarak Jackpot'a katıldı! (Şans: **%{sans:.1f}**)"
        )

async def jackpot_geri_sayim(ctx):
    global jackpot_havuzu
    kalan_saniye = 120

    while kalan_saniye > 0:
        await asyncio.sleep(2)
        kalan_saniye -= 2
        if kalan_saniye < 0:
            kalan_saniye = 0

        dakika = kalan_saniye // 60
        saniye = kalan_saniye % 60
        zaman_str = f"{dakika:02d}:{saniye:02d}"

        if jackpot_havuzu["mesaj"]:
            try:
                embed = discord.Embed(title="🎰 JACKPOT DEVAM EDİYOR!", color=discord.Color.gold())
                embed.add_field(name="👥 Katılımcı Sayısı", value=f"{len(jackpot_havuzu['katilimcilar'])} kişi", inline=True)
                embed.add_field(name="💰 Toplam Havuz", value=f"**{jackpot_havuzu['toplam_miktar']} Dinar**", inline=True)
                embed.add_field(name="⏳ Kalan Süre", value=f"⏱️ **{zaman_str}**", inline=False)
                embed.set_footer(text="Katılmak için: !jackpot <miktar>")
                await jackpot_havuzu["mesaj"].edit(embed=embed)
            except discord.HTTPException:
                pass

    katilimcilar = jackpot_havuzu["katilimcilar"]
    toplam_havuz = jackpot_havuzu["toplam_miktar"]

    if not katilimcilar:
        jackpot_havuzu = {"aktif": False, "katilimcilar": {}, "toplam_miktar": 0, "mesaj": None}
        return

    if len(katilimcilar) == 1:
        tek_user_id = list(katilimcilar.keys())[0]
        users[tek_user_id]["bakiye"] += toplam_havuz
        await ctx.send("⚠️ Jackpot'a başka katılan olmadığı için yatırılan Dinar iade edildi.")
        jackpot_havuzu = {"aktif": False, "katilimcilar": {}, "toplam_miktar": 0, "mesaj": None}
        return

    adaylar = list(katilimcilar.keys())
    agirliklar = list(katilimcilar.values())
    kazanan_id = random.choices(adaylar, weights=agirliklar, k=1)[0]
    kazanan_user = get_user(kazanan_id)
    kazanan_user["bakiye"] += toplam_havuz

    kazanan_member = ctx.guild.get_member(kazanan_id)
    kazanan_isim = kazanan_member.display_name if kazanan_member else f"Kullanıcı ({kazanan_id})"

    embed = discord.Embed(title="🎉 JACKPOT KAZANANI AÇIKLANDI!", color=discord.Color.green())
    embed.add_field(name="👑 Kazanan", value=f"**{kazanan_isim}**", inline=True)
    embed.add_field(name="💰 Toplam Ödül", value=f"**+{toplam_havuz} Dinar**", inline=True)
    embed.set_footer(text=f"Katılımcı Sayısı: {len(katilimcilar)} kişi | Tebrikler!")
    await ctx.send(embed=embed)

    jackpot_havuzu = {"aktif": False, "katilimcilar": {}, "toplam_miktar": 0, "mesaj": None}

# 14. Bakiye Sıfırlama (!sıfırla)
@bot.command(name="sıfırla", aliases=["sifirla"])
async def sifirla(ctx):
    has_role = any(role.id == YETKILI_ROL_ID for role in ctx.author.roles)
    if not has_role:
        await ctx.send("❌ Bu komutu kullanmak için gerekli role sahip değilsin!")
        return

    for u_id in users:
        users[u_id]["bakiye"] = 0

    await ctx.send("🔄 Tüm kullanıcıların dinar bakiyeleri başarıyla **0** olarak sıfırlandı!")

# 15. Dinar Sıralaması (!topdinar)
@bot.command(name="topdinar", aliases=["top-dinar", "siralama", "sıralama"])
async def topdinar(ctx):
    if not users:
        await ctx.send("📜 Henüz kayıtlı bakiye verisi bulunmuyor.")
        return

    sorted_users = sorted(users.items(), key=lambda item: item[1]["bakiye"], reverse=True)
    embed = discord.Embed(title="🏆 Dinar Sıralaması (En Zenginler)", color=discord.Color.gold())

    description_lines = []
    for index, (u_id, u_data) in enumerate(sorted_users[:10], start=1):
        member = ctx.guild.get_member(u_id)
        u_name = member.display_name if member else f"Kullanıcı ({u_id})"
        description_lines.append(f"**{index}.** {u_name} — **{u_data['bakiye']} Dinar**")

    embed.description = "\n".join(description_lines)
    await ctx.send(embed=embed)

# ---------------------------------------------------------
# 16. QUİZ SİSTEMİ (!quiz) - GENİŞLETİLMİŞ SORU HAVUZU
# ---------------------------------------------------------
QUIZ_SORULARI = [
    # Genel Kültür & Tarih
    {"soru": "Türkiye'nin başkenti neresidir?", "cevap": "ankara", "odul": 100},
    {"soru": "İstanbul kaç yılında fethedilmiştir?", "cevap": "1453", "odul": 120},
    {"soru": "Cumhuriyet hangi yılda ilan edildi?", "cevap": "1923", "odul": 100},
    {"soru": "Dünyanın en büyük okyanusu hangisidir?", "cevap": "pasifik", "odul": 120},
    {"soru": "Güneş sistemindeki en büyük gezegen hangisidir?", "cevap": "jüpiter", "odul": 110},
    {"soru": "Türkiye'nin en yüksek dağı hangisidir?", "cevap": "ağrı dağı", "odul": 120},
    {"soru": "İstiklal Marşı'nın şairi kimdir?", "cevap": "mehmet akif ersoy", "odul": 100},
    {"soru": "Mona Lisa tablosu hangi ressama aittir?", "cevap": "leonardo da vinci", "odul": 130},
    {"soru": "Suyun kimyasal formülü nedir?", "cevap": "h2o", "odul": 100},
    {"soru": "Altının kimyasal sembolü nedir?", "cevap": "au", "odul": 150},
    {"soru": "Bir yılda kaç hafta vardır?", "cevap": "52", "odul": 100},
    {"soru": "Dünyanın uydusunun adı nedir?", "cevap": "ay", "odul": 80},
    {"soru": "En fazla yüzölçümüne sahip ülke hangisidir?", "cevap": "rusya", "odul": 120},
    {"soru": "Çanakkale Zaferi hangi yılda kazanıldı?", "cevap": "1915", "odul": 120},
    {"soru": "Türkiye'nin en kalabalık şehri hangisidir?", "cevap": "istanbul", "odul": 80},

    # Oyun & Teknoloji
    {"soru": "Valorant oyununu hangi şirket geliştirmiştir?", "cevap": "riot games", "odul": 110},
    {"soru": "Minecraft'ın en ünlü yeşil patlayan yaratığının adı nedir?", "cevap": "creeper", "odul": 100},
    {"soru": "CS2'de bomba kurma süresi kaç saniyedir? (çözme değil, patlama)", "cevap": "40", "odul": 130},
    {"soru": "League of Legends'ta toplam kaç ana koridor (lane) vardır?", "cevap": "3", "odul": 100},
    {"soru": "GTA serisinin geliştiricisi olan şirket hangisidir?", "cevap": "rockstar games", "odul": 110},
    {"soru": "Python hangi tür bir dildir? (programlama/işaretleme)", "cevap": "programlama", "odul": 100},
    {"soru": "Bilgisayarda 'RAM' kelimesinin açılımında R harfi neyi ifade eder?", "cevap": "random", "odul": 140},
    {"soru": "Discord hangi yılda piyasaya sürüldü?", "cevap": "2015", "odul": 150},
    {"soru": "Dünyada en çok satan video oyunu hangisidir?", "cevap": "minecraft", "odul": 110},
    {"soru": "HTML bir programlama dili midir? (evet/hayır)", "cevap": "hayır", "odul": 100},

    # Spor & Eğlence
    {"soru": "Bir futbol takımında sahada aynı anda kaç oyuncu bulunur?", "cevap": "11", "odul": 80},
    {"soru": "Futbolda bir maçın normal süresi kaç dakikadır?", "cevap": "90", "odul": 80},
    {"soru": "Basketbolda bir takım sahada kaç kişiyle oynar?", "cevap": "5", "odul": 90},
    {"soru": "UEFA Şampiyonlar Ligi'ni en çok kazanan kulüp hangisidir?", "cevap": "real madrid", "odul": 120},
    {"soru": "Türkiye A Milli Futbol Takımı'nın lakabı nedir?", "cevap": "ay yıldızlılar", "odul": 110},
    {"soru": "Olimpiyat halkaları kaç tanedir?", "cevap": "5", "odul": 100},
    {"soru": "Fenerbahçe hangi yılda kurulmuştur?", "cevap": "1907", "odul": 100},
    {"soru": "Galatasaray hangi yılda kurulmuştur?", "cevap": "1905", "odul": 100},
    {"soru": "Beşiktaş hangi yılda kurulmuştur?", "cevap": "1903", "odul": 100},
    {"soru": "Satrançta her oyuncunun başlangıçta kaç taşı vardır?", "cevap": "16", "odul": 120},
]

@bot.command(name="quiz", aliases=["soru", "bilgi"])
@commands.cooldown(1, 10, commands.BucketType.user)
async def quiz(ctx):
    secilen = random.choice(QUIZ_SORULARI)
    soru = secilen["soru"]
    dogru_cevap = secilen["cevap"].lower()
    odul = secilen["odul"]

    embed = discord.Embed(
        title="🧠 Gaming Hub TR • Bilgi Yarışması",
        description=f"**Soru:** {soru}\n\n⏳ Cevaplamak için **20 saniyeniz** var!\n💰 Ödül: **{odul} Dinar**",
        color=discord.Color.purple()
    )
    await ctx.send(embed=embed)

    def check(m):
        return m.channel.id == ctx.channel.id and not m.author.bot and m.content.strip().lower() == dogru_cevap

    try:
        cevap_mesaji = await bot.wait_for("message", timeout=20.0, check=check)
        kazanan = get_user(cevap_mesaji.author.id)
        kazanan["bakiye"] += odul
        await ctx.send(
            f"🎉 Tebrikler {cevap_mesaji.author.mention}! Doğru cevap **{secilen['cevap'].title()}** idi.\n"
            f"💰 **+{odul} Dinar** hesabına eklendi! (Yeni bakiye: **{kazanan['bakiye']} Dinar**)"
        )
    except asyncio.TimeoutError:
        await ctx.send(f"⏰ Süre doldu! Doğru cevap **{secilen['cevap'].title()}** olacaktı.")

@quiz.error
async def quiz_error(ctx, error):
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(f"⏳ Yeni soru için `{round(error.retry_after, 1)}` saniye bekle!")

# ---------------------------------------------------------
# 17. TİCKET SİSTEMİ (!ticket-kur)
# ---------------------------------------------------------
class TicketCloseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Ticket Kapat", style=discord.ButtonStyle.red, emoji="🔒", custom_id="ticket_close_btn")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        has_role = any(role.id == TICKET_YETKILI_ROL_ID for role in interaction.user.roles)
        if not has_role and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("❌ Bu talebi sadece **yetkililer** kapatabilir!", ephemeral=True)
            return

        await interaction.response.send_message("🔒 Mesajlar log kanalına kaydediliyor ve ticket 3 saniye içinde kapatılıyor...")

        mesajlar = []
        async for msg in interaction.channel.history(limit=None, oldest_first=True):
            tarih = msg.created_at.strftime("%d.%m.%Y %H:%M")
            icerik = msg.content if msg.content else "[Ek / Embed / Görsel]"
            if msg.attachments:
                ek_linkleri = ", ".join(a.url for a in msg.attachments)
                icerik += f" | Ekler: {ek_linkleri}"
            mesajlar.append(f"[{tarih}] {msg.author} ({msg.author.id}): {icerik}")

        log_kanali = interaction.guild.get_channel(TICKET_LOG_KANAL_ID)
        if log_kanali:
            kayit_metni = "\n".join(mesajlar) if mesajlar else "Mesaj bulunamadı."
            dosya = discord.File(
                io.BytesIO(kayit_metni.encode("utf-8")),
                filename=f"{interaction.channel.name}-log.txt"
            )
            log_embed = discord.Embed(
                title="📁 Ticket Kapatıldı (Log Kaydı)",
                color=discord.Color.red(),
                timestamp=datetime.now()
            )
            log_embed.add_field(name="Kanal", value=interaction.channel.name, inline=True)
            log_embed.add_field(name="Kapatan Yetkili", value=interaction.user.mention, inline=True)
            log_embed.add_field(name="Toplam Mesaj", value=str(len(mesajlar)), inline=True)
            await log_kanali.send(embed=log_embed, file=dosya)

        await asyncio.sleep(3)
        await interaction.channel.delete()

class TicketLaunchView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Talep Oluştur",
        style=discord.ButtonStyle.blurple,
        emoji="<:gh:1588630681221865555>",
        custom_id="ticket_open_btn"
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = interaction.user

        kanal_adi = f"gh-{user.name.lower().replace(' ', '-')}"
        mevcut_kanal = discord.utils.get(guild.text_channels, name=kanal_adi)
        if mevcut_kanal:
            await interaction.response.send_message(
                f"❌ Zaten açık bir talebin var: {mevcut_kanal.mention}", ephemeral=True
            )
            return

        yetkili_rol = guild.get_role(TICKET_YETKILI_ROL_ID)
        kategori = guild.get_channel(TICKET_KATEGORI_ID) if TICKET_KATEGORI_ID else None

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        if yetkili_rol:
            overwrites[yetkili_rol] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        ticket_channel = await guild.create_text_channel(
            name=kanal_adi,
            category=kategori,
            overwrites=overwrites
        )

        embed = discord.Embed(
            title="<:gh:1588630681221865555> GH Destek Talebi",
            description=(
                f"Merhaba {user.mention}, destek talebin oluşturuldu!\n"
                f"Yetkililer en kısa sürede ilgilenecektir. Sorununu aşağıya yazabilirsin.\n\n"
                f"🔒 *Bu talebi yalnızca yetkililer kapatabilir.*"
            ),
            color=discord.Color.blue()
        )
        etiket = f"{user.mention}" + (f" | {yetkili_rol.mention}" if yetkili_rol else "")
        await ticket_channel.send(content=etiket, embed=embed, view=TicketCloseView())
        await interaction.response.send_message(
            f"✅ Destek talebin açıldı: {ticket_channel.mention}", ephemeral=True
        )

@bot.command(name="ticket-kur")
@commands.has_permissions(administrator=True)
async def ticket_kur(ctx):
    await ctx.message.delete()

    embed = discord.Embed(
        title="<:gh:1588630681221865555> GAMING HUB TR • DESTEK MERKEZİ",
        description=(
            "Sunucumuzla ilgili her türlü destek, şikayet, öneri ve yetkili başvurusu için "
            "aşağıdaki **Talep Oluştur** butonuna tıklayarak özel kanal açabilirsin.\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "📌 **Hangi Konularda Talep Açabilirsin?**\n"
            "• Şikayet & Kural İhlali Bildirimi\n"
            "• Öneri, İstek & İş Birliği\n"
            "• Teknik Destek & Bot Sorunları\n"
            "• Yetkili Başvurusu & Rol Sorunları\n\n"
            "⚠️ **ÖNEMLİ UYARI:**\n"
            "• Gereksiz yere veya trol amaçlı ticket açmak **uyarı / timeout** sebebidir.\n"
            "• Talebini açtıktan sonra sorununu tek mesajda net bir şekilde yaz.\n"
            "• Yetkilileri gereksiz yere etiketleme, en kısa sürede dönüş yapılır.\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        color=discord.Color.from_rgb(43, 45, 49)
    )
    embed.set_footer(text="Gaming Hub TR • 7/24 Destek Sistemi")
    await ctx.send(embed=embed, view=TicketLaunchView())

# ---------------------------------------------------------
# BOTU BAŞLATMA
# ---------------------------------------------------------
keep_alive()
TOKEN = os.getenv("DISCORD_TOKEN")
bot.run(TOKEN)
