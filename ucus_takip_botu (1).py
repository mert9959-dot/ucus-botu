"""
✈️ Ağrı → İzmir Uçuş Fiyat Takip Botu
3 tarih takibi | 12 saatte bir kontrol | SerpAPI
"""

import os
import requests
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

# ─── AYARLAR ──────────────────────────────────────────────────────────────────

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "BURAYA_TOKEN_YAZIN")
SERPAPI_KEY    = os.environ.get("SERPAPI_KEY", "")

KALKIS       = "AJI"
VARIS        = "ADB"
TARIHLER     = ["2026-06-26", "2026-06-27", "2026-06-28"]
YOLCU_SAYISI = 1

# 12 saat = 43200 saniye → günde 2 kontrol
CHECK_INTERVAL = 43200

HEDEF_FIYAT = 3200
TR_ZONE     = ZoneInfo("Europe/Istanbul")

# ─── LOGGING ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger(__name__)

# ─── FİYAT FONKSİYONLARI ─────────────────────────────────────────────────────

def get_fiyat(tarih: str) -> dict:
    """Belirli bir tarih için fiyat çeker."""
    if not SERPAPI_KEY:
        return get_simulated_price(tarih)
    try:
        params = {
            "engine":        "google_flights",
            "departure_id":  KALKIS,
            "arrival_id":    VARIS,
            "outbound_date": tarih,
            "adults":        str(YOLCU_SAYISI),
            "type":          "2",
            "currency":      "TRY",
            "hl":            "tr",
            "api_key":       SERPAPI_KEY,
        }
        r = requests.get("https://serpapi.com/search", params=params, timeout=15)
        r.raise_for_status()
        data = r.json()

        ucuslar = data.get("best_flights", []) or data.get("other_flights", [])
        if not ucuslar:
            return get_simulated_price(tarih)

        fiyat_listesi = []
        for ucus in ucuslar:
            fiyat = ucus.get("price")
            if fiyat:
                flights  = ucus.get("flights", [])
                havayolu = flights[0].get("airline", "?") if flights else "?"
                fiyat_listesi.append({"havayolu": havayolu, "fiyat": int(fiyat)})

        if not fiyat_listesi:
            return get_simulated_price(tarih)

        fiyat_listesi.sort(key=lambda x: x["fiyat"])
        en_ucuz = fiyat_listesi[0]

        tum_fiyatlar = {}
        for f in fiyat_listesi[:4]:
            hw = f["havayolu"]
            if hw not in tum_fiyatlar:
                tum_fiyatlar[hw] = f["fiyat"]

        return {
            "tarih":       tarih,
            "fiyat":       en_ucuz["fiyat"],
            "havayolu":    en_ucuz["havayolu"],
            "tumFiyatlar": tum_fiyatlar,
            "kaynak":      "gercek"
        }

    except Exception as e:
        log.error(f"SerpAPI hatası ({tarih}): {e}")
        return get_simulated_price(tarih)


def get_simulated_price(tarih: str) -> dict:
    import random
    havayollari = {"THY": 3800, "Pegasus": 3200, "SunExpress": 3000}
    sonuclar = {
        hw: int(baz * (1 + random.uniform(-0.10, 0.10)))
        for hw, baz in havayollari.items()
    }
    en_ucuz = min(sonuclar, key=sonuclar.get)
    return {
        "tarih":       tarih,
        "fiyat":       sonuclar[en_ucuz],
        "havayolu":    en_ucuz,
        "tumFiyatlar": sonuclar,
        "kaynak":      "demo"
    }

# ─── BOT DURUMU ───────────────────────────────────────────────────────────────

class BotDurumu:
    def __init__(self):
        self.aktif_kullanicilar: set[int]            = set()
        self.son_fiyatlar:       dict[str, int]      = {}  # "kullanici_tarih" → fiyat
        self.ortak_job_basladi:  bool                = False

durum = BotDurumu()

