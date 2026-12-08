# Karşılaştırma (revert seti): a = qwen2.5-coder:7b v2, b = qwen2.5-coder:7b v3

`eval/rq2.py karsilastir` ile üretilir. Örnekler: ilk 120; yalnız iki koşuda da başarılı olanlar sayılır. Satır toleransı ±3. Tespit: hatalı satırı gösteren bulgu; yanlış alarm: temiz commit'te en az bir bulgu.

| Varyant | Hatalı | Temiz | Tespit a | Tespit b | McNemar p | Yanlış alarm a | Yanlış alarm b | McNemar p | Bulgu a | Bulgu b |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| none | 59 | 60 | 28 | 17 | 0.007 | 29 | 18 | 0.013 | 66 | 40 |
| hybrid | 57 | 59 | 24 | 21 | 0.508 | 34 | 21 | 0.004 | 66 | 43 |
