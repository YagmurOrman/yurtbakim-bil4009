
# YurtBakım uygulama ve kabul notu

**İzmir Bakırçay Üniversitesi · Bilgisayar Mühendisliği · BİL 4009**

**Dayanak** *Öğrenci Yurtları İçin Arıza Bildirimi ve Oda Envanteri Takip Platformu*, Kasım 2026, Bölüm 3.  
**Teslim kapsamı** Çalışan yerel demo, kaynak kod, SQLite şeması, sentetik örnek kayıtlar, kurulum adımları ve kabul testleri.

## Mimari

Tarayıcı, Python HTTP uygulamasına form ve sayfa istekleri gönderir. Yetkilendirme ve durum geçişleri sunucuda uygulanır. SQLite dış anahtarlar ve benzersizlik kurallarıyla temel veri bütünlüğünü sağlar. Yazma istekleri işlem içinde tamamlanır. HTML/CSS arayüzü küçük ekranlara uyarlanır. JavaScript, konuma göre demirbaş seçimini ve çevrimdışı gönderim geri bildirimini yönetir. Kurulum yükünü azaltmak amacıyla rapordaki React, Django ve PostgreSQL önerisi yerine Python ve SQLite seçildi.

| Varlık | İlişki |
|---|---|
| Kurum, tesis, bina, konum | Kurumun tesisleri, tesisin binaları, binanın kat ve oda/ortak alanları bulunur. Sözleşme kapasitesi tesis üzerinde saklanır. |
| Öğrenci ve oda teslimi | Öğrencinin bağlı olduğu bina ve güncel oda, teslimde kullanılan oda ile ilişkilidir. Bir öğrencide aynı anda tek açık teslim olabilir. |
| Oda ve demirbaş | Kurum içinde benzersiz demirbaş kodu, konum, adet, durum ve takip biçimi saklanır. |
| Bildirim ve iş emri | Bir iş emrine birden fazla kişisel bildirim bağlanabilir. İş emri konuma ve isteğe bağlı olarak demirbaşa bağlıdır. |
| Teslim, sürüm ve itiraz | Teslim sürümü eşyaların o andaki kopyasını, işlemi yapanı ve tarihi saklar. İtiraz belirli bir sürüme bağlanır. |
| Denetim kaydı | İş, envanter ve teslim değişiklikleri işlemi yapan kişi, kapsam ve zamanla yazılır. |

### İş emri geçişleri

    Yeni → Atandı → İşlemde / Bekliyor → Çözüm onayında → Kapalı
                                            ↓                 ↓
                                       Yeniden açıldı ←───────┘

Müdür devam eden işi gerekçeyle iptal edebilir veya aynı konumdaki başka bir iş emriyle birleştirebilir. Teknisyen bekleme gerekçesi veya çözüm özeti girer. Öğrenci çözümü doğrular ya da gerekçeyle yeniden açar. Mükerrer bildirimlerde her öğrenci kendi bildirim metnini ve fotoğrafını görür. Ortak iş emrinin teknik durumu bütün bağlı bildirimlerde görünür.

## Gereksinim ve kabul matrisi

| Gereksinim | Beklenen davranış | Kabul kanıtı |
|---|---|---|
| FR01 · Öğrenci bildirimi | Zorunlu alanlar doğrulanır, kendi binasındaki kayıtlı oda veya ortak alan seçilir, benzersiz BLD no gösterilir. Aynı tekrar anahtarı tek kayıt oluşturur. | Oluşturma, eksik açıklama, kapsam dışı bina, CSRF ve tekrar gönderim testi |
| FR02 · Atama ve kayıt geçmişi | Müdür kendi binasının teknisyenini atar. Öncelik ve durum işlemleri kayda gider. İptal gerekçesi ve mükerrerde ana iş gerekir. | Yetkisiz atama, yanlış ana iş, geçerli atama, iptal ve birleştirme testi |
| FR03 · Teknik çözüm | Teknisyen yalnızca atanan işe erişir. Çözüm özeti gerekir. Öğrenci doğrular veya gerekçeyle yeniden açar. | Bekleme nedeni, çözüm özeti, yeniden açma ve kapanış testi |
| FR04 · Sürümlü teslim | Giriş ve çıkış karşılaştırılır. Düzeltme ayrı sürüm olur. Öğrenci sürüme itiraz eder, müdür yanıtlar. | Önceki sürümü görüntüleme, itiraz, yanıt ve oda değişimi testi |
| FR05 · Dışa aktarım | Müdür kendi binasını, işletmeci kendi kurumunu aktarır. | CSV içe/dışa aktarım, hatalı dosyada geri alma, kurum ayrımı ve yedek testi |
| Güvenlik | Oturum, ikinci doğrulama, özel dosya erişimi ve kurum/rol denetimi uygulanır. | İkinci doğrulama reddi, geçersiz fotoğraf, öğrenci fotoğraf erişimi ve bina/kurum sınırı testi |

## Teknik kararlar ve pilot hazırlığı

- Proje yalnızca sentetik veriyle gösterim için hazırlanmıştır. Müdür ve işletmeci için süreli TOTP kodu, öğrenci ve teknisyen için parola kullanılır. Demo kodu yerel komutla üretilir. Üretim için dış hesap sağlama, MFA kurulumu/kurtarma, HTTPS ve süreli yetkilendirilmiş destek erişimi gerekir.
- Fotoğraflar JPEG/PNG olarak açılır, boyut ve çözünürlük sınırından geçirilir ve meta verisiz JPEG olarak yeniden kodlanır. Fotoğraf erişimi ilgili bildirim yetkisiyle, oturumla ve beş dakikalık imzalı bağlantıyla sınırlıdır. Üretim planı ayrı zararlı yazılım taramasını kapsar.
- Oda değişimi müdürün yetkili olduğu bina içinde gösterilir. Çıkış sürümü açıldığında öğrenci itirazı sunabilir. Yeni oda atandıktan sonra eski oda teslimi ve eski oda demirbaşı öğrenci hesabından erişilemez. Binalar arası devir, hesap yönetimi ve saklama süresi iş akışları pilot öncesi kurumla netleştirilmelidir.
- Yedek aracı, çalışan SQLite veritabanının tutarlı kopyasını alır ve bütünlük denetimi yapar. Düzenli yedekleme takvimi, korumalı yedek saklama alanı ve geri yükleme sorumlusu gerçek kurulumda belirlenir.
- QR etiketi, kimlik bilgisi içermeyen demirbaş adresini taşır. Varsayılan adres yerel bilgisayara aittir. Telefonla tarama için cihazın erişebildiği demo kök adresi ve QR etiketinin üretildiği adres eşleşmelidir.
- Pilot değerlendirmesinde dijital kayıt kapsaması, tekrar iletişim, idari süre, kapanış bütünlüğü ve itirazların işleyişi ölçülebilir. İlk olarak iki binada aynı senaryolar denenebilir. Gerçek katılımcı, görüşme veya pilot sonucu bu pakette bulunmaz.

## Yapay zekâ kullanım beyanı

OpenAI Codex, uygulama kaynak kodunun, sentetik örnek verinin, kabul testlerinin ve bu uygulama notunun hazırlanmasında kullanıldı. Ders teslimi öncesinde ekip kendi ortamında uygulamayı çalıştırıp demo adımlarını ve akademik beyanı gözden geçirebilir.