IMZA = ""

# ─── MESAJ OLUŞTURMA ──────────────────────────────────────────────────────────

def tarih_formatla(tarih: str) -> str:
    """2026-06-26 → 26 Haziran Cuma"""
    gunler = ["Pazartesi","Salı","Çarşamba","Perşembe","Cuma","Cumartesi","Pazar"]
    aylar  = ["","Ocak","Şubat","Mart","Nisan","Mayıs","Haziran",
               "Temmuz","Ağustos","Eylül","Ekim","Kasım","Aralık"]
    d   = datetime.strptime(tarih, "%Y-%m-%d")
    gun = gunler[d.weekday()]
    return f"{d.day} {aylar[d.month]} {gun}"


def rapor_mesaji_olustur(sonuclar: list[dict]) -> str:
    """3 tarihin fiyatlarını tek mesajda birleştirir."""
    kaynak_str = "🌐 Google Flights" if any(s["kaynak"] == "gercek" for s in sonuclar) else "📡 Demo"
    saat       = datetime.now(TR_ZONE).strftime("%H:%M")

    satirlar = []
    for s in sonuclar:
        tarih_str = tarih_formatla(s["tarih"])
        fiyat     = s["fiyat"]
        havayolu  = s["havayolu"]

        hedef = " 🔔" if fiyat <= HEDEF_FIYAT else ""
        satirlar.append(
            f"📅 *{tarih_str}*\n"
            f"   🏆 {havayolu} — *{fiyat:,} TL*{hedef}"
        )

        for hw, f in sorted(s["tumFiyatlar"].items(), key=lambda x: x[1]):
            if hw != havayolu:
                satirlar.append(f"   ✈️ {hw}: {f:,} TL")

    mesaj = (
        f"✈️ *Ağrı (AJI) → İzmir (ADB)*\n"
        f"👤 {YOLCU_SAYISI} yolcu\n"
        f"━━━━━━━━━━━━━━━━━\n"
        + "\n".join(satirlar) +
        f"\n━━━━━━━━━━━━━━━━━\n"
        f"🕐 {saat} | {kaynak_str}"
        f"{IMZA}"
    )
    return mesaj

# ─── TELEGRAM KOMUTLARI ───────────────────────────────────────────────────────

KOMUTLAR = (
    "\n\n📋 *Komutlar:*\n"
    "/start — Ana menüyü aç\n"
    "/dur — Takibi durdur\n"
    "/durum — Özet rapor\n\n"
    "✅ *Takibi Başlat* — 12 saatte bir otomatik bildirim\n"
    "📊 *Şu Anki Fiyatlar* — Hemen 3 tarihi kontrol et"
)

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    isim = update.effective_user.first_name
    klavye = [
        [InlineKeyboardButton("✅ Takibi Başlat", callback_data="baslat")],
        [InlineKeyboardButton("📊 Şu Anki Fiyatlar", callback_data="simdi")],
    ]
    tarih_listesi = "\n".join(f"  • {tarih_formatla(t)}" for t in TARIHLER)
    await update.message.reply_text(
        f"Merhaba {isim}! 👋\n\n"
        f"✈️ *Uçuş Fiyat Takip Botu*\n\n"
        f"📍 Güzergah: *Ağrı → İzmir*\n"
        f"📅 Takip edilen tarihler:\n{tarih_listesi}\n"
        f"👤 Yolcu: *{YOLCU_SAYISI} kişi*\n"
        f"🎯 Hedef fiyat: *{HEDEF_FIYAT:,} TL ve altı*\n"
        f"⏱ Kontrol: *12 saatte bir*"
        f"{KOMUTLAR}"
        f"{IMZA}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(klavye)
    )

