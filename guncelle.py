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
{{"ilan_mi":true,"ayrinti_var":true,"uygun_kadrolar":[{{"unvan":"","sart":"","lise_belli":true}}],"kurum":"bakanlık veya kurum","kontenjan":"","branslar":"","puan_turu":"","taban_puan":"","son_basvuru":"","sartlar":["her kadronun şartı ayrı madde, kadro adıyla"],"aciklama":"3-5 cümlelik geniş özet"}}
uygun_kadrolar: YALNIZCA şu unvanlardan olan ve meslek lisesi bilişim teknolojileri (yazılım) mezununun başvurabileceği kadrolar: "Destek Personeli", "Bilgisayar Teknisyeni", "Büro Personeli", "Bilgisayar İşletmeni", "Veri Hazırlama ve Kontrol İşletmeni". unvan alanına bu adlardan birini aynen yaz.
Ön lisans veya lisans (P93, P3) isteyen kadroları, başka bölüm şartı olanları ekleme. Unvan uyuyor ama öğrenim şartı yazmıyorsa ekle ve lise_belli false yap. Uyan yoksa boş liste ver.
ayrinti_var: metinde bu ilanın kadro ve başvuru şartları gerçekten yazıyorsa true, yalnızca başlık veya menü yazıları varsa false.
BAŞLIK: {baslik}
METİN:
{metin}"""
    c = post(f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
             {"contents": [{"parts": [{"text": istem}]}],
              "generationConfig": {"responseMimeType": "application/json"}},
             {"x-goog-api-key": os.environ["GEMINI_KEY"]})
    o = json.loads(c["candidates"][0]["content"]["parts"][0]["text"])
    if isinstance(o, list):  # cevap liste gelirse tek kayıtta birleştir
        if not o:
            return {"ilan_mi": False}
        kadro = [k for x in o for k in x.get("uygun_kadrolar") or []]
        o = dict(o[0], uygun_kadrolar=kadro, ilan_mi=any(x.get("ilan_mi") for x in o))
    return o

UNVANLAR = r"destek personeli|bilgisayar teknisyeni|büro personeli|bilgisayar işletmeni|veri hazırlama"

def kadrolar(o):
    return [k for k in o.get("uygun_kadrolar") or [] if re.search(UNVANLAR, kucuk(str(k.get("unvan"))))]

def suresi_gecti(o):
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(20\d\d)", str(o.get("son_basvuru")))
    return bool(m) and (int(m[3]), int(m[2]), int(m[1])) < time.localtime()[:3]

def kurum_adi(o):
    return re.sub(r"rektörlüğü|başkanlığı|genel müdürlüğü|t\.c\.|\W", "", kucuk(str(o.get("kurum"))))

def ayni(a, b):  # aynı kurum ve (aynı son gün veya aynı kontenjan)
    x, y = kurum_adi(a), kurum_adi(b)
    if not x or not y or not (x in y or y in x):
        return False
    gun = lambda o: str(o.get("son_basvuru")) if re.search(r"\d", str(o.get("son_basvuru"))) else None
    sayi = lambda o: re.sub(r"\D", "", str(o.get("kontenjan"))) or None
    return bool((gun(a) and gun(a) == gun(b)) or (sayi(a) and sayi(a) == sayi(b)))

def mesaj(o):
    satirlar = [f"• {k['unvan']}: {k.get('sart', '')}" + ("" if k.get("lise_belli") else " (ÖĞRENİM ŞARTINI KONTROL ET)")
                for k in kadrolar(o)]
    return (f"✅ {o['kurum']}\n\n" + "\n".join(satirlar) +
            f"\n\nToplam kontenjan: {o['kontenjan']}\nSon başvuru: {o['son_basvuru']}")[:3800] + f"\n\n{o['link']}"

def kaynak1():
    for oge in ET.fromstring(indir(RSS).strip()).iter("item"):
        baslik = oge.findtext("title", "").strip()
        if re.search(r"alım|alacak|alıyor", kucuk(baslik)) and not re.search(r"öğretim üyesi|öğretim elemanı|akademi", kucuk(baslik)):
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

def kaynak3():  # resmî Kariyer Kapısı beslemesi
    for oge in ET.fromstring(indir("https://kariyerkapisi.gov.tr/rss").strip()).iter("item"):
        yield oge.findtext("title", "").strip(), oge.findtext("link", "").strip(), oge.findtext("pubDate", "")[:16]

def tarayici_metni(url):  # sayfayı gerçek tarayıcıda açar, JavaScript yazıları doldurur
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        tarayici = p.chromium.launch()
        sayfa = tarayici.new_page()
        sayfa.goto(url, timeout=60000)
        try:
            sayfa.wait_for_load_state("networkidle", timeout=20000)
        except Exception:
            pass
        sayfa.wait_for_timeout(3000)
        metin = sayfa.inner_text("body")
        tarayici.close()
    print("Okunan karakter:", len(metin), url, metin)
    return metin[:15000]

def baslik_uygun(baslik):
    b = kucuk(baslik)
    return (bool(re.search(r"sözleşmeli personel|büro|destek|teknisyen|işletmen|veri hazırlama", b))
            and not re.search(r"bilişim personeli|öğretim|akadem|müfettiş|uzman|mühendis|gemi adamı|iptal", b))

def tum_metin(url):
    s = indir(url).decode("utf-8", "replace")
    s = re.sub(r"<(script|style|nav|footer|select)\b.*?</\1>", " ", s, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())[:15000]

def calistir():
    kayit = json.loads(KAYIT.read_text(encoding="utf-8")) if KAYIT.exists() else {}
    adaylar = []
    for kaynak, oku in ((kaynak1, sayfa_metni), (kaynak2, tum_metin), (kaynak3, tarayici_metni)):
        try:
            liste = [(b, l, t, oku) for b, l, t in kaynak() if l not in kayit or ("IlanDetay" in l and "tarayici" not in kayit[l])]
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
            if "IlanDetay" in link:
                o["tarayici"] = True
            if "IlanDetay" in link and not o.get("ayrinti_var"):
                o["ilan_mi"] = False  # detay okunamadı: tekrar karşılaştırmasına katma
                if baslik_uygun(baslik):
                    post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage",
                         {"chat_id": os.environ["TELEGRAM_CHAT"],
                          "text": f"❓ Kariyer Kapısı, şartları kontrol et\n{baslik}\n{link}"})
            if o["ilan_mi"] and kadrolar(o) and not suresi_gecti(o):
                if not any(v.get("ilan_mi") and ayni(v, o) for v in kayit.values()):
                    post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage",
                         {"chat_id": os.environ["TELEGRAM_CHAT"], "text": mesaj(o)})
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
