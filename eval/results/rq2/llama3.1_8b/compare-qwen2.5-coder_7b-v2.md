# Karşılaştırma (revert seti): a = qwen2.5-coder:7b v2, b = llama3.1:8b v2

`eval/rq2.py karsilastir` ile üretilir. Örnekler: tümü; yalnız iki koşuda da başarılı olanlar sayılır. Satır toleransı ±3. Tespit: hatalı satırı gösteren bulgu; yanlış alarm: temiz commit'te en az bir bulgu.

| Varyant | Hatalı | Temiz | Tespit a | Tespit b | McNemar p | Yanlış alarm a | Yanlış alarm b | McNemar p | Bulgu a | Bulgu b |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 297 | 297 | 134 | 101 | 0.007 | 144 | 121 | 0.050 | 356 | 307 |
| placebo | 293 | 297 | 121 | 55 | 0.000 | 129 | 74 | 0.000 | 328 | 176 |
| vector | 294 | 296 | 108 | 62 | 0.000 | 130 | 86 | 0.000 | 286 | 201 |
| hybrid | 294 | 297 | 111 | 59 | 0.000 | 123 | 72 | 0.000 | 282 | 177 |
