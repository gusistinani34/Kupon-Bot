# Kupon Bot — Sanal Futbol Kupon Tahmin Sistemi (Tam Teknik Dokümantasyon)

> **UYARI:** Bu proje **tamamen sanal / paper trading** ve **eğlence + öğrenim** amaçlıdır. Gerçek bahis oynamaz, para yatırmaz, bahis hesabına bağlanmaz, ücretsiz API/abonelik kullanmaz ve **yatırım/bahis tavsiyesi değildir**. Model bir olasılık tahminidir; kesin sonuç değildir. Geçmiş performans geleceği garanti etmez. Gerçek parayla bahis oynamayın. Bu proje yalnızca yazılım geliştirme, veri analizi ve modelleme pratiği için açık kaynak olarak paylaşılmıştır.

**Sürüm:** 2.1.0 | **Python:** 3.11+ | **Platform:** Windows/Linux/macOS | **Lisans:** MIT (eğitim/araştırma amaçlı)

> **Geliştirme notu:** Bu proje **Claude** ve **Kilo AI** desteğiyle kodlanmıştır. Amaç ticari bir bahis sistemi üretmek değil; futbol verisiyle olasılık modelleme, filtreleme ve kupon kurma mantığını öğrenmek/tecrübe etmek için bir açık kaynak çalışmasıdır. Katkılar ve geri bildirimler memnuniyetle karşılanır.

Bu doküman sistemin **ne yaptığını, nasıl çalıştığını, her modülün işlevini, algoritmanın matematiğini, veri akışını, veritabanı şemasını, yapılandırmayı, arayüzleri, backtest'i, kod seviyesi API'leri, genişletme noktalarını, performans profillerini ve en önemlisi eksik/zayıf yönlerini** en ince detayına kadar anlatır.

---

