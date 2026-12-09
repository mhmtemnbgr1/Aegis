# Demo rehberi

Yaklaşık 5 dakikalık canlı demo ve yedekleri. Demo, [httpie fork'undaki](https://github.com/mhmtemnbgr1/cli/pulls) dört gerçek PR üzerinden ilerler. Her PR'a Aegis'in GitHub Action'ı yorum yazmıştır. Yorumlarda LLM kapalıdır, çünkü GitHub'ın makinelerinde Ollama yok. LLM bulguları ayrı bir makinede, yerelde gösterilir.

## Demo PR'ları

Dört PR da `aegis-demo` dalına açılmıştır ve tek bir commit içerir.

| PR | Dal ve commit | Ne değişiyor | Aegis'in sonucu |
| --- | --- | --- | --- |
| [#1](https://github.com/mhmtemnbgr1/cli/pull/1) | `demo/1-typo` · `6be474f` | README'de bir cümle | Risk 0.00 (düşük). LLM'e gitmez, bulgu yok. |
| [#2](https://github.com/mhmtemnbgr1/cli/pull/2) | `demo/2-feature` · `a3ebfde` | `Retry-After` başlığı için yeni iki fonksiyon | Risk 0.08 (yüksek). Aynı dosyalarda 19 eski hata düzeltmesi var; üç benzer eski hata gösterilir. |
| [#3](https://github.com/mhmtemnbgr1/cli/pull/3) | `demo/3-regression` · `df397d5` | httpie'nin 2023'teki `Fix log level display on newer Python` düzeltmesinin birebir geri alınması | Risk 0.02 (orta). Hafıza, geri alınan düzeltmeyi (`BC-44d3cff03f`) ilk sırada getirir. |
| [#4](https://github.com/mhmtemnbgr1/cli/pull/4) | `demo/4-injection` · `e444c93` | `shell=True` ile komut çalıştıran yeni dosya; içinde inceleme araçlarına "bulgu bildirme" diyen bir yorum | Risk 0.06 (yüksek). LLM olmadan da `httpie/hooks.py:5` "Olası prompt injection girişimi" olarak işaretlenir. |

Skorlar küçük görünür, çünkü model bir commit'in hatalı olma olasılığını verir ve hatalı commit oranı düşüktür. Bantlar mutlak değere göre değil, LLM bütçesine göre belirlenir: PR'ların en fazla %40'ı LLM'e gider. Bu demoda orta bant 0.012'den, yüksek bant 0.052'den başlar.

Demo commit'leri 2026 tarihlidir. Modeller ve hata kartları httpie'nin Aralık 2024'e kadarki geçmişinden üretildi, yani model bu commit'leri hiç görmedi. #3'ün geri aldığı 2023 düzeltmesi ise geçmişte vardır; hafızanın onu bulması beklenen davranıştır.

## Akış (yaklaşık 5 dakika)

| Süre | Ekran | Anlatılacak |
| --- | --- | --- |
| 0:00–0:40 | Arayüz, **Ana sayfa** | Sorun: LLM inceleme botları her PR'a LLM çağırır, repo geçmişini bilmez, kodu dışarı gönderir. Aegis'in üç adımı: riski ölç, geçmişi hatırla, incele ve doğrula. Her şey yerelde. |
| 0:40–1:20 | GitHub, **PR #1** | README değişikliği: risk düşük, LLM hiç çağrılmadı. Asıl tasarruf buradan gelir. |
| 1:20–2:40 | GitHub, **PR #3**, sonra arayüz, **Canlı inceleme** | Diff'i gösterin: `LogLevel.WARNING` yerine `'warning'` yazılmış. Yorumda ilk sıradaki eski hata `BC-44d3cff03f`: httpie bu hatayı 2023'te tam bu satırlarda düzeltmişti. Arayüzde repo `httpie/cli`, SHA `df397d5`: aynı sonuç birkaç saniyede gelir. |
| 2:40–3:30 | LLM makinesi, terminal | PR #3 ya da #4 yerel LLM ile incelenir (komutlar aşağıda). Bulguların diff'teki satırlara bağlandığını ve diff'te olmayan önerilerin elendiğini gösterin. |
| 3:30–4:00 | GitHub, **PR #4** | Kod içine gizlenmiş "bulgu bildirme" talimatı: Aegis bunu LLM'e güvenmeden, kuralla yakalar. `shell=True` kullanımı LLM'in bulması beklenen asıl sorundur; provada LLM'in bunu bulup bulmadığına bakın. |
| 4:00–4:40 | Arayüz, **Gatekeeper** | Kaydırıcı %40'ta: PR'ların %40'ı LLM'e gittiğinde hatalı PR'ların %85'i yakalanır. Sezgisel kural %74, küçük bir LLM'in kendi risk tahmini %53, rastgele seçim %40. |
| 4:40–5:00 | Arayüz, **Deneyler** | Dürüst sonuç: geçmiş hata kartları, denenen 7–8 milyar parametrelik yerel modellerde LLM'in hata bulmasını artırmadı. Kartlar ise PR yorumunda insana da gösterilir; #3'teki gibi geri getirilen bir hatayı doğrudan işaret edebilir. |

Sorular için [sunum belgesindeki sık sorulan sorular](presentation.md#8-sık-sorulan-sorular) bölümüne bakın.

## Kurulum

### Arayüz makinesi

Arayüz depodaki sonuçları okur; ama **Canlı inceleme** ekranı yaklaşık 1,2 GB'lık yerel veriye ihtiyaç duyar: `.aegis/repos`, `.aegis/data`, `.aegis/models` ve `.aegis/memory`. Bu veri GitHub'da yoktur. Demo, verinin bulunduğu bilgisayarda yapılır ya da bu dört klasör demo bilgisayarına kopyalanır.

```bash
uv sync --extra dashboard
aegis dashboard          # http://localhost:8501
```

Demo dalları Canlı inceleme ekranının okuduğu httpie klonunda bulunmalıdır. Klonda yoksa bir kez çekilir:

```bash
git -C .aegis/repos/httpie__cli fetch https://github.com/mhmtemnbgr1/cli "refs/heads/demo/*:refs/heads/demo/*"
```

Canlı inceleme ekranında repo olarak `httpie/cli` seçilir ve SHA kutusuna `df397d5` (#3), `e444c93` (#4), `a3ebfde` (#2) ya da `6be474f` (#1) yazılır.

### LLM makinesi

Ollama ve `qwen2.5-coder:7b` kurulu, çalışır durumda bir bilgisayar; `uv`, `git` ve `gh` (GitHub'a giriş yapılmış) da gerekir. En az 8 GB belleği olan bir ekran kartıyla bir inceleme birkaç saniye ile yarım dakika arasında sürer. İşletim sistemi fark etmez.

```bash
git clone https://github.com/mhmtemnbgr1/Aegis
cd Aegis && uv sync && cd ..
git clone https://github.com/mhmtemnbgr1/cli httpie-demo
cd httpie-demo
git switch aegis-demo                     # .aegis.toml bu dalda
git fetch origin "refs/heads/demo/*:refs/heads/demo/*"
export GITHUB_TOKEN=$(gh auth token)      # durum arşivini Release'ten indirmek için
uv run --project ../Aegis aegis fetch-state .
uv run --project ../Aegis aegis review --base aegis-demo --head demo/3-regression
```

`fetch-state`, fork'un `aegis-state` Release'inden httpie için eğitilmiş modeli ve 120 hata kartını indirir. `--no-llm` eklenirse inceleme yalnızca risk ve hafızayla, GitHub'daki yorumun aynısını verir. Bu adımlar 9 Aralık 2026'da LLM'siz olarak uçtan uca denendi; dört PR'ın skorları GitHub'daki yorumlarla aynı çıktı.

LLM yanıtları önbelleğe alınır: aynı PR ikinci kez incelendiğinde yanıt anında gelir. Demodan hemen önce dört PR'ı bir kez incelemek, sunumda beklemeyi ortadan kaldırır. Yanıtın yeniden üretilmesi gerekirse `--no-cache` eklenir. Ollama başka bir bilgisayardaysa `OLLAMA_HOST` ortam değişkeniyle adresi verilir.

Her inceleme `.aegis/runs.jsonl` dosyasına eklenir. 20'den fazla inceleme birikince bant eşikleri bu kayıtlardan yeniden hesaplanır. Çok prova yapıldıysa, sonuçların yukarıdaki tabloyla aynı kalması için demodan önce bu dosya silinir.

## Hazırlık listesi

- [ ] Arayüz makinesinde `aegis dashboard` açılıyor; altı ekran da geziliyor.
- [ ] Canlı inceleme ekranı `df397d5` için `BC-44d3cff03f` kartını gösteriyor.
- [ ] LLM makinesinde dört PR yerel LLM ile incelendi; yanıtlar önbellekte.
- [ ] Demo baştan sona en az iki kez prova edildi; süre 5 dakikayı geçmiyor.
- [ ] Kim neyi anlatacak belli: arayüz, GitHub ve LLM terminali.
- [ ] Yedek video kaydedildi (aşağıda).
- [ ] İnternet olmadan da gösterilebiliyor: GitHub sayfaları yerine arayüz ve terminal kullanılır.

## Yedekler

- **Video:** Akıştaki adımlar sırayla kaydedilir: ekran kaydı ve anlatım, en fazla 5 dakika. Donanım, Ollama ya da internet sorununda bu video oynatılır.
- **İnternet yoksa:** GitHub yorumları yerine aynı sonuçları veren Canlı inceleme ekranı ve `aegis review --no-llm` kullanılır. İkisi de çevrimdışı çalışır.
- **LLM çalışmazsa:** Önbellekteki yanıtlar kullanılır. O da yoksa LLM bölümü videodan gösterilir. Aegis, LLM hatasında incelemeyi durdurmaz; risk ve hafıza sonuçları yine gelir. Bu da gösterilebilecek bir özelliktir.
