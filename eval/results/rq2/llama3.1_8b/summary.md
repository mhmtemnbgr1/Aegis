# RQ2 sonuçları (revert seti) — llama3.1:8b

`eval/rq2.py ozet` ile üretilir. Satır eşleşme toleransı ±3. Yalnız tüm varyantlarda başarılı sonucu olan örnekler sayılır (eşleştirilmiş tasarım).

## Tüm örnekler

| Varyant | Örnek | Precision | Recall (satır) | F1 | Tespit (hatalı) | Yanlış alarm (temiz) | Hata | Ort. süre | Ort. girdi token |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 589 | %96,2 | %16,1 | %27,6 | 100/295 | 121/294 | 2 | 3.6 sn | 2200 |
| placebo | 589 | %93,0 | %7,8 | %14,5 | 54/295 | 72/294 | 3 | 3.8 sn | 3745 |
| vector | 589 | %95,5 | %10,7 | %19,3 | 61/295 | 87/294 | 5 | 4.3 sn | 4114 |
| hybrid | 589 | %96,4 | %9,6 | %17,5 | 58/295 | 71/294 | 2 | 3.5 sn | 4231 |

**McNemar — Tespit (hatalı commit):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 33 | 75 | 0.000 | 0.000 |
| hybrid − placebo | 41 | 37 | 0.734 | 1.000 |
| vector − none | 33 | 72 | 0.000 | 0.001 |
| vector − placebo | 42 | 35 | 0.494 | 1.000 |
| placebo − none | 26 | 72 | 0.000 | 0.000 |
| hybrid − vector | 23 | 26 | 0.775 | 1.000 |

**McNemar — Yanlış alarm (temiz):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 36 | 86 | 0.000 | 0.000 |
| hybrid − placebo | 41 | 42 | 1.000 | 1.000 |
| vector − none | 40 | 74 | 0.002 | 0.007 |
| vector − placebo | 49 | 34 | 0.124 | 0.248 |
| placebo − none | 30 | 79 | 0.000 | 0.000 |
| hybrid − vector | 22 | 38 | 0.052 | 0.156 |

## Bilgi kesiminden sonraki commit'ler (#55)

| Varyant | Örnek | Precision | Recall (satır) | F1 | Tespit (hatalı) | Yanlış alarm (temiz) | Hata | Ort. süre | Ort. girdi token |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 37 | %93,8 | %10,5 | %18,9 | 15/33 | 1/4 | 1 | 3.1 sn | 2155 |
| placebo | 37 | %88,9 | %3,9 | %7,5 | 7/33 | 0/4 | 1 | 2.6 sn | 3964 |
| vector | 37 | %93,3 | %10,5 | %18,8 | 14/33 | 1/4 | 1 | 4.5 sn | 4379 |
| hybrid | 37 | %93,3 | %10,5 | %18,8 | 13/33 | 0/4 | 1 | 3.3 sn | 4515 |

**McNemar — Tespit (hatalı commit):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 6 | 8 | 0.791 | 1.000 |
| hybrid − placebo | 8 | 2 | 0.109 | 0.438 |
| vector − none | 6 | 7 | 1.000 | 1.000 |
| vector − placebo | 9 | 2 | 0.065 | 0.344 |
| placebo − none | 3 | 11 | 0.057 | 0.344 |
| hybrid − vector | 5 | 6 | 1.000 | 1.000 |

**McNemar — Yanlış alarm (temiz):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 0 | 1 | 1.000 | 1.000 |
| hybrid − placebo | 0 | 0 | 1.000 | 1.000 |
| vector − none | 0 | 0 | 1.000 | 1.000 |
| vector − placebo | 1 | 0 | 1.000 | 1.000 |
| placebo − none | 0 | 1 | 1.000 | 1.000 |
| hybrid − vector | 0 | 1 | 1.000 | 1.000 |

## Elle doğrulanmış alt küme (#69)

| Varyant | Örnek | Precision | Recall (satır) | F1 | Tespit (hatalı) | Yanlış alarm (temiz) | Hata | Ort. süre | Ort. girdi token |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 33 | %0,0 | %0,0 | %0,0 | 0/0 | 11/33 | 0 | 2.6 sn | 2354 |
| placebo | 33 | %0,0 | %0,0 | %0,0 | 0/0 | 7/33 | 0 | 6.1 sn | 4120 |
| vector | 33 | %0,0 | %0,0 | %0,0 | 0/0 | 12/33 | 0 | 6.9 sn | 4692 |
| hybrid | 33 | %0,0 | %0,0 | %0,0 | 0/0 | 9/33 | 0 | 3.3 sn | 4526 |

**McNemar — Tespit (hatalı commit):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 0 | 0 | 1.000 | 1.000 |
| hybrid − placebo | 0 | 0 | 1.000 | 1.000 |
| vector − none | 0 | 0 | 1.000 | 1.000 |
| vector − placebo | 0 | 0 | 1.000 | 1.000 |
| placebo − none | 0 | 0 | 1.000 | 1.000 |
| hybrid − vector | 0 | 0 | 1.000 | 1.000 |

**McNemar — Yanlış alarm (temiz):**

| Karşılaştırma | Yalnız ilki | Yalnız ikincisi | p | p (Holm) |
| --- | --- | --- | --- | --- |
| hybrid − none | 6 | 8 | 0.791 | 1.000 |
| hybrid − placebo | 5 | 3 | 0.727 | 1.000 |
| vector − none | 7 | 6 | 1.000 | 1.000 |
| vector − placebo | 6 | 1 | 0.125 | 0.750 |
| placebo − none | 5 | 9 | 0.424 | 1.000 |
| hybrid − vector | 3 | 6 | 0.508 | 1.000 |

