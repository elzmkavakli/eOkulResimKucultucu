<div align="center">
  <img src="assets/gazimtal_logo.png" alt="Elazığ Gazi MTAL Logosu" width="110" />
  <h1>e-Okul Fotoğraf Küçültme ve Hazırlama Programı</h1>
  <p><strong>Elazığ Gazi MTAL &bull; MKAVAKLI-2026</strong></p>
  <p>
    MEB e-Okul öğrenci fotoğraflarını tek tek veya sınıf klasörleri halinde toplu olarak resmi standartlara uygun hale getiren masaüstü uygulaması.
  </p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/GUI-PyQt5-41CD52?logo=qt&logoColor=white" alt="PyQt5" />
    <img src="https://img.shields.io/badge/OpenCV-Y%C3%BCz%20Alg%C4%B1lama-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV" />
    <img src="https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white" alt="Windows" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL%20v3-0F766E" alt="GNU GPL v3 Lisansı" /></a>
  </p>
</div>

---

## Ekran Görüntüsü

![e-Okul Fotoğraf Küçültme Programı Arayüzü](docs/screenshot.png)

## MEB e-Okul Standartları

Uygulama tüm çıktıları MEB e-Okul sisteminin kabul ettiği teknik özelliklere göre otomatik olarak doğrular ve üretir:

| Özellik | Varsayılan Değer | Açıklama |
| --- | --- | --- |
| **Çözünürlük** | `133 × 171 px` | Resmi e-Okul öğrenci vesikalık boyutu |
| **DPI** | `300 DPI` | JFIF başlığına doğrudan işlenir |
| **Dosya Boyutu** | `20 KB – 150 KB` | Kalite otomatik dengelenir; 20 KB altı dosyalara standart JPEG COM dolgusu uygulanır |
| **Dosya Formatı** | Gerçek Baseline RGB JPEG (`JFIF`) | Sahte `.jpg` (gerçekte `BMP`/`PNG`) dosyaları gerçek JPEG'e dönüştürülür |

## Özellikler

- **Sahte JPG (BMP/PNG) Tespiti:** Dosya uzantısı `.jpg` olduğu halde ikili başlığı `BMP`, `PNG`, `WEBP` vb. olan bozuk/uyumsuz dosyaları otomatik algılar ve gerçek baseline JPEG'e çevirir.
- **OpenCV Yüz Odaklı Akıllı Vesikalık Kırpma:** Geniş veya telefonla çekilmiş fotoğraflarda öğrencinin yüzünü otomatik tespit ederek baş ve omuz boşluklarıyla vesikalık oranında ortalar.
- **5 Farklı Kadraj Modu:**
  1. *Yüz Odaklı Akıllı Vesikalık (OpenCV - Önerilen)*
  2. *Üstten Odaklı Vesikalık Kırp*
  3. *Ortadan Kırp*
  4. *Orantılı Sığdır (Beyaz Dolgulu)*
  5. *Tam Esnet (133×171)*
- **Canlı Önce / Sonra Önizleme:** Listeden seçilen herhangi bir fotoğrafın piksel, gerçek format, DPI, KB boyutu ve algılanan yüz çerçevesini anlık gösterir.
- **Toplu Sınıf Klasörü & Sürükle-Bırak:** Sınıf alt klasörlerini tarar, çıktı klasöründe aynı sınıf klasör yapısını korur.
- **Akıllı Dosya Adlandırma:** Orijinal dosya adını koruyabilir (`1203 AD SOYAD.jpg`) veya e-Okul Hızlı Resim için otomatik olarak yalnızca okul numarasına (`1203.jpg`) çevirebilir.
- **Boş (Bembeyaz) Fotoğraf Tespiti ve Raporu:** Tamamen beyaz/boş dosyaları filtreler, isteğe bağlı olarak çıktıdan hariç tutar ve işlem sonunda `eOkul_Raporu.txt` raporu oluşturur.
- **%100 Çevrimdışı ve Güvenli (KVKK Uyumlu):** Tüm görüntü işleme yerel bilgisayarda yapılır; hiçbir öğrenci fotoğrafı internete veya harici bir sunucuya gönderilmez.

## Kurulum ve Kullanım

### 1. Hazır Windows Uygulaması (Önerilen)

Python kurulumuna gerek kalmadan [Releases](https://github.com/elzmkavakli/eOkulResimKucultucu/releases/latest) sayfasından `eOkulResimKucultucu.exe` dosyasını indirip doğrudan çift tıklayarak çalıştırabilirsiniz.

### 2. Python Kaynak Kodundan Çalıştırma

```bash
git clone https://github.com/elzmkavakli/eOkulResimKucultucu.git
cd eOkulResimKucultucu
pip install -r requirements.txt
python main.py
```

### 3. Tek Dosya `.exe` Derleme

```bash
pip install -r requirements.txt
python build_exe.py
```

Derleme tamamlandığında tek dosya halinde taşınabilir `eOkulResimKucultucu.exe` proje ana klasöründe oluşturulur.

## Proje Yapısı

```text
eOkulResimKucultucu/
├── main.py                                   # PyQt5 masaüstü arayüzü ve toplu işlem akışı
├── eokul_core.py                             # Format tespiti, OpenCV yüz kırpma ve JPEG motoru
├── build_exe.py                              # PyInstaller tek dosya .exe derleme betiği
├── make_icon.py                              # Dairesel okul logosu PNG ve .ico üretici
├── requirements.txt                          # Python bağımlılıkları
├── LICENSE                                   # GNU GPL v3 lisansı
├── THIRD-PARTY-NOTICES.txt                   # 3. parti kütüphane ve okul logosu bildirimleri
├── assets/
│   ├── app_icon.ico                          # Çok boyutlu Windows uygulama ikonu
│   ├── app_icon.png                          # Uygulama ikonu (PNG)
│   ├── gazimtal_logo.png                     # Şeffaf dairesel Elazığ Gazi MTAL logosu
│   ├── images.jpeg                           # Kaynak logo görseli
│   └── haarcascade_frontalface_default.xml   # OpenCV Haar Cascade yüz algılama modeli
└── docs/
    └── screenshot.png                        # Arayüz ekran görüntüsü
```

## İlgili Sürüm

- C# (.NET 5.0 Windows Forms) sürümü: [elzmkavakli/eOkulResimKucultucuCS](https://github.com/elzmkavakli/eOkulResimKucultucuCS)

## Lisans

Bu proje, arayüz katmanında kullanılan **PyQt5** ile tam uyumluluk kapsamında **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** lisansı altında açık kaynak olarak sunulmaktadır.

Üçüncü parti kütüphane lisansları ve Elazığ Gazi MTAL kurumsal logo bildirimleri için [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt) dosyasına bakabilirsiniz.
