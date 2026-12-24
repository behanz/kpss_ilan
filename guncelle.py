# İlan haberlerini Gemini ile özetler, yenilerini Telegram'dan gönderir
import html, json, os, re, time, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

RSS = "https://kamupersonelialimi.com/service/rss.php"
KAYIT = Path(__file__).resolve().parent / "ozetler.json"
MODEL = "gemini-3.5-flash-lite"

def kucuk(s):
    return s.replace("I", "ı").replace("İ", "i").lower()

def indir(url):  # bağlantı kurulamazsa üç kez dener
    istek = urllib.request.Request(url, headers={"User-Agent": "KisiselIlanTakip/1.0"})
    for deneme in range(3):
        try:
            with urllib.request.urlopen(istek, timeout=60) as c:
                return c.read()
        except OSError:
            if deneme == 2:
                raise
            time.sleep(20)

def post(url, veri, basliklar={}):
    istek = urllib.request.Request(url, data=json.dumps(veri).encode(),
        headers={"Content-Type": "application/json", **basliklar})
    with urllib.request.urlopen(istek, timeout=90) as c:
        return json.load(c)

def sayfa_metni(url):
    s = indir(url).decode("utf-8", "replace")
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    p = re.findall(r"<(?:p|li|h1|h2|h3|tr)\b[^>]*>(.*?)</(?:p|li|h1|h2|h3|tr)>", s, re.S | re.I)
    return "\n".join(" ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)).split()) for x in p)[:15000]

def ozetle(baslik, metin):
    istem = f"""Aşağıdaki haberi Türkçe özetle. Yalnızca metinde yazanı kullan, tahmin etme; yoksa "Belirtilmemiş" yaz.
taban_puan: başvuru için istenen en düşük puan. Menü ve reklam yazılarını yok say.
Personel alımı ilanı değilse ilan_mi false olsun. JSON biçimi:
{{"ilan_mi":true,"kurum":"bakanlık veya kurum","kontenjan":"","branslar":"","puan_turu":"","taban_puan":"","son_basvuru":"","sartlar":["her kadronun şartı ayrı madde, kadro adıyla"],"aciklama":"3-5 cümlelik geniş özet"}}
BAŞLIK: {baslik}
METİN:
{metin}"""
    c = post(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
             {"contents": [{"parts": [{"text": istem}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
             {"x-goog-api-key": os.environ["GEMINI_KEY"]})
    return json.loads(c["candidates"][0]["content"]["parts"][0]["text"])

def mesaj(o):
    return (f"📢 {o['kurum']}: {o['baslik']}\n\n{o['aciklama']}\n\n"
            f"Kontenjan: {o['kontenjan']}\nBranş: {o['branslar']}\nPuan türü: {o['puan_turu']}\n"
            f"Taban puan: {o['taban_puan']}\nSon başvuru: {o['son_basvuru']}\n\nŞartlar:\n"
            + "\n".join("• " + s for s in o["sartlar"]))[:3800] + f"\n\n{o['link']}"

def calistir():
    kayit = json.loads(KAYIT.read_text(encoding="utf-8")) if KAYIT.exists() else {}
    sayi = 0
    for oge in ET.fromstring(indir(RSS).strip()).iter("item"):
        baslik, link = oge.findtext("title", "").strip(), oge.findtext("link", "").strip()
        if link in kayit or not re.search(r"alım|alacak|alıyor", kucuk(baslik)):
            continue
        if sayi == 8:  # ücretsiz kotayı aşmamak için; kalanlar sonraki çalışmada
            break
        try:
            o = ozetle(baslik, sayfa_metni(link))
            o.update(baslik=baslik, link=link, zaman=time.time(), tarih=oge.findtext("pubDate", "")[:16])
            if o["ilan_mi"]:
                post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage",
                     {"chat_id": os.environ["TELEGRAM_CHAT"], "text": mesaj(o)})
        except Exception as hata:
            print("HATA:", baslik, hata)
            if not sayi:
                raise  # hiçbiri işlenemediyse Actions'ta kırmızı görünsün
            break
        kayit[link] = o
        KAYIT.write_text(json.dumps(kayit, ensure_ascii=False), encoding="utf-8")
        sayi += 1
        time.sleep(10)
    if not KAYIT.exists():
        KAYIT.write_text("{}", encoding="utf-8")

calistir()
