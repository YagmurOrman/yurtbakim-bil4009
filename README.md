
# YurtBakım

**BİL 4009 · Yazılım Gereksinim Analizi · Çalışan proje demosu**

Öğrencinin arıza bildiriminden teknik çözümü doğrulamasına ve oda eşyalarının teslimde karşılaştırılmasına kadar geçen süreci tek uygulamada takip eder. Örnek veride Kıyı Öğrenci Yurtları iki tesiste faaliyet gösterir. Ufuk Öğrenci Yurdu, kurum ayrımını denemek için eklenmiştir.

## 1. Kurulum ve çalıştırma

Python 3.10 veya üstü yeterlidir. Windows PowerShell'de ZIP'i açıp bu klasörde şu komutları çalıştırın.

    python -m pip install -r requirements.txt
    python app.py

Tarayıcıda **http://127.0.0.1:8000** adresini açın. Komut ilk açılışta örnek verileri data/yurtbakim.sqlite3 dosyasına ekler. Sonraki açılışlarda yaptığınız işlemler korunur. Fotoğraf ve QR için requirements.txt bağımlılıkları kullanılır. Sunucu, ağ erişimi ve ayrı bir veritabanı kurulumu gerektirmeden yerelde çalışır. Python paketlerinin ilk kurulumu için paket kaynağına erişim gerekebilir.

**Yeni bildirim:** Öğrenci yalnızca bağlı olduğu binanın kayıtlı odaları ve ortak alanlarından seçim yapabilir. Demirbaş seçimi konuma göre filtrelenir. Diğer odaların teslim tutanaklarına veya ayrıntılı demirbaş kayıtlarına erişim izinleri değişmez.

İlk çalıştırmada veya mevcut veritabanının ilk güncellenmesinde örnek odalar, ortak alanlar ve demirbaşlar eklenir. Önceki bildirimler, kullanıcılar, envanter durumları ve teslim sürümleri korunur. Yeni demirbaşlar geçmiş teslim tutanaklarına geriye dönük eklenmez.

## 2. Demo hesapları

Bütün hesapların parolası **YurtDemo!2026**. Yönetici ve işletmeci girişlerinde ikinci doğrulama alanını doldurun. Uygulama çalışırken başka bir PowerShell açıp proje klasöründe ilgili komutu girin. Kod yaklaşık 30 saniyede değişir ve her kod bir defa kullanılabilir.

| Rol | E-posta | Demo kodu |
|---|---|---|
| Öğrenci · Deniz Kaya | ogrenci@demo.test | — |
| Öğrenci · Ece Arslan | ece@demo.test | — |
| Teknisyen · Kuzey | teknisyen@demo.test | — |
| Yurt müdürü · Kuzey | mudur@demo.test | python app.py --otp mudur |
| İşletmeci · Kıyı | isletmeci@demo.test | python app.py --otp isletmeci |
| Yurt müdürü · Doğu | dogu-mudur@demo.test | python app.py --otp dogu-mudur |
| İşletmeci · Ufuk | diger@demo.test | python app.py --otp diger |

Hesapları aynı anda açık tutmak için ayrı tarayıcı profilleri kullanabilirsiniz. Tek bir tarayıcı profilinde kullanıcı değiştirmek için sağ üstten çıkış yapın.

## 3. Sunum akışı

1. Deniz hesabıyla **Yeni bildirim** açın. Oda 204, Mobilya ve çalışma masasını seçin. Bir açıklama yazın. İsterseniz JPEG veya PNG ekleyin. Başarı sayfasında BLD numarası oluşur.
2. Kuzey müdürü hesabına geçin. **Atanmamış** listesindeki yeni işi açın. Kerem Demir'i, Yüksek önceliği ve çalışma masasını seçip kaydedin.
3. Teknisyen hesabında işi açın. Önce **Bekliyor** seçip parça bekleme gerekçesi yazın. Ardından **Çözüm bildir** seçip uygulanan işlemi açıklayın.
4. Deniz ile aynı bildirimi açın. Gerekçe girerek **Yeniden aç** seçeneğini kullanın. Teknisyen olarak yeniden çözüm girin ve Deniz hesabında **Çözümü doğrula** seçeneğiyle kapatın. İşlem geçmişini gösterin.
5. Müdür hesabında **Envanter → KB-204-M01** ayrıntısını açın. Masa durumunu **Hasarlı** yapıp gerekçe girin. QR etiketi ve ilişkili iş listesini gösterin.
6. Müdür hesabında **Oda teslimleri → TSL-0001** kaydına çıkış sürümü ekleyin. Giriş ile çıkış farkına bakın. Deniz ile aynı kayda bir itiraz ekleyin. Müdür olarak yanıtlayın ve CSV'yi indirin.
7. Müdür hesabıyla çıkışı işlenen Deniz'e örneğin Oda 205 için yeni teslim açın. Deniz eski oda teslimini ve eski odanın demirbaş detayını artık açamaz.
8. Kıyı işletmecisi hesabında iki binanın özetine bakın. **Geciken** filtresini ve iş CSV'sini açın. Ufuk işletmecisi hesabına geçince Kıyı kayıtları görünmez. Ece hesabıyla Deniz'in bildirim adresini açmayı deneyerek öğrenci ayrımını gösterin.

### CSV örnekleri

Program içinden **Envanter → CSV ile yükle** bölümünde oda ve demirbaş şablonları indirilebilir. Önce oda şablonunu, sonra demirbaş şablonunu kullanabilirsiniz. Sistem aynı bina ve kattaki oda adını eşleştirir ve veri kaynağını işlem günlüğüne kaydeder. Bir satır geçersizse dosyanın tamamı geri alınır.

### Veri yedeği ve temiz demo

    python app.py --backup data/yedek-01.sqlite3

Sunucu kapalıyken yedeği ayrı veritabanı olarak açabilirsiniz. Farklı bir PowerShell oturumunda aşağıdaki gibi seçip uygulamayı başlatın.

    $env:YURTBAKIM_DB = "data/yedek-01.sqlite3"
    python app.py --port 8001

Yeni demo verisi oluşturmak için YURTBAKIM_DB değişkenini henüz mevcut olmayan bir SQLite dosyasına yönlendirin. Varsayılan veritabanına dönmek için yeni PowerShell oturumu açın.

### Kabul testlerini çalıştırma

    python -m unittest -v

Her senaryo geçici SQLite dosyası ve yerel HTTP sunucusuyla çalışır. Demo veritabanına yazmaz. Kullanılabilirlik, pilot ve canlı işletim sınırları için PROJE-NOTU.md dosyasına bakın.
