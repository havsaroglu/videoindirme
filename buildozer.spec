[app]

# Uygulama adı
title = Video Indirici

# Paket adı (küçük harf, boşluksuz)
package.name = videoindirici

# Paket etki alanı
package.domain = org.ornek

# Kaynak dizin (main.py burada bulunur)
source.dir = .

# Dahil edilecek dosya uzantıları
source.include_exts = py,png,jpg,kv,atlas

# Masaüstü/derleme klasörlerini ve test dosyalarını APK dışında tut
source.exclude_dirs = tests, bin, .git, .venv, .buildozer, __pycache__, .github, dist, build
source.exclude_patterns = test_*.py, app.py, baslat.bat

# Uygulama sürümü
version = 0.1.0

# Bağımlılıklar (Android'de saf Python olarak güvenli paketler)
# Not: İsteğe bağlı olarak ffmpeg eklenebilir, ancak CI derleme süresini
# ciddi ölçüde uzatır; varsayılan olarak tek parça formatlar kullanılır.
requirements = python3,kivy,yt-dlp,certifi

# Ekran yönü
orientation = portrait

# Tam ekran kapalı
fullscreen = 0

# Android izinleri
android.permissions = INTERNET,WRITE_EXTERNAL_STORAGE,READ_EXTERNAL_STORAGE

# Hedef ve minimum Android API sürümleri
android.api = 33
android.minapi = 24

# CI ortamında Android SDK lisanslarını otomatik kabul et
android.accept_sdk_license = True

# Hedef CPU mimarileri
android.archs = arm64-v8a, armeabi-v7a

# APK derlenirken AndroidX kullan
android.enable_androidx = True

[buildozer]

# Hata ayıklama günlük düzeyi (0-2)
log_level = 2

# Root uyarısını CI ortamları için bastır
warn_on_root = 0