## İçindekiler
1. [Sistem ne yapar? (yüksek seviye)](#1-sistem-ne-yapar-yüksek-seviye)
2. [Genel mimari ve katmanlar](#2-genel-mimari-ve-katmanlar)
3. [Veri akışı (uçtan uca)](#3-veri-akışı-uçtan-uca)
4. [Veri kaynağı ve önbellek](#4-veri-kaynağı-ve-önbellek)
5. [Model matematiği (en ince detay)](#5-model-matematiği-en-ince-detay)
6. [Piyasalar (markets)](#6-piyasalar-markets)
7. [Aday üretimi ve kupon seçimi](#7-aday-üretimi-ve-kupon-seçimi)
8. [Kasa yönetimi (bankroll)](#8-kasa-yönetimi-bankroll)
9. [Sonuçlandırma (settlement)](#9-sonuçlandırma-settlement)
10. [Backtest ve kalibrasyon](#10-backtest-ve-kalibrasyon)
11. [Veritabanı şeması ve bütünlük](#11-veritabanı-şeması-ve-bütünlük)
12. [Komut satırı (CLI)](#12-komut-satırı-cli)
13. [Masaüstü arayüzü (Tkinter GUI)](#13-masaüstü-arayüzü-tkinter-gui)
14. [Streamlit arayüzü](#14-streamlit-arayüzü)
15. [Zamanlayıcı (daemon)](#15-zamanlayıcı-daemon)
16. [`.exe` üretimi](#16-exe-üretimi)
17. [Yapılandırma (config.toml) referansı](#17-yapılandırma-configtoml-referansı)
18. [Ligler ve takımlar](#18-ligler-ve-takımlar)
19. [Testler](#19-testler)
20. [Kod seviyesi API referansı](#20-kod-seviyesi-api-referansı)
21. [Genişletme noktaları (extension points)](#21-genişletme-noktaları-extension-points)
22. [Performans profilleri](#22-performans-profilleri)
23. [Geliştirme iş akışı](#23-geliştirme-iş-akışı)
24. [Eksik yönler, zayıflıklar ve eleştiriler](#24-eksik-yönler-zayıflıklar-ve-eleştiriler)
25. [Öneri ve yol haritası](#25-öneri-ve-yol-haritası)
26. [Sorun giderme](#26-sorun-giderme)
27. [Dosya ağacı](#27-dosya-ağacı)

---

## 1. Sistem ne yapar? (yüksek seviye)

Kupon Bot, ücretsiz futbol verisiyle **maç olasılıkları üreten**, bu olasılıkları **filtreleyen**, **2-3 maçlık sanal kupon kuran**, kuponu **kasa defterine işleyen**, maç bitince **sonucu çekip kuponu sonuçlandıran** ve tüm bunları **istatistik + backtest** ile takip eden bir sistemdir.

Kısaca:
- **Veri:** `football-data.co.uk` ücretsiz CSV (API anahtarı/kota yok).
- **Model:** Elo + Poisson/Dixon-Coles + form/ev-deplasman/dinlenme.
- **Piyasalar:** 1X2, Çifte Şans, KG, Alt/Üst (1.5/2.5/3.5), gol aralıkları, takım toplamları, kombine, yarı/İY-MS (aynı skor matrisinden).
- **Kupon:** 2-3 maç, aynı ligden en fazla 1 seçim, oran tabanlı sert filtreler.
- **Kasa:** Sanal kasa (başlangıç 2000 TL), bahis = kasanın %5'i.
- **Arayüz:** Tkinter masaüstü + Streamlit web + CLI.
- **Paketleme:** Tek dosyalık `KuponBot.exe`.

---

## 2. Genel mimari ve katmanlar

```
┌─────────────────────────────────────────────────────────────┐
│  ARAYÜZ KATMANI                                             │
│   gui.py (Tkinter)   app.py (Streamlit)   main.py (CLI)     │
└───────────────┬─────────────────────────────────────────────┘
                │ ortak servis çağrıları
┌───────────────▼─────────────────────────────────────────────┐
│  SERVİS KATMANI (kupon/)                                    │
│   generate.py  settlement.py  backtest.py  stats.py         │
└───────────────┬─────────────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────────────┐
│  STRATEJİ KATMANI (kupon/strategy/)                         │
│   coupon.py (aday+kupon)  filters.py (oran/value)           │
│   bankroll.py (bahis tutarı)                                │
└───────────────┬─────────────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────────────┐
│  MODEL KATMANI (kupon/engine/)                              │
│   ratings.py (lig modeli)  elo.py  poisson.py  predictor.py │
└───────────────┬─────────────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────────────┐
│  VERİ KATMANI (kupon/data/)                                 │
│   football_data_uk.py  cache.py  fallback_results.py base.py│
└───────────────┬─────────────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────────────┐
│  KALICI KATMAN                                             │
│   db.py (SQLite)  model_store.py (pickle)  calibration.py   │
│   config.py  leagues.py  teams.py  markets.py  utils.py     │
└─────────────────────────────────────────────────────────────┘
```

**Katmanların sorumluluğu:**
- **Arayüz:** Kullanıcı etkileşimi; hesaplama/yazma işlerini worker thread'de çalıştırır, ana thread donmaz.
- **Servis:** İş akışlarını koordine eder (üret, sonuçlandır, backtest, istatistik).
- **Strateji:** Saf fonksiyonlar — filtreleme, aday sıralama, kupon seçimi, bahis kararı.
- **Model:** Takım güçleri, gol beklentisi (lambda), skor matrisi, piyasa olasılıkları.
- **Veri:** CSV indirme, cache, fallback kaynaklar.
- **Kalıcı:** SQLite (kuponlar, seçimler, kasa, olaylar, tahminler), pickle (model durumu), JSON (kalibrasyon).

---

## 3. Veri akışı (uçtan uca)

### Günlük kupon üretimi (`generate` / "KUPON YAP")
1. **Bekleyenleri hızlı settle et** (varsa) — `_quick_settle`.
2. **Fikstürleri indir/cache'le** — `provider.get_fixtures()` → `fixtures.csv`.
3. **Geçmiş sezonları indir/cache'le** — `provider.get_results(seasons)` (4 sezon × 15 lig).
4. **Filtrele:** bugüne ait, başlamamış (kickoff > now+5dk), ilgili liglerde, zaten tamamlanmamış, aynı gün kullanılmamış maçlar.
5. **Modeli güncelle:** `update_models()` — görülmemiş maçları artımlı işle, `model_state.pkl`'e kaydet.
6. **Tahmin et:** her maç için `Predictor.predict()` → lambda + piyasa olasılıkları.
7. **Güvenilirlik:** lig ≥20 maç, takım ≥3 maç, ev/deplasman verisi var mı?
8. **Kalibrasyon kapısı:** `blocked_markets()` — ECE eşiği aşan piyasaları kapat.
9. **Aday üret:** `build_candidates()` — gerçek/tahmini oran, min_odds, max_leg_odds, p_final, min_value filtreleri.
10. **Kupon seç:** `select_coupon()` — skor sıralaması, lig çeşitliliği, 2-3 maç, toplam oran sınırı.
11. **Bahis kararı:** `decide_stake()` — kasanın %5'i, min 1 TL.
12. **Kaydet:** `insert_coupon()` — kupon + seçimler + kasa ledger'ı tek transaction; snapshot'lar immutable.
13. **Tahminleri yaz:** `add_predictions()` — günün tüm model çıktıları (UI'da gösterim).

### Canlı kupon (`generate-live` / "CANLI MAÇLARA KUPON YAP")
- Aynı akış, ama maç filtresi: **kickoff son `strict_window_minutes` (15 dk) içinde geçmiş** ve sonucu gelmemiş.
- Gerçek canlı oran/skor yoktur; **maç öncesi oran** kullanılır (UI'da dürüstçe yazılır).
- Aynı maç ikinci kuponda kullanılmaz; günde birden fazla canlı kupon olabilir.

### Sonuçlandırma (`settle` / "Sonuçları Güncelle")
1. Bekleyen kuponların bekleyen seçimlerini topla.
2. İlgili sezonları (sezon + önceki sezon) ve ligleri belirle, sadece o CSV'leri yenile.
3. Maçı eşleştir: **tarih ±1 gün + normalize takım adı + fuzzy eşik (92)**.
4. Eşleşmezse **ESPN** (skor JSON), sonra **TheSportsDB** fallback.
5. `market_won()` ile seçimi değerlendir (tuttu/yattı/bilinmiyor).
6. Sonuç yoksa ve **3 gün geçtiyse void** (oran 1), değilse "beklemede" notu yaz.
7. Tüm bacaklar sonuçlanınca kuponu kapat, ödemeyi ledger'a yaz (idempotent).

---

## 4. Veri kaynağı ve önbellek

### Kaynak
- **Fikstür:** `https://www.football-data.co.uk/fixtures.csv`
- **Sezon sonuçları:** `https://www.football-data.co.uk/mmz4281/{sezon}/{lig}.csv`
- Anahtar/kota/abonelik **yok**.

### Cache (`kupon/data/cache.py` — `DiskCache`)
- Aynı dosya **TTL dolmadan indirilmez** (fixtures 0.5 sa, sezon 1 sa; geçmiş sezonlar statik → `static_season_no_refresh` ile bir kez).
- **Host başına hafif rate limit** (0.5 sn), dosyalar arası **paralel** indirme (`ThreadPoolExecutor`, `max_workers=5`).
- **ETag / If-Modified-Since** → 304 dönerse cache korunur.
- **Geçici hata** (429/5xx, timeout) → eski cache'e düşer.
- **Birincil kaynak engellenirse** → anahtarsız okuyucu fallback `https://r.jina.ai/http://...` (önce doğrudan denenir, sadece başarısız olursa).
- İptal desteği: `cancel_event` ile güvenli noktada durur.

### Yedek sonuç kaynakları (`fallback_results.py`)
- **ESPN scoreboard JSON** (lig slug: eng.1, tur.1, esp.1, ita.1, ger.1, fra.1 …).
- **TheSportsDB** günlük olaylar (tek seçim için).
- Her ikisi de **anahtarsız/ücretsiz**; sadece birincil kaynak maçı içermiyorsa denenir.

### Kapsanan oranlar
- Ücretsiz kaynakta **yalnızca MS1, MSX, MS2, O25, U25** gerçek oran vardır.
- **KG, H15, A15 ve diğerleri** modelde hesaplanır ama **otomatik kupona girmez** (oran yok). Manuel kuponda kendi oranınızla takip edilir.

---

## 5. Model matematiği (en ince detay)

Her lig için ayrı bir `LeagueModel` tutulur (`kupon/engine/ratings.py`). Model **artımlı** güncellenir: her maçta Elo ve takım istatistikleri işlenir.

### 5.1 Elo (`elo.py`)
- Başlangıç 1500, `K=20`, ev sahibi avantajı `+60`.
- Beklenen ev sahibi skoru: `E = 1 / (1 + 10^(-(R_ev + 60 - R_dep)/400))`.
- Gol farkı çarpanı: 1 fark → 1.0; 2 fark → 1.5; ≥3 → `(11+fark)/8`.
- `Δ = K * çarpan * (gerçek - beklenen)`; ev +Δ, dep -Δ.
- **Sezon geçişinde** ratingler ortalamaya çekilir (`season_regression=0.25`).

### 5.2 Lig ortalamaları (`_league_averages`)
- Tarih bazlı **yarı-ömürlü ağırlık** (half-life 365 gün): `w = 0.5^(age/365)`.
- Ağırlıklı ev/deplasman gol ortalamaları; `[0.6, 2.8]` aralığına kırpılır.
- Veri yoksa varsayılan `1.35 / 1.15`.

### 5.3 Takım formu / ev-deplasman (`_weighted_venue_stats`)
- Son `max_form_matches=10` maç, **half-life 120 gün** ağırlıklı.
- Takımın evinde attığı/yediği, deplasmanda attığı/yediği ayrı hesaplanır.

### 5.4 Hücum/savunma gücü (shrinkage)
- Oranlar lig ortalamasına bölünür, **shrinkage** uygulanır: `w = n/(n+k)`, `k=4`.
- `lambda_ev = lig_ev_ort * hücum_ev * savunma_dep`
- `lambda_dep = lig_dep_ort * hücum_dep * savunma_ev`

### 5.5 Dinlenme ve Elo düzeltmesi
- **Dinlenme çarpanı:** `min(1.02, 0.90 + 0.015*gün)` (max 0.5).
- **Elo çarpanı:** `exp(0.001 * Elo_farkı)`, `[0.70, 1.40]` aralığına kırpılır; `lambda_ev *= çarpan`, `lambda_dep /= çarpan`.
- `lambda` değerleri `[0.20, 4.00]` aralığına kırpılır.

### 5.6 Skor matrisi — Dixon-Coles (`poisson.py`)
- Ev ve deplasman golleri bağımsız Poisson; **düşük skor düzeltmesi** `tau`:
  - `tau[0,0] = 1 - λ_ev·λ_dep·ρ`
  - `tau[0,1] = 1 + λ_ev·ρ`
  - `tau[1,0] = 1 + λ_dep·ρ`
  - `tau[1,1] = 1 - ρ`
  - `ρ = -0.08`, `max_goals = 10`.
- Matris normalize edilir → **her hücre bir skorun olasılığı**.

### 5.7 Piyasa olasılıkları
- Tüm piyasalar **aynı ortak skor matrisinden** türetilir (korele kombinelerde çarpma yapılmaz, matris üzerinden hesaplanır).
- **Yarı modeli:** 1. yarı gol payı lig verisinden shrinkage ile (`half_shrinkage_k=20`), varsayılan 0.45, `[0.30, 0.60]` aralığı. 1Y/2Y skorları bağımsız varsayılır → HT/SH/HTFT/iki-yarı piyasaları.

### 5.8 Güvenilirlik
`prediction.reliable` yalnızca:
- Ligde ≥20 maç, takımda ≥`min_team_matches(3)` maç, ilgili ev/deplasman verisi varsa `True`.
- Aksi halde gerekçe notu (`reliability_note`) yazılır ve aday üretimine **girmez**.

### 5.9 Model durumu (`model_store.py`)
- `model_state.pkl` içinde `seen` (görülen maçlar) + `models` (lig modelleri) saklanır.
- İkinci çalıştırmada tüm geçmiş yeniden işlenmez; sadece yeni maçlar eklenir → **hız**.

---

## 6. Piyasalar (markets)

`kupon/markets.py` iki liste tutar:
- **`MARKETS`** (otomatik kupona girebilecek piyasalar): 1X2, Çifte Şans (1X/12/X2), Alt/Üst (0.5/1.5/2.5/3.5/4.5), KG Var/Yok, takım toplamları (Ev/Dep 0.5/1.5/2.5/3.5 Üst-Alt), maç sonucu+KG kombinasyonları, ilk yarı ve ikinci yarı sonuçları (1/X/2, 1X/12/X2, alt/üst), iki yarıda da alt/üst, HT/FT (9 sonuç), gol aralıkları (0-1/2-3/4-5/6+), gol tek/çift,Penaltı (deneysel).
- **`ALL_MARKETS`** (tüm etiketli piyasalar): yukarıdakilerin tamamı + UI gösterim etiketleri.

`market_won(market, ev, dep, ev_ht, dep_ht)`:
- Final skoruna bağlı piyasalar direkt hesaplanır.
- **Yarı skoru gerektiren** piyasalarda yarı skoru yoksa `None` döner → "hesaplanamadı" (beklemede kalır).
- Bilinmeyen piyasada `ValueError`.

---

## 7. Aday üretimi ve kupon seçimi

### 7.1 Aday (`strategy/coupon.py::build_candidates`)
Her güvenilir tahmin × her piyasa için:
1. **Oran kaynağı:** gerçek oran varsa `gercek`; yoksa `estimate_odds()` ile `tahmini`. Tahmini oranlı secimler otomatik kupona girer (`allow_estimated_in_coupon = false` — varsayılan kapalı; `config.toml`'da `true` yapılırsa açılır).
2. `passes_min_odds`: oran ≥ `min_odds(1.15)` **şart** (altı ASLA girmez).
3. Oran ≤ `max_leg_odds` (mod: 2.00/2.40/2.80/3.00).
4. **p_final hesabı:**
   - Gerçek oran varsa: `p_final = w*model + (1-w)*piyasa` (`piyasa = 1/oran`, vig'li).
   - Tahmini oranda: `p_final = model`.
   - `w = model_weight` (varsayılan 0.40; mod: 0.70/0.55/0.45/0.40).
5. `p_final ≥ min_final_prob` (0.42; mod: 0.55/0.45/0.40/0.38).
6. `passes_value`: `p_final * oran ≥ min_value` (1.03; mod: 1.08/1.04/1.02/1.01).
7. Adaya `value = p_final*oran`, `edge = value-1`, gerekçe metni eklenir.
8. Adaylar `value`'a göre azalan sıralanır.

### 7.2 Kupon seçimi (`select_coupon`)
- `remaining` = tüm adaylar (gerçek + tahmini oranlı).
- Döngü: en yüksek **skorlu** adayı seç; aynı maç tekrar yok, toplam oran ≤`hard_max_total_odds(8.0)`. Lig kısıtlaması yok (aynı ligden birden fazla secim olabilir).
- **Skor** = `value` + lig bonusu (Tier1 +0.03, Tier2 +0.01/-0.02) + büyük maç +0.02 − tahmini oran −0.05 − toplam oran aşımı −0.10.
- `min_legs`'e ulaşmazsa kupon **üretilmez** (boş liste). `min_legs` mod bazlıdır (garanti 1, dengeli 1, agresif 2, nominal 1).
- Seçim finalde maça/saate göre sıralanır.

### 7.3 Kupon modları (`generate.py::MODE_FILTERS`)
| Mod | min_final_prob | min_value | max_leg_odds | model_weight | max_legs |
|---|---|---|---|---|---|
| **garanti** | 0.55 | 1.08 | 2.00 | 0.70 | 2 |
| **dengeli** (varsayılan) | 0.45 | 1.04 | 2.40 | 0.55 | 3 |
| **agresif** | 0.40 | 1.02 | 2.80 | 0.45 | 3 |
| **nominal** | 0.38 | 1.01 | 3.00 | 0.40 | 3 |

> Not: Bu değerler `generate.py::MODE_FILTERS` içindedir ve `config.toml`'daki `[filters.<mod>]` bölümlerinin üzerine yazar. `config.toml` değiştirilse bile kod varsayılanları geçerlidir.

---

## 8. Kasa yönetimi (bankroll)

`strategy/bankroll.py`:
- **Bahis = kasanın %5'i** (`stake_pct=0.05`), yuvarlanmış, **min 1 TL**.
- Bahis, kasadan büyükse reddedilir; min altındaysa kupon üretilmez.
- Kasa ≤`low_bankroll_warn(200)` ise uyarı üretilir.
- **Kasa bakiyesi = başlangıç kasası + tüm ledger hareketleri toplamı** (ledger değiştirilemez/silinemez).
- Kupon oluşunca bahis **düşülür**, sonuçlanınca ödeme **eklenir** (idempotent).

---

## 9. Sonuçlandırma (settlement)

`settlement.py`:
- **Maç eşleştirme** (`_find_match`): tarih ±`match_window_days(1)` gün + `teams_match` (alias + fuzzy). **Eşik 92**; 80-92 arası "belirsiz" → otomatik kabul edilmez, not yazılır.
- **Takım normalizasyonu** (`teams.py`): `team_aliases.toml` + `normalize_team` (ASCII) + rapidfuzz/difflib.
- **Fallback:** eşleşmeyenler için ESPN, sonra TheSportsDB.
- **Değerlendirme:** `market_won` → won/lost; yarı skoru eksikse `None` → beklemede.
- **Void:** sonuç bulunamaz ve `void_after_days(3)` geçtiyse iptal (oran 1, bahis iade).
- **Kupon kapatma** (`finalize_coupon`): tüm bacaklar sonuçlanınca; biri lost → kaybetti; hepsi void → iade; en az bir won ve lost yok → kazandı (`payout = stake * won_leg_odds`).
- **İdempotent:** `settle_coupon` aynı kuponu iki kez sonuçlandırmaz.

---

## 10. Backtest ve kalibrasyon

`backtest.py` — **walk-forward** (gelecek bilgisi sızmaz):
- Her lig için modeller kronolojik kurulur; **önce tahmin, sonra güncelleme** (aynı günün maçları birlikte tahmin edilir, sonra işlenir).
- Değerlendirme sezonu (varsayılan: hazir hariç önceki sezon) için metrikler:
  - **1X2:** çok-sınıf Brier, log loss, accuracy, ECE.
  - **Her piyasa:** ikili Brier, log loss, accuracy, ECE (10 kutu kalibrasyon).
  - **Baseline:** taban oran (her maça aynı dağılım) → modelin gerçekten iyi olup olmadığını gösterir.
- **Value simülasyonu:** kapanış oranlarıyla, %5 kasa, aynı filtrelerle kupon kurup ROI/isabet hesaplar.
- **Kalibrasyon kapısı:** her piyasanın ECE'si `cache/calibration.json`'a yazılır; `calibration_min_ece(0.08)` aşan ve ≥20 örnekli piyasalar `blocked_markets()` ile otomatik kupondan çıkarılır.
- Raporlar `reports/` altına **JSON + kalibrasyon CSV + bankroll CSV** olarak yazılır.

**Örnek backtest çıktısı (temsili — kendi verinizle yeniden üretilebilir, garanti değildir):**
- 1X2 Brier ~0.63 (baseline ~0.65), log loss ~1.05 (baseline ~1.08), ECE ~0.05 → model baseline'dan **biraz iyi**.
- Value simülasyonu: ~177 kupon, ~%19 isabet, ROI **~−13%** → **strateji geçmişte kârlı değil**.

> Bu temsili sonuç, modelin zayıf olabileceğini ve value stratejisinin geçmişte para kaybettirdiğini gösterir. **Gelecek performans garantisi değildir.** Kesin rakamlar için `python main.py backtest --eval-season 2526 --seasons 4` komutunu kendi ortamınızda çalıştırın.

---

## 11. Veritabanı şeması ve bütünlük

`db.py` — SQLite, **WAL modu**, `busy_timeout=30000`, FK açık. `SCHEMA_VERSION=3`, eski DB'ler için **migration** (kuponlar silinmez).

**Tablolar:**
- `meta` — `initial_bankroll`, `schema_version`.
- `coupons` — id, created_at, coupon_date, type(bot/manual), source(daily/live/manual), stake, odds_snapshot, bankroll_before, status(pending/won/lost/void), settled_odds, payout, settled_at, note, settlement_note, mode.
- `selections` — coupon_id, match_date, kickoff_time, league, takımlar, market, odds, odds_source(gercek/tahmini/manuel), model_prob, edge, reason, status, actual_score, settled_at, result_note.
- `bankroll_ledger` — ts, coupon_id, change, balance_after, note.
- `predictions` — günün tüm model çıktıları (model_prob, odds, value, selected, reliable, reliability_note).
- `events` — ts, level, action, message (UI'da görünür).

**Bütünlük (trigger'lar):**
- Kupon snapshot alanları (created_at, coupon_date, type, source, stake, odds_snapshot, bankroll_before) **değiştirilemez**.
- Seçim snapshot alanları (takım, market, odds, model_prob, edge, reason …) **değiştirilemez**.
- Kupon/seçim/ledger **silinemez** (void ile işaretlenir).
- Ledger **değiştirilemez/silinemez**.
- **Günde tek günlük bot kuponu** → partial unique index (`WHERE type='bot' AND source='daily'`); canlı kuponlar sınırsız.

---

## 12. Komut satırı (CLI)

`main.py` (argparse):

| Komut | Açıklama |
|---|---|
| `python main.py init` | DB'yi kur, başlangıç kasasını yaz. |
| `python main.py update-data` | Ücretsiz CSV'leri indir/cache'le. |
| `python main.py generate` | Bugün için günlük sanal kupon (günde tek). |
| `python main.py generate --date YYYY-MM-DD` | Belirtilen tarih için (başlamış maçlar atlanır). |
| `python main.py generate --dry-run` | Yazmadan önizleme. |
| `python main.py generate --mode <mod>` | Kupon modu. Geçerli choices: `guvenli`, `dengeli`, `value`, `guzel_maclar`, `gol_kuponu` (varsayılan `dengeli`). |
| `python main.py generate --explain` | Seçilen/elenen adayların nedenini göster. |
| `python main.py generate-live` | Son 15 dk'da başlamış maçlardan canlı kupon. |
| `python main.py generate-all` | Günün tüm modlarda kuponlarını üret (`--modes`, `--force-refresh`, `--verbose`). |
| `python main.py generate-picks` | Günlük tekli pick'leri üret. |
| `python main.py settle` | Sonuçları çek, bekleyenleri sonuçlandır. |
| `python main.py backtest --eval-season 2526 --seasons 4` | Walk-forward backtest + rapor. |
| `python main.py stats` | Terminalde özet istatistik. |
| `python main.py explain --date YYYY-MM-DD` | Neden kupon çıkmadı? Huni analizi. |
| `python main.py daemon` | APScheduler zamanlayıcıyı başlat. |

> Not: CLI `--mode` choices (`guvenli/dengeli/value/...`) ile `generate.py::MODE_FILTERS` anahtarları (`garanti/dengeli/agresif/nominal/...`) birebir aynı değildir; bu bir kod tutarsızlığıdır. Bir mod adı `MODE_FILTERS`'ta yoksa `_mode_filters` `ValueError` fırlatır.

Alternatif config: `--config <yol>` veya `KUPON_CONFIG` ortam değişkeni.

---

## 13. Masaüstü arayüzü (Tkinter GUI)

`gui.py` — koyu tema, `ttk` Treeview, worker thread + progress bar + İptal.

- **Kupon Merkezi:** "KUPON YAP" (önce hızlı settle, sonra günlük kupon), "CANLI MAÇLARA KUPON YAP", mod seçimi (Güvenli/Dengeli/Value), "Tier-2 ligler" kutusu, "Sonuçları Güncelle", "Verileri Güncelle", "İptal". 4 kart: Mevcut Kasa / Bugünkü Kupon / Toplam Kupon / Kupon İsabet. Bugünün kuponları + detay paneli (seçim gerekçesi + "Manuel sonuç gir").
- **Maçlar:** bugün+yarın, lig filtresi, büyük maç ★, gerçek 1X2/2.5 oranları; çift tık → tüm piyasa olasılıkları + "Gerçek oranı kendin gir" → manuel kupon sepeti → kaydet.
- **Arşiv:** tüm kuponlar, 6 sayaç (toplam/kazandı/kaybetti/beklemede/iptal/isabet), tip+durum filtresi, "Sadece bekleyenleri güncelle", detay paneli.
- **İstatistikler:** kasa, kâr/zarar, ROI, kupon/seçim isabeti, max drawdown, piyasa bazında isabet.
- **Sistem:** veri kaynağı, aktif ligler, DB/cache/log yolları, filtreler, son backtest, olaylar, uygulama günlüğü, "Klasörü Aç".

Arayüz **yalnızca** manuel kupon ekleme dışında DB'ye yazmaz; üretim/sonuçlandırma worker thread'de yapılır. Açılışta `auto_settle_on_start` ve her `auto_settle_interval_minutes(15)`'te arka planda sadece bekleyenler için settle çalışır.

---

## 14. Streamlit arayüzü

`app.py` — `streamlit run app.py`. Sekmeler:
- **Bugün:** bot kuponu, seçimler, model olasılıkları, günün oranları, son üretim mesajı.
- **Geçmiş Kuponlar:** tip/durum filtreleri, detay, sonuçlandırma notları.
- **İstatistikler:** kasa, ROI, isabet, market kırılımı, drawdown, seri grafikleri.
- **Manuel Kupon:** 1-5 seçimlik manuel kupon; düşük oran/aynı lig uyarıları (engellenmez).
- **Sistem:** veri kaynağı, yollar, filtreler, son backtest, olaylar, cache durumu, komutlar.

> Not: Arayüz büyük ölçüde salt-okunur; veri üretimi CLI/daemon/GUI üzerinden yapılır.

---

## 15. Zamanlayıcı (daemon)

`main.py daemon` — APScheduler `BlockingScheduler`, `Europe/Istanbul`:
- **Üretim:** her gün `generate_time` (09:00).
- **Sonuçlandırma:** her gün `settle_time` (23:30) + her `auto_settle_interval_minutes` (15 dk).
- `auto_settle_on_start` ise açılışta bir settle yapar.
- `misfire_grace_time`, `coalesce`, `max_instances=1` ile güvenli.

---

## 16. `.exe` üretimi

`build_exe.ps1` (PyInstaller):
```
powershell -ExecutionPolicy Bypass -File build_exe.ps1        # --onefile (varsayılan)
powershell -ExecutionPolicy Bypass -File build_exe.ps1 -OneDir # --onedir
```
- `gui.py` giriş noktası; `--windowed`; `config.toml` + `data/cache` pakete gömülür.
- `streamlit, pytest, matplotlib, PIL, pyarrow, numba, scipy, lxml` **hariç** tutulur (exe küçük/hızlı).
- Çıktı: `dist\KuponBot.exe`. İlk açılışta `bootstrap_frozen_data()` config + cache'i exe'nin yanına çıkarır; DB/log/rapor exe yanında oluşur.
- `config.py` frozen modda `PROJECT_ROOT = exe'nin klasörü`, `BUNDLE_ROOT = _MEIPASS`.

---

## 17. Yapılandırma (config.toml) referansı

| Bölüm | Alan | Varsayılan | Anlam |
|---|---|---|---|
| `[app]` | timezone | Europe/Istanbul | Saat dilimi |
| | db_path / cache_dir / log_dir / reports_dir | data/…, logs, reports | Yollar |
| `[bankroll]` | initial | 2000.0 | Başlangıç kasası |
| | stake_pct | 0.05 | Bahis yüzdesi |
| | min_stake | 1.0 | Min bahis |
| | low_bankroll_warn | 200.0 | Düşük kasa uyarısı |
| `[filters]` | min_odds | 1.15 | Sert oran alt sınırı |
| | min_value | 1.03 | Value eşiği |
| | model_weight | 0.40 | Model/piyasa harmanı |
| | min_final_prob | 0.42 | Min nihai olasılık |
| | max_leg_odds | 3.00 | Maç başı max oran |
| | max_total_odds / hard_max_total_odds | 6.00 / 8.00 | Kupon toplam oran |
| | min_legs / max_legs | 1 / 3 | Kupon maç sayısı |
| | max_legs_per_league | 1 | Lig başı max seçim |
| | tier1_leagues / tier2_leagues / tier2_enabled | … / … / false | Lig katmanları |
| `[model]` | elo_k / elo_home_advantage | 20 / 60 | Elo |
| | elo_goal_weight | 0.0010 | Elo→gol çarpanı |
| | season_regression | 0.25 | Sezon ortalamaya dönüş |
| | form_half_life_days / league_avg_half_life_days | 120 / 365 | Yarı ömür |
| | max_form_matches / min_team_matches | 10 / 3 | Form/güvenilirlik |
| | shrinkage_k / half_shrinkage_k | 4 / 20 | Shrinkage |
| | rho / max_goals | -0.08 / 10 | Dixon-Coles |
| | rest_factor_* / lambda_* / elo_mult_* | … | Kırpma aralıkları |
| | calibration_min_ece | 0.08 | Kalibrasyon kapısı |
| `[data]` | leagues | 15 kod | İndirilecek ligler |
| | history_seasons | 4 | Geçmiş sezon sayısı |
| | request_delay_seconds / max_workers / retries | 0.1 / 8 / 2 | Nazik indirme |
| | fixtures_ttl_hours / season_ttl_hours | 0.5 / 1.0 | Cache TTL |
| | static_season_no_refresh | true | Geçmiş sezon statik |
| `[settlement]` | void_after_days | 3 | Void süresi |
| | match_window_days | 1 | Tarih penceresi |
| | fuzzy_threshold / fuzzy_ambiguous_threshold | 92 / 80 | Eşleştirme eşikleri |
| | auto_settle_interval_minutes / auto_settle_on_start | 15 / true | Otomatik settle |
| `[live]` | window_minutes / strict_window_minutes | 150 / 15 | Canlı pencere |
| `[odds]` | estimated_enabled | true | Tahmini oran |
| | allow_estimated_in_coupon | false | Tahmini kupona girsin mi |
| | margin_single / margin_combo / max_estimated_odds | 0.10 / 0.15 / 8.0 | Tahmini oran marjı |
| `[odds_api]` | enabled / api_key / … | false / "" | Opsiyonel anahtarlı servis (kapalı) |
| `[schedule]` | generate_time / settle_time | 09:00 / 23:30 | Zamanlama |

`config.py::_validate` tüm değerleri doğrular; hatalı ayar sessizce yanlış sonuç üretmez, `ValueError` fırlatır.

---

## 18. Ligler ve takımlar

- **Aktif 15 lig:** `E0, E1, D1, D2, I1, I2, SP1, SP2, F1, F2, N1, B1, P1, T1, G1` (İngiltere, Almanya, İtalya, İspanya, Fransa, Hollanda, Belçika, Portekiz, Türkiye, Yunanistan).
- `leagues.py` ek kodlar da tanımlar (ARG, BRA, SAU, AUT, DNK, POL, ROU, SWE, SWZ, USA) ama bunlar ücretsiz kaynakta fikstür/oran vermediğinden otomatik kupona girmez.
- **Takım eşleştirme:** `teams.py` + `team_aliases.toml` (alias) + normalize + fuzzy (rapidfuzz/difflib). Belirsiz eşleşme otomatik kabul edilmez.

---

## 19. Testler

```
python -m pytest -q
python -m compileall -q kupon main.py gui.py app.py tests
```
- **73 test**, 15 dosya: `test_backtest, test_bankroll, test_cache, test_coupon, test_db, test_elo, test_features_extra, test_filters, test_football_data, test_generate, test_live_generate, test_poisson, test_settlement, test_stats` + `conftest`.
- Kapsam: Elo, Poisson/Dixon-Coles, filtre/value, aday/kupon, kasa, cache/fallback, veri parse, üretim (günlük/canlı), sonuçlandırma (isim eşleştirme, gece yarısı, void), istatistik, backtest.
- Streamlit arayüzü `streamlit.testing.v1.AppTest` ile test edilebilir.

---

## 20. Kod seviyesi API referansı

### 20.1 Ana giriş noktaları

```python
# main.py - CLI komutları
def cmd_init(config: AppConfig) -> None
def cmd_update_data(config: AppConfig) -> None
def cmd_generate(config: AppConfig, date: str | None, dry_run: bool, mode: str) -> dict
def cmd_generate_live(config: AppConfig, dry_run: bool, mode: str) -> dict
def cmd_settle(config: AppConfig) -> dict
def cmd_backtest(config: AppConfig, eval_season: str, seasons: int) -> dict
def cmd_stats(config: AppConfig) -> dict
def cmd_daemon(config: AppConfig) -> None
```

### 20.2 Servis katmanı (`kupon/`)

#### `generate.py`
```python
def generate_daily_coupon(
    config: AppConfig,
    date: date,
    mode: str,
    dry_run: bool = False,
    quick_settle: bool = True
) -> GenerateResult:
    """
    Returns: GenerateResult(coupon_id, selections, stake, message, predictions)
    """
```

```python
def generate_live_coupon(
    config: AppConfig,
    mode: str,
    dry_run: bool = False
) -> GenerateResult:
    """
    Son strict_window_minutes (vars: 15 dk) içinde başlamış,
    henüz sonucu gelmemiş maçlardan kupon üretir.
    """
```

```python
def _quick_settle(conn, config) -> int:
    """Açık kuponların bekleyen seçimlerini hızlıca settle eder. Returns: settled_count"""
```

```python
def update_models(conn, config, provider, seasons: list[str]) -> dict:
    """
    Modeli görmemiş maçlarla günceller.
    Returns: {'updated_leagues': int, 'processed_matches': int, 'skipped': int}
    """
```

```python
def build_predictions_for_day(conn, config, provider, fixtures, models) -> list[PredictionRow]:
    """Günün tüm maçları için model tahminlerini üretir ve DB'ye yazar."""
```

#### `settlement.py`
```python
def settle_pending(config: AppConfig) -> SettleResult:
    """
    Tüm bekleyen seçimleri sonuçlandırır.
    Returns: SettleResult(settled, voided, errors, details)
    """
```

```python
def _find_match(conn, league: str, match_date: date, home: str, away: str) -> MatchRecord | None:
    """
    Tarih ±match_window_days + fuzzy team match (eşik 92).
    Returns: MatchRecord veya None.
    """
```

```python
def _match_espn(league_slug: str, match_date: date, home: str, away: str) -> MatchRecord | None
def _match_thesportsdb(league: str, match_date: date, home: str, away: str) -> MatchRecord | None
```

```python
def finalize_coupon(conn, coupon_id: int) -> str:
    """Tüm bacaklar sonuçlandıysa kuponu kapatır. Returns: status (won/lost/void)"""
```

#### `backtest.py`
```python
def run_backtest(
    config: AppConfig,
    eval_season: str,
    history_seasons: int,
    mode: str = "dengeli"
) -> BacktestReport:
    """
    Walk-forward backtest.
    Returns: BacktestReport(metrics, calibration, value_sim, bankroll_csv_path)
    """
```

```python
def _walk_forward_league(league: str, seasons: list[str], config) -> LeagueBacktestResult:
    """Tek lig için kronolojik walk-forward."""
```

#### `calibration.py`
```python
def compute_ece(probs: np.ndarray, outcomes: np.ndarray, n_bins: int = 10) -> float:
    """Expected Calibration Error (10-bin)."""
```

```python
def calibration_gate(config: AppConfig) -> set[str]:
    """ECE > calibration_min_ece ve n>=20 olan piyasaları bloke eder."""
```

#### `stats.py`
```python
def get_bankroll_summary(conn) -> BankrollSummary
def get_coupon_stats(conn, days: int = 30) -> CouponStats
def get_market_breakdown(conn) -> list[MarketStat]
def get_drawdown_curve(conn) -> list[DrawdownPoint]
```

### 20.3 Strateji katmanı (`kupon/strategy/`)

#### `coupon.py`
```python
def build_candidates(
    predictions: list[PredictionRow],
    real_odds: dict[tuple[str,str,str], float],
    config: AppConfig,
    mode: str
) -> list[Candidate]:
    """
    Her (maç, piyasa) için aday üretir.
    Filtreler: min_odds, max_leg_odds, p_final, min_value, reliability.
    """
```

```python
def select_coupon(
    candidates: list[Candidate],
    config: AppConfig,
    mode: str
) -> list[Candidate]:
    """
    Greedy skor sıralaması + lig diversity + toplam oran ≤ hard_max_total_odds.
    """
```

```python
def score_candidate(c: Candidate, config: AppConfig, mode: str) -> float:
    """value + tier_bonus + big_match_bonus - estimated_penalty - total_odds_penalty"""
```

#### `filters.py`
```python
def passes_min_odds(odds: float, min_odds: float) -> bool
def passes_value(p_final: float, odds: float, min_value: float) -> bool
def estimate_odds(p: float, margin: float, max_odds: float) -> float
    # 1 / (p * (1 + margin)), max_odds'e kırpılır
```

#### `bankroll.py`
```python
def decide_stake(bankroll: float, config: AppConfig) -> tuple[float, str | None]:
    """Returns: (stake, warning_or_none)"""
def get_balance(conn, initial: float) -> float
```

### 20.4 Model katmanı (`kupon/engine/`)

#### `ratings.py` — `LeagueModel`
```python
class LeagueModel:
    def __init__(self, league: str, config: ModelConfig)
    def update(self, match: MatchRecord) -> None
    def predict(self, home: str, away: str, match_date: date, rest_days_home: int, rest_days_away: int) -> Prediction
    def _league_averages(self, as_of: date) -> tuple[float, float]
    def _weighted_venue_stats(self, team: str, as_of: date, is_home: bool) -> tuple[float, float]
    def _shrinkage(self, n: float, k: float) -> float
```

#### `elo.py`
```python
def expected_score(rating_home: float, rating_away: float, home_adv: float) -> float
def update_elo(rating_home: float, rating_away: float, goals_home: int, goals_away: int,
               k: int, home_adv: float, goal_weight: float) -> tuple[float, float]
def season_regression(rating: float, regression: float) -> float
```

#### `poisson.py`
```python
def dixon_coles_matrix(lambda_home: float, lambda_away: float,
                       rho: float = -0.08, max_goals: int = 10) -> np.ndarray:
    """Returns (max_goals+1, max_goals+1) olasılık matrisi."""
```

```python
def market_probs_from_matrix(matrix: np.ndarray, half_matrix: np.ndarray | None = None) -> dict[str, float]:
    """Tüm piyasa olasılıklarını tek matrisden üretir."""
```

#### `predictor.py`
```python
@dataclass
class Prediction:
    lambda_home: float
    lambda_away: float
    matrix: np.ndarray
    half_matrix: np.ndarray | None
    probs: dict[str, float]
    reliable: bool
    reliability_note: str
    model_odds: dict[str, float]  # 1/prob
```

### 20.5 Veri katmanı (`kupon/data/`)

#### `cache.py` — `DiskCache`
```python
class DiskCache:
    def __init__(self, cache_dir: Path, ttl_hours: float, static_no_refresh: bool = False)
    def get(self, key: str, fetcher: Callable[[], bytes]) -> bytes
    def get_text(self, key: str, fetcher: Callable[[], str]) -> str
    def invalidate(self, key: str) -> None
    def clear_expired(self) -> int
```

#### `football_data_uk.py`
```python
class FootballDataUKProvider:
    def __init__(self, config: DataConfig, cache: DiskCache)
    def get_fixtures(self) -> list[Fixture]
    def get_results(self, season: str, league: str) -> list[MatchRecord]
    def get_all_results(self, seasons: list[str], leagues: list[str]) -> list[MatchRecord]
    def _download(self, url: str) -> bytes  # with ETag, retry, rate-limit
```

#### `fallback_results.py`
```python
def fetch_espn_scoreboard(league_slug: str, date: date) -> list[MatchRecord]
def fetch_thesportsdb_events(league: str, date: date) -> list[MatchRecord]
```

### 20.6 Kalıcı katman

#### `db.py`
```python
def get_conn(db_path: Path) -> sqlite3.Connection
def init_db(conn: sqlite3.Connection, initial_bankroll: float) -> None
def migrate_db(conn: sqlite3.Connection) -> None  # SCHEMA_VERSION 1→2→3

# Kupon işlemleri
def insert_coupon(conn, data: CouponInsert) -> int
def insert_selections(conn, coupon_id: int, selections: list[SelectionInsert]) -> None
def get_pending_coupons(conn) -> list[CouponRow]
def get_pending_selections(conn, coupon_id: int) -> list[SelectionRow]
def update_selection_result(conn, sel_id: int, status: str, actual_score: str, note: str) -> None
def finalize_coupon_status(conn, coupon_id: int, status: str, payout: float, settled_odds: float) -> None

# Bankroll
def add_ledger(conn, coupon_id: int, change: float, balance_after: float, note: str) -> None
def get_ledger(conn) -> list[LedgerRow]

# Predictions
def add_predictions(conn, predictions: list[PredictionRow]) -> None
def get_predictions_for_date(conn, date: date) -> list[PredictionRow]

# Events (UI log)
def add_event(conn, level: str, action: str, message: str) -> None
```

#### `model_store.py`
```python
def load_model_state(path: Path) -> ModelState
def save_model_state(path: Path, state: ModelState) -> None

@dataclass
class ModelState:
    seen: set[str]  # "league|date|home|away"
    models: dict[str, LeagueModel]  # lig -> model
    version: int  # config hash ile uyum kontrolü
```

#### `config.py`
```python
@dataclass
class AppConfig:
    app: AppSection
    bankroll: BankrollSection
    filters: FiltersSection
    model: ModelSection
    data: DataSection
    settlement: SettlementSection
    live: LiveSection
    odds: OddsSection
    odds_api: OddsApiSection
    schedule: ScheduleSection

def load_config(path: Path) -> AppConfig
def load_config_with_env(path: Path | None = None) -> AppConfig  # KUPON_CONFIG env
```

### 20.7 Takım eşleştirme (`teams.py`)
```python
def normalize_team(name: str) -> str  # ASCII, lower, punctuation strip
def load_aliases(path: Path) -> dict[str, str]  # team_aliases.toml
def teams_match(name1: str, name2: str, aliases: dict, threshold: int = 92) -> tuple[bool, int]
    # Returns: (exact_match, fuzzy_score)
```

---

## 21. Genişletme noktaları (Extension Points)

### 21.1 Yeni veri sağlayıcıları ekleme
`kupon/data/base.py`'de `DataProvider` protocol:
```python
class DataProvider(Protocol):
    def get_fixtures(self) -> list[Fixture]: ...
    def get_results(self, season: str, league: str) -> list[MatchRecord]: ...
```
Yeni sınıf yazıp `generate.py`'de `provider = FootballDataUKProvider(...)` yerine inject edin.

### 21.2 Yeni model motoru
`kupon/engine/predictor.py`'de `Predictor` sınıfı:
```python
class Predictor:
    def __init__(self, config: ModelConfig): ...
    def predict(self, league: str, home: str, away: str, match_date: date,
                rest_home: int, rest_away: int) -> Prediction: ...
```
Alt sınıflandırıp `ratings.py`'yi değiştirmeden yeni model ekleyin.

### 21.3 Yeni piyasa türü
`kupon/markets.py`:
1. `MARKETS` / `ALL_MARKETS` listesine etiket ekleyin
2. `market_won()` fonksiyonuna case ekleyin
3. `poisson.py`'de `market_probs_from_matrix()`'e hesaplama mantığı ekleyin
4. `config.toml`'da `filters` altına piyasa-spesifik eşikler ekleyin (opsiyonel)

### 21.4 Yeni oran sağlayıcısı (API anahtarlı)
`kupon/odds.py`:
```python
class OddsProvider(Protocol):
    def get_odds(self, fixtures: list[Fixture]) -> dict[tuple, dict[str, float]]: ...
```
`OddsApiProvider` iskeleti `odds_api` config section'lı hazır. Sadece `fetch()` implement edin.

### 21.5 Yeni sonuçlandırma kaynağı
`kupon/data/fallback_results.py`:
```python
def fetch_custom_source(league: str, date: date) -> list[MatchRecord]: ...
```
`settlement.py` `_fallback_chain` listesine ekleyin.

### 21.6 Yeni kupon stratejisi
`kupon/strategy/coupon.py`:
```python
def my_custom_select(candidates, config, mode) -> list[Candidate]: ...
```
`generate.py`'de `MODE_FILTERS`'a mod ekleyip `select_coupon` dispatch'ine bağlayın.

### 21.7 Yeni arayüz (CLI/GUI/Streamlit dışında)
`main.py` `cmd_*` fonksiyonları pattern'i izleyin. `kupon/generate.py` ve `kupon/settlement.py` servis fonksiyonları arayüz-agnostik.

---

## 22. Performans profilleri

> **Not:** Aşağıdaki süre/boyut değerleri **ölçülmüş benchmark değil**, donanım/ağ/veri setine göre değişen **temsili tahminlerdir**. Kesin rakamlar için kendi ortamınızda `time python main.py ...` veya `pytest --durations` ile ölçüm yapın.

### 22.1 Derleme ve başlatma
| İşlem | Süre (typical) | Not |
|---|---|---|
| `python main.py init` | ~0.3s | DB şema + ilk model_state |
| İlk `update-data` (4 sez × 15 lig) | ~45-90s | Ağ gecikmesine bağlı, cache yoksa |
| Cache'li `update-data` | ~2-5s | Sadece fixtures + ETag 304 |
| Model güncelleme (artımlı) | ~0.5-2s | Maç sayısına orantılı |
| Günlük kupon üretimi | ~3-8s | Veri indirme + model + tahmin + DB yazma |
| Canlı kupon | ~1-3s | Sadece hazır model + filtreleme |
| Sonuçlandırma (settle) | ~5-20s | Fallback kaynakları dahil |
| Backtest (4 sez, 15 lig) | ~60-180s | CPU-bound, walk-forward |

### 22.2 Bellek profili
| Bileşen | Bellek (typical) |
|---|---|
| Python baseline | ~45 MB |
| Model state (15 lig, 4 sez) | ~15-25 MB |
| Pandas DataFrame (cache CSV) | ~50-100 MB (peak) |
| PyInstaller `--onefile` exe boyutu | ~85-110 MB |
| PyInstaller `--onedir` klasörü | ~250-350 MB |

### 22.3 Veritabanı boyutları (yaklaşık)
| Tablo | Satır (yıllık) | Boyut |
|---|---|---|
| coupons | ~400 | <1 MB |
| selections | ~1,200 | <2 MB |
| predictions | ~50,000 | ~15 MB |
| bankroll_ledger | ~800 | <1 MB |
| events | ~10,000 | ~3 MB |

### 22.4 Optimizasyon ipuçları
- `config.data.max_workers`: Ağ bant genişliğine göre 3-8 arası
- `config.data.fixtures_ttl_hours`: Geliştirme sırasında 0.1-0.5, prod'da 0.5-1
- `config.model.max_form_matches`: 5-15 arası; artırırsanız model güncelleme yavaşlar
- Backtest için `--seasons 2` ile başlayın, sonra artırın
- GUI'de `auto_settle_interval_minutes`: 15-60 arası; düşükse DB lock artar

---

## 23. Geliştirme iş akışı

### 23.1 Ortam kurulumu
```powershell
# Windows
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-build.txt

# Linux/macOS
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-build.txt
```

### 23.2 Test çalıştırma
```bash
# Tüm testler
python -m pytest -q

# Belirli test dosyası
python -m pytest tests/test_generate.py -v

# Coverage
python -m pytest --cov=kupon --cov-report=term-missing

# Sadece syntax check
python -m compileall -q kupon main.py gui.py app.py tests
```

### 23.3 Kod kalitesi
```bash
# Ruff (lint + format)
ruff check kupon main.py gui.py app.py tests
ruff format kupon main.py gui.py app.py tests

# Type check (pyright/mypy)
pyright kupon main.py gui.py app.py
```

### 23.4 `.exe` derleme
```powershell
# Tek dosya (varsayılan)
.\build_exe.ps1

# Klasör modu (hızlı başlatma, debug kolay)
.\build_exe.ps1 -OneDir

# Çıktı: dist\KuponBot.exe  veya  dist\KuponBot\KuponBot.exe
```

### 23.5 Config değişikliği sonrası model sıfırlama
```bash
# Config model parametreleri değiştiyse (elo_k, shrinkage_k, rho, vb.)
# model_state.pkl'i silin veya versiyonlayın:
rm data/cache/model_state.pkl
# Sonra update-data ve generate tekrar çalıştırın
```

### 23.6 Hata ayıklama logları
```bash
# CLI
python main.py generate --dry-run 2>&1 | tee debug.log

# GUI
# Ayarlar → "Uygulama Günlüğü" sekmesi
# Veya dosya: logs/bot.log (RotatingFileHandler, 5 MB × 3)

# Exe
# dist\logs\bot.log
# Sessiz çökme durumunda: Event Viewer → Windows Logs → Application
```

### 23.7 Veritabanı inceleme
```bash
# SQLite CLI
sqlite3 data/kupon.db
.tables
.schema coupons
SELECT * FROM coupons ORDER BY created_at DESC LIMIT 10;
SELECT * FROM selections WHERE coupon_id = 123;
SELECT * FROM bankroll_ledger ORDER BY ts DESC LIMIT 20;
```

---

## 24. Eksik yönler, zayıflıklar ve eleştiriler

> Bu bölüm, sistemin **dürüst** teknik değerlendirmesidir. En kritik noktalar:

### Model kalitesi
1. **Backtest ROI negatif (~−13%).** Model baseline'dan sadece marjinal iyi; value stratejisi geçmişte para kaybettiriyor. Bu en büyük uyarı.
2. **Model çok basit.** Sadece skor + Elo + form. **Sakatlık/ceza/kadro yok** (`NullInjuryProvider` her zaman boş), hava, hakem, motivasyon, turnuva önemi, yol/seyyahat yok.
3. **Tek Elo, sabit ev avantajı.** Ev sahibi avantajı takım/lige göre değişmiyor; Elo'da zaman bazlı sönüm sadece sezon geçişinde var (gün içi değil).
4. **Form ve lig ortalaması üstel sönüm** kullanıyor ama parametreler (half-life, shrinkage k) **veriyle optimize edilmemiş**; elle ayarlı.
5. **Yarı modeli kaba:** 1Y/2Y gollerini bağımsız ve tek `ht_share` ile varsayıyor; gerçek korelasyonları yakalamıyor. HTFT/iki-yarı piyasaları bu yüzden zayıf.
6. **Kalibrasyon kapısı sadece ECE'ye bakıyor**, Brier/log loss'a göre ağırlıklandırmıyor; az örnekli piyasaları güvenilir saymıyor (iyi) ama eşik (0.08) keyfi.

### Veri / oran
7. **Gerçek oran sadece 1X2, MSX, MS2, O25, U25.** Diğer ~40 piyasa **tahmini oran** (modelden üretilir) ve otomatik kupona girer (`allow_estimated_in_coupon = true`). Tahmini oran Türk bahis sitesi marjı (%10) ile hesaplanır → kupon çeşitliliği geniş.
8. **Tahmini oran = `1/(p*(1+marj))`**, yani modelin kendi olasılığından üretiliyor; **gerçek piyasa bilgisi taşımıyor** ve edge/ROI iddiası yok (dürüstçe N/A).
9. **"Canlı" kupon gerçek canlı değil.** Canlı skor/oran yok; maç öncesi oranla, yeni başlamış maçlara kupon kuruluyor → **sonuç sızıntısı riski** (15 dk pencereyle azaltılmış ama sıfırlanmamış).
10. **Kapanış oranı value doğrulaması yok.** Value, snapshot anındaki (veya tahmini) orana göre; maç kapanışında oran hareket edebilir.
11. **THHG/HTAG eksikse** yarı piyasaları `None` → kuponda beklemede kalıp 3 gün sonra void olabilir (maç gerçekte oynanmış olsa bile).

### Sonuçlandırma
12. **Takım adı eşleşmesi kırılgan.** Fuzzy eşleşme eşiği aşılmazsa seçim **beklemede** kalır ve 3 gün sonra **void** olur → gerçekte tutmuş bir seçim yanlışlıkla iptal sayılabilir.
13. **ESPN/TheSportsDB fallback** lig slug'ları ve isim eşleştirmeye bağlı; çalışmazsa sessizce atlanır (loglanır ama kullanıcıya detay gitmeyebilir).
14. **Void kuralı (3 gün)** kaynak gecikmesi olan liglerde hatalı void üretebilir; iki kaynak da denenmeden void'e düşmemeli (kısmen var, garanti değil).

### Performans / mühendislik
15. **Model durumu pickle** → `config.model` parametreleri değişince `seen` seti yüzünden eski maçlar yeniden işlenmez, **bayat model** riski (config değişirsen state'i silmek gerekir).
16. **İki ayrı arayüz** (Tkinter + Streamlit) → bakım yükü, özellik tekrarı.
17. **SQLite tek dosya**, WAL var ama ağır eşzamanlı yazmada `busy_timeout` ile sınırlı; GUI her task'ta yeni bağlantı açıyor.
18. **Fallback sonuç indirmeleri** lig/tarih döngüsüyle seri; çok maçlı gecikmede yavaş olabilir.
19. **CI/test otomasyonu yok**, exe derlemesi manuel; GUI için otomatik test yok.
20. **"Büyük maç" ve lig bonusları** sezgisel (heuristic), backtest ile doğrulanmamış.

### Kullanım / yasal
21. **Paper trading** (iyi) ama kullanıcıyı gerçek bahse yönlendirme riski var; sorumlu bahis uyarıları mevcut.
22. **Tahmini oranlar** yanlış anlaşılabilir; UI'da "~" ve farklı renkle gösterilse de "value" algısı yaratabilir.

---

## 25. Öneri ve yol haritası

### Kısa vadeli (kolay, yüksek etki)
- `config.model` değiştiğinde `model_state.pkl`'i otomatik geçersiz kıl (versiyon/hash).
- Void öncesi **iki fallback kaynağın da** denenmesini zorunlu kıl; "gerçekte oynandı ama eşleşmedi" durumunu ayır.
- Tahmini oranlı kuponları istatistikte **ayrı** göster (gerçek/tahmini ROI ayrımı).
- Backtest'e **kapanış oranına karşı value** metriği ekle (edge'in gerçekte tutup tutmadığı).
- `team_aliases.toml`'u otomatik genişletme: fuzzy skor 80-92 arasıysa kullanıcı onayıyla alias ekle.

### Orta vadeli
- Model parametrelerini (half-life, shrinkage, rho, elo_home_advantage) **grid/rasgele arama** ile optimize et (`optuna`/`scikit-optimize`).
- Ev/deplasman **ayrı Elo** veya zaman-ağırlıklı Elo (günlük sönüm).
- Yarı modeline gerçek HT/FT korelasyonu (ör. bivaryat Poisson veya copula).
- Daha fazla ücretsiz kaynak (ör. açık veri setleri) ile gerçek oran kapsamını genişlet.
- `config.toml`'da piyasa-bazlı filtreler (min_value per market) desteği.
- Backtest raporlarına **Monte Carlo simülasyon** (varyans güven aralıkları) ekle.

### Uzun vadeli
- Sakatlık/kadro verisi için ücretsiz anahtarsız kaynak araştır (yoksa `NullInjuryProvider` kalır).
- Tek arayüze indir (Tkinter veya Streamlit), diğerini kaldır.
- CI + otomatik test + reproducible build (GitHub Actions).
- Plugin mimarisi: veri sağlayıcı, model, strateji, arayüz için entry-point'ler.
- WebAssembly/Streamlit Cloud deploy için hafifletilmiş versiyon.

> **Sonuç:** Sistem iyi mühendislikle kurulmuş (bütünlük, cache, fallback, testler) ama **model zayıf ve strateji geçmişte kârlı değil**. Eğitim/araştırma amaçlıdır; gerçek bahis için kullanılmamalı.

---

## 26. Sorun giderme

| Sorun | Neden | Çözüm |
|---|---|---|
| `football-data.co.uk` 403/timeout | IP engelleme / rate limit | `r.jina.ai` fallback otomatik; VPN/proxy; `request_delay_seconds` artır |
| `pyarrow requires NumPy 2.0` | Bağımlılık çakışması | `pip install "numpy>=2.0"` veya `pip install --upgrade pyarrow` |
| Bugün maç yok / kupon boş | Veri henüz yayınlanmamış | `python main.py update-data`; yarın tekrar dene |
| Kupon oluşmuyor | Yeterli güvenilir maç/value/lig çeşitliliği yok | `--dry-run` mesajına bak; `min_value`/`min_final_prob` düşür; `tier2_enabled=true` |
| Canlı kupon oluşmuyor | Son 15 dk'da uygun maç yok | `strict_window_minutes` artır (ör. 30); veriyi güncelle |
| Maç "Beklemede" takılı | Takım eşleşmemesi / kaynak gecikmesi | "Sonuçları Güncelle"; manuel skor gir; 3 gün sonra void |
| `.exe` açılmıyor | SmartScreen / antivirus | Güvenilir konuma taşı; "Yine de çalıştır"; `dist\logs\bot.log` bak |
| DB locked / busy | Eşzamanlı yazma (GUI + daemon) | `auto_settle_interval_minutes` artır; tek işlemde bir bağlantı |
| Config değişti ama model aynı | `model_state.pkl` cache'li | `rm data/cache/model_state.pkl` ve yeniden `update-data` |
| Backtest çok yavaş | Çok sezon / lig | `--seasons 2` ile başla; `max_workers` artır (sadece CPU-bound kısım paralelleştirilemez) |
| Streamlit "ScriptRunContext" hatası | Thread içinde Streamlit çağrısı | Sadece `streamlit run app.py` ile başlat; CLI'da `app.py` import etme |

### Hata kodları (exit codes)
`main.py::main()` yalnızca şu kodları döndürür:

| Kod | Anlam |
|---|---|
| 0 | Başarılı (her `cmd_*` fonksiyonu 0 döner) |
| 1 | Beklenen hata: `DataError`, `ValueError` veya `RuntimeError` yakalanır, mesaj stderr'e yazılır |
| 130 | `KeyboardInterrupt` (Ctrl+C) |

> Not: Kodda 2-6 arası ayrı hata kodları **yoktur**; tüm beklenen hatalar tek `1` koduna düşer. `argparse` kendi kullanım hatası için 2 döndürebilir (standart davranış).

---

## 27. Dosya ağacı

```
kuponbot/
├─ main.py                 # CLI (argparse + APScheduler daemon)
├─ gui.py                  # Tkinter masaüstü arayüzü (koyu tema, worker thread)
├─ app.py                  # Streamlit web arayüzü
├─ config.toml             # Tüm ayarlar (tek kaynak)
├─ team_aliases.toml       # Takım adı alias tablosu (fuzzy eşleştirme için)
├─ requirements.txt        # Çalışma zamanı bağımlılıkları
├─ requirements-build.txt  # PyInstaller (build-only)
├─ build_exe.ps1           # .exe derleme scripti (PowerShell)
├─ KuponBot.spec           # PyInstaller spec (özel ayarlar için)
├─ pytest.ini              # Test yapılandırması
├─ prompt.txt              # Projenin 7 fazlık geliştirme planı
├─ README.md               # Bu dosya
├─ kupon/
│  ├─ config.py            # config.toml → dataclass + doğrulama (_validate)
│  ├─ db.py                # SQLite şema, trigger, idempotent yazma, WAL
│  ├─ generate.py          # Günlük/canlı kupon üretimi + model güncelleme
│  ├─ settlement.py        # Sonuç çekme, eşleştirme, fallback, kapatma
│  ├─ backtest.py          # Walk-forward backtest + metrikler + rapor
│  ├─ calibration.py       # ECE kalibrasyon JSON köprüsü
│  ├─ model_store.py       # Model durumu (pickle: seen + models + version)
│  ├─ markets.py           # Piyasalar listesi + market_won() mantığı
│  ├─ leagues.py           # Lig kodları/adları/takma adları
│  ├─ teams.py             # Takım normalizasyon + alias + fuzzy (rapidfuzz)
│  ├─ odds.py              # Tahmini oran üretimi (model_odds → estimated)
│  ├─ stats.py             # Sorgu + istatistik hesaplamaları
│  ├─ utils.py             # Tarih/sezon/normalizasyon yardımcıları
│  ├─ logging_setup.py     # RotatingFileHandler + console log
│  ├─ engine/
│  │  ├─ elo.py            # Elo hesaplama + güncelleme + sezon regresyonu
│  │  ├─ poisson.py        # Dixon-Coles skor matrisi + piyasa olasılıkları
│  │  ├─ ratings.py        # LeagueModel (form/ev-dep/dinlenme/lambda)
│  │  └─ predictor.py      # Tahmin orchestrasyon + gerekçe üretimi
│  ├─ strategy/
│  │  ├─ coupon.py         # Aday üretimi + kupon seçimi (greedy skor)
│  │  ├─ filters.py        # min_odds + value + estimate_odds (saf fonksiyonlar)
│  │  └─ bankroll.py       # Bahis tutarı (kasa %5, min 1 TL)
│  └─ data/
│     ├─ base.py           # Fixture/MatchRecord/Protocol + DataProvider
│     ├─ cache.py          # DiskCache + ETag + r.jina.ai fallback + rate limit
│     ├─ football_data_uk.py # CSV sağlayıcı (fixtures + sezon sonuçları)
│     └─ fallback_results.py # ESPN + TheSportsDB skor çekme
├─ tests/                  # 73 test (15 dosya)
│  ├─ conftest.py          # Fixtures: temp config, db, sample data
│  ├─ test_backtest.py
│  ├─ test_bankroll.py
│  ├─ test_cache.py
│  ├─ test_coupon.py
│  ├─ test_db.py
│  ├─ test_elo.py
│  ├─ test_features_extra.py
│  ├─ test_filters.py
│  ├─ test_football_data.py
│  ├─ test_generate.py
│  ├─ test_live_generate.py
│  ├─ test_poisson.py
│  ├─ test_settlement.py
│  └─ test_stats.py
├─ data/
│  ├─ kupon.db             # SQLite DB (WAL modu)
│  └─ cache/               # CSV cache + calibration.json + model_state.pkl
├─ reports/                # backtest JSON + kalibrasyon CSV + bankroll CSV
├─ logs/                   # bot.log (rotating, 5MB × 3)
└─ dist/                   # KuponBot.exe (derlenmiş çıktı)
```

---

**Lisans/amaç:** Eğitim, araştırma ve sanal paper trading. Gerçek parayla bahis oynamayın. Model çıktıları kesin değildir; geçmiş performans gelecek sonuçları garanti etmez.