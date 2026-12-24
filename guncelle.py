# İlan haberlerini Gemini ile özetler, yenilerini Telegram'dan gönderir
import html, json, os, re, time, urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urljoin
from pathlib import Path

RSS = "https://kamupersonelialimi.com/service/rss.php"
KAYIT = Path(__file__).resolve().parent / "ozetler.json"
MODEL = "gemini-3.5-flash-lite"
SITE2 = "https://kamupersonelilani.com/"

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
Personel alımı ilanı değilse veya iptal ilanıysa ilan_mi false olsun.
son_basvuru biçimi GG.AA.YYYY olsun.
lise_durumu: en az bir kadroya lise/ortaöğretim mezunu başvurabiliyorsa "uygun"; tüm kadrolar ön lisans, lisans veya üstü istiyorsa "uygun_degil"; öğrenim şartı açık değilse veya emin değilsen "belirsiz".
Metinde ilan ayrıntısı yoksa (ör. üyelik istiyorsa) ilan_mi true, lise_durumu "belirsiz" olsun. JSON biçimi:
{{"ilan_mi":true,"lise_durumu":"","kurum":"bakanlık veya kurum","kontenjan":"","branslar":"","puan_turu":"","taban_puan":"","son_basvuru":"","sartlar":["her kadronun şartı ayrı madde, kadro adıyla"],"aciklama":"3-5 cümlelik geniş özet"}}
BAŞLIK: {baslik}
METİN:
{metin}"""
    c = post(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
             {"contents": [{"parts": [{"text": istem}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
             {"x-goog-api-key": os.environ["GEMINI_KEY"]})
    return json.loads(c["candidates"][0]["content"]["parts"][0]["text"])

def mesaj(o, tekrar):
    kisa = f"{o['kurum']}: {o['baslik']}\n{o['link']}"
    if tekrar:
        return "🔁 Daha önce bildirilmiş olabilir\n" + kisa
    if o.get("lise_durumu") == "uygun_degil":
        return "➖ Lise mezununa uygun görünmüyor\n" + kisa
    etiket = "✅ LİSE: UYGUN" if o.get("lise_durumu") == "uygun" else "❓ LİSE DURUMU BELİRSİZ, KONTROL ET"
    return (f"{etiket}\n{o['kurum']}: {o['baslik']}\n\n{o['aciklama']}\n\n"
            f"Kontenjan: {o['kontenjan']}\nBranş: {o['branslar']}\nPuan türü: {o['puan_turu']}\n"
            f"Taban puan: {o['taban_puan']}\nSon başvuru: {o['son_basvuru']}\n\nŞartlar:\n"
            + "\n".join("• " + x for x in o["sartlar"]))[:3800] + f"\n\n{o['link']}"

def anahtar(o):  # iki sitedeki aynı ilanı yakalamak için
    kurum = re.sub(r"rektörlüğü|başkanlığı|genel müdürlüğü|t\.c\.|\W", "", kucuk(str(o.get("kurum"))))
    return kurum, str(o.get("son_basvuru")), re.sub(r"\D", "", str(o.get("kontenjan")))

def kaynak1():
    for oge in ET.fromstring(indir(RSS).strip()).iter("item"):
        baslik = oge.findtext("title", "").strip()
        if re.search(r"alım|alacak|alıyor", kucuk(baslik)):
            yield baslik, oge.findtext("link", "").strip(), oge.findtext("pubDate", "")[:16]

def kaynak2():  # açık başvurular ilk sayfalarda, son güne göre sıralı
    for no in range(1, 5):
        s = indir(f"{SITE2}index.php?sayfa={no}").decode("utf-8", "replace")
        for m in re.finditer(r"""<a\b[^>]*href=["']([^"']*detay\.php\?slug=[^"']+)["'][^>]*>(.*?)</a>""", s, re.S):
            yazi = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m[2])).split())
            if yazi and "Görüntüle" not in yazi and "iptal" not in kucuk(yazi):
                kurum = re.findall(r"<h4[^>]*>(.*?)</h4>", s[:m.start()], re.S)
                ad = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", kurum[-1])).split()) if kurum else ""
                yield f"{ad}: {yazi}", urljoin(SITE2, html.unescape(m[1])), ""
        time.sleep(2)

def tum_metin(url):
    s = indir(url).decode("utf-8", "replace")
    s = re.sub(r"<(script|style|nav|footer|select)\b.*?</\1>", " ", s, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())[:15000]

def calistir():
    kayit = json.loads(KAYIT.read_text(encoding="utf-8")) if KAYIT.exists() else {}
    adaylar = []
    for kaynak, oku in ((kaynak1, sayfa_metni), (kaynak2, tum_metin)):
        try:
            liste = [(b, l, t, oku) for b, l, t in kaynak() if l not in kayit]
            print(kaynak.__name__, len(liste), "işlenmemiş ilan")
            adaylar.append(liste[:8])
        except Exception as hata:
            print("HATA:", kaynak.__name__, hata)
    # iki kaynaktan sırayla al, çalışma başına en fazla 8
    sira = [l[i] for i in range(8) for l in adaylar if i < len(l)][:8]
    sayi = hatalar = 0
    for baslik, link, tarih, oku in sira:
        try:
            o = ozetle(baslik, oku(link))
            o.update(baslik=baslik, link=link, zaman=time.time(), tarih=tarih)
            if o["ilan_mi"]:
                tekrar = any(v.get("ilan_mi") and anahtar(v) == anahtar(o) for v in kayit.values())
                post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage",
                     {"chat_id": os.environ["TELEGRAM_CHAT"], "text": mesaj(o, tekrar)})
        except Exception as hata:
            print("HATA:", baslik, hata)
            hatalar += 1
            if hatalar == 3:
                break
            continue
        kayit[link] = o
        KAYIT.write_text(json.dumps(kayit, ensure_ascii=False), encoding="utf-8")
        sayi += 1
        time.sleep(10)
    if hatalar and not sayi:
        raise SystemExit("Hiçbir ilan işlenemedi")
    if not KAYIT.exists():
        KAYIT.write_text("{}", encoding="utf-8")

calistir()