async def button_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query        = update.callback_query
    await query.answer()
    kullanici_id = query.from_user.id

    if query.data == "baslat":
        if kullanici_id in durum.aktif_kullanicilar:
            await query.edit_message_text("⚠️ Takip zaten aktif! Durdurmak için /dur yaz.")
            return

        durum.aktif_kullanicilar.add(kullanici_id)

        if not durum.ortak_job_basladi:
            ctx.job_queue.run_repeating(
                ortak_kontrol,
                interval=CHECK_INTERVAL,
                first=5,
                name="ortak_takip",
            )
            durum.ortak_job_basladi = True

        await query.edit_message_text(
            f"✅ *Takip başlatıldı!*\n\n"
            f"Her *12 saatte bir* 3 tarihin fiyatını göndereceğim.\n"
            f"Durdurmak için: /dur"
            f"{IMZA}",
            parse_mode="Markdown"
        )
        log.info(f"Kullanıcı eklendi: {kullanici_id}")

    elif query.data == "simdi":
        await query.edit_message_text("🔍 3 tarih kontrol ediliyor...")
        sonuclar = [get_fiyat(t) for t in TARIHLER]
        mesaj    = rapor_mesaji_olustur(sonuclar)
        await ctx.bot.send_message(kullanici_id, mesaj, parse_mode="Markdown")

async def dur(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    kullanici_id = update.effective_user.id
    if kullanici_id not in durum.aktif_kullanicilar:
        await update.message.reply_text(f"Zaten aktif takip yok.\n\nBaşlatmak için /start yaz.{IMZA}")
        return

    durum.aktif_kullanicilar.discard(kullanici_id)

    if not durum.aktif_kullanicilar:
        for job in ctx.job_queue.get_jobs_by_name("ortak_takip"):
            job.schedule_removal()
        durum.ortak_job_basladi = False

    await update.message.reply_text(
        f"⛔ Takip durduruldu.\n\nYeniden başlatmak için /start yaz.{IMZA}"
    )

async def durum_komut(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    kullanici_id = update.effective_user.id
    aktif        = kullanici_id in durum.aktif_kullanicilar
    await update.message.reply_text(
        f"📊 *Durum Raporu*\n\n"
        f"Takip: {'🟢 Aktif' if aktif else '🔴 Pasif'}\n"
        f"Aktif kullanıcı: {len(durum.aktif_kullanicilar)} kişi\n"
        f"Güzergah: Ağrı → İzmir\n"
        f"Tarihler: {', '.join(tarih_formatla(t) for t in TARIHLER)}\n"
        f"Hedef fiyat: {HEDEF_FIYAT:,} TL\n"
        f"Kontrol aralığı: 12 saat"
        f"{IMZA}",
        parse_mode="Markdown"
    )

# ─── ORTAK OTOMATİK KONTROL ───────────────────────────────────────────────────

async def ortak_kontrol(ctx: ContextTypes.DEFAULT_TYPE):
    if not durum.aktif_kullanicilar:
        return
    try:
        sonuclar = [get_fiyat(t) for t in TARIHLER]
        mesaj    = rapor_mesaji_olustur(sonuclar)
        log.info(f"Ortak kontrol → {len(durum.aktif_kullanicilar)} kullanıcı")
        for kullanici_id in list(durum.aktif_kullanicilar):
            await ctx.bot.send_message(kullanici_id, mesaj, parse_mode="Markdown")
    except Exception as e:
        log.error(f"Ortak kontrol hatası: {e}")

# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    if TELEGRAM_TOKEN == "BURAYA_TOKEN_YAZIN":
        print("❌ HATA: TELEGRAM_TOKEN ayarlanmamış!")
        return
    if not SERPAPI_KEY:
        print("⚠️ UYARI: SERPAPI_KEY yok, demo modda çalışıyor.")

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start",  start))
    app.add_handler(CommandHandler("dur",    dur))
    app.add_handler(CommandHandler("durum",  durum_komut))
    app.add_handler(CallbackQueryHandler(button_handler))

    log.info("✈️ Bot başlatıldı! Ağrı→İzmir | 3 tarih | 12 saatte bir")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
