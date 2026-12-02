"""Android (Kivy) arayüz giriş noktası.

Masaüstü sürümü için app.py kullanılmaya devam eder; Buildozer bu dosyayı
(main.py) Android uygulamasının giriş noktası olarak paketler.
"""

from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Callable

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.utils import platform

from downloader import (
    AUDIO_QUALITY_OPTIONS,
    DownloadCancelledError,
    DownloadProgress,
    DownloadResult,
    VIDEO_QUALITY_OPTIONS,
    VideoInfo,
    download_video,
    fetch_video_info,
    find_ffmpeg,
    format_duration,
    validate_url,
)


def _configure_android_ssl() -> None:
    """Android üzerinde yt-dlp SSL doğrulaması için certifi sertifikalarını ayarlar."""
    try:
        import certifi  # type: ignore[import-not-found]

        ca_path = certifi.where()
        if ca_path and os.path.isfile(ca_path):
            os.environ.setdefault("SSL_CERT_FILE", ca_path)
            os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_path)
    except Exception:
        pass


def _request_android_storage_permissions() -> None:
    if platform != "android":
        return
    try:
        from android.permissions import Permission, request_permissions  # type: ignore[import-not-found]

        request_permissions(
            [
                Permission.INTERNET,
                Permission.WRITE_EXTERNAL_STORAGE,
                Permission.READ_EXTERNAL_STORAGE,
            ]
        )
    except Exception:
        pass


def _resolve_download_dir(app_data_dir: str) -> Path:
    """Platforma göre yazılabilir varsayılan indirme klasörünü döndürür."""
    if platform == "android":
        try:
            from android.storage import primary_external_storage_path  # type: ignore[import-not-found]

            candidate = Path(primary_external_storage_path()) / "Download" / "VideoIndirici"
            candidate.mkdir(parents=True, exist_ok=True)
            test_file = candidate / ".write_test"
            test_file.touch()
            test_file.unlink()
            return candidate
        except Exception:
            fallback = Path(app_data_dir) / "downloads"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback

    downloads = Path.home() / "Downloads"
    if downloads.exists():
        return downloads
    return Path(app_data_dir)


class ResponsiveLabel(Label):
    """Genişliğe göre metni otomatik saran Kivy etiketi."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self.bind(width=self._update_text_size)

    def _update_text_size(self, _instance: object, value: float) -> None:
        self.text_size = (max(value - dp(8), 0), None)


class VideoDownloaderMobileApp(App):
    """Kivy tabanlı mobil video indirme uygulaması."""

    def build(self) -> ScrollView:
        self.title = "Havsaroglu Video İndirici"
        _configure_android_ssl()
        _request_android_storage_permissions()

        self._video_label_to_key = {opt.label: opt.key for opt in VIDEO_QUALITY_OPTIONS}
        self._audio_label_to_key = {opt.label: opt.key for opt in AUDIO_QUALITY_OPTIONS}
        self._cancel_event: threading.Event | None = None
        self._is_busy = False
        self._download_dir = _resolve_download_dir(self.user_data_dir)

        root_scroll = ScrollView(do_scroll_x=False)
        layout = BoxLayout(
            orientation="vertical",
            padding=dp(16),
            spacing=dp(12),
            size_hint_y=None,
        )
        layout.bind(minimum_height=layout.setter("height"))

        # Başlık
        layout.add_widget(
            Label(
                text="Linkten Video İndirici",
                font_size=dp(22),
                bold=True,
                size_hint_y=None,
                height=dp(36),
            )
        )

        ffmpeg_text = (
            "FFmpeg: Hazır (Full HD + MP3)"
            if find_ffmpeg()
            else "Android modu (tek parça formatlar)"
        )
        layout.add_widget(
            Label(
                text=ffmpeg_text,
                font_size=dp(12),
                color=(0.75, 0.75, 0.75, 1),
                size_hint_y=None,
                height=dp(22),
            )
        )

        # URL girişi
        layout.add_widget(
            Label(
                text="Video Bağlantısı (URL)",
                font_size=dp(14),
                bold=True,
                size_hint_y=None,
                height=dp(24),
                halign="left",
            )
        )
        self.url_input = TextInput(
            hint_text="https://...",
            multiline=False,
            size_hint_y=None,
            height=dp(44),
            font_size=dp(14),
        )
        layout.add_widget(self.url_input)

        url_buttons = BoxLayout(
            orientation="horizontal",
            spacing=dp(10),
            size_hint_y=None,
            height=dp(44),
        )
        self.paste_btn = Button(text="Yapıştır", on_release=lambda _x: self._paste_url())
        self.fetch_btn = Button(text="Bilgileri Getir", on_release=lambda _x: self.start_fetch_info())
        url_buttons.add_widget(self.paste_btn)
        url_buttons.add_widget(self.fetch_btn)
        layout.add_widget(url_buttons)

        # Video özeti
        self.info_title_lbl = ResponsiveLabel(
            text="Henüz video bilgisi getirilmedi.",
            font_size=dp(15),
            bold=True,
            size_hint_y=None,
            height=dp(48),
        )
        self.info_meta_lbl = ResponsiveLabel(
            text="",
            font_size=dp(13),
            color=(0.8, 0.8, 0.8, 1),
            size_hint_y=None,
            height=dp(44),
        )
        layout.add_widget(self.info_title_lbl)
        layout.add_widget(self.info_meta_lbl)

        # Video kalitesi seçimi
        layout.add_widget(
            Label(
                text="Video Kalitesi",
                font_size=dp(14),
                bold=True,
                size_hint_y=None,
                height=dp(24),
            )
        )
        self.video_quality_spinner = Spinner(
            text=VIDEO_QUALITY_OPTIONS[0].label,
            values=[opt.label for opt in VIDEO_QUALITY_OPTIONS],
            size_hint_y=None,
            height=dp(44),
        )
        layout.add_widget(self.video_quality_spinner)

        # Sadece ses (MP3) kalitesi seçimi
        layout.add_widget(
            Label(
                text="Sadece Ses (MP3) Kalitesi",
                font_size=dp(14),
                bold=True,
                size_hint_y=None,
                height=dp(24),
            )
        )
        self.audio_quality_spinner = Spinner(
            text=AUDIO_QUALITY_OPTIONS[1].label,
            values=[opt.label for opt in AUDIO_QUALITY_OPTIONS],
            size_hint_y=None,
            height=dp(44),
        )
        layout.add_widget(self.audio_quality_spinner)

        # Kayıt klasörü bilgisi
        self.dir_lbl = ResponsiveLabel(
            text=f"Kayıt klasörü: {self._download_dir}",
            font_size=dp(12),
            color=(0.75, 0.75, 0.75, 1),
            size_hint_y=None,
            height=dp(40),
        )
        layout.add_widget(self.dir_lbl)

        # İlerleme
        self.progress_bar = ProgressBar(max=100, value=0, size_hint_y=None, height=dp(24))
        layout.add_widget(self.progress_bar)

        self.status_lbl = ResponsiveLabel(
            text="Hazır. Bir video bağlantısı yapıştırıp indirmeyi başlatabilirsiniz.",
            font_size=dp(14),
            size_hint_y=None,
            height=dp(44),
        )
        self.detail_lbl = ResponsiveLabel(
            text="",
            font_size=dp(12),
            color=(0.8, 0.8, 0.8, 1),
            size_hint_y=None,
            height=dp(26),
        )
        layout.add_widget(self.status_lbl)
        layout.add_widget(self.detail_lbl)

        # İndir / İptal butonları
        actions = BoxLayout(
            orientation="horizontal",
            spacing=dp(10),
            size_hint_y=None,
            height=dp(48),
        )
        self.download_video_btn = Button(
            text="Video İndir",
            background_color=(0.15, 0.55, 0.9, 1),
            on_release=lambda _x: self.start_video_download(),
        )
        self.download_audio_btn = Button(
            text="Ses İndir (MP3)",
            background_color=(0.18, 0.65, 0.45, 1),
            on_release=lambda _x: self.start_audio_download(),
        )
        self.cancel_btn = Button(
            text="İptal Et",
            disabled=True,
            on_release=lambda _x: self.cancel_download(),
        )
        actions.add_widget(self.download_video_btn)
        actions.add_widget(self.download_audio_btn)
        actions.add_widget(self.cancel_btn)
        layout.add_widget(actions)

        root_scroll.add_widget(layout)
        return root_scroll

    def _run_on_ui(self, fn: Callable[[], None]) -> None:
        Clock.schedule_once(lambda _dt: fn(), 0)

    def _set_busy(self, busy: bool, *, allow_cancel: bool = False) -> None:
        self._is_busy = busy
        self.url_input.disabled = busy
        self.paste_btn.disabled = busy
        self.fetch_btn.disabled = busy
        self.video_quality_spinner.disabled = busy
        self.audio_quality_spinner.disabled = busy
        self.download_video_btn.disabled = busy
        self.download_audio_btn.disabled = busy
        self.cancel_btn.disabled = not (busy and allow_cancel)

    def _paste_url(self) -> None:
        text = Clipboard.paste() or ""
        if text.strip():
            self.url_input.text = text.strip()
        else:
            self.status_lbl.text = "Panoda yapıştırılacak metin bulunamadı."

    def start_fetch_info(self) -> None:
        if self._is_busy:
            return
        try:
            url = validate_url(self.url_input.text)
        except ValueError as exc:
            self.status_lbl.text = str(exc)
            return

        self.progress_bar.value = 0
        self.status_lbl.text = "Video bilgileri alınıyor..."
        self.detail_lbl.text = ""
        self._set_busy(True, allow_cancel=False)

        def _worker() -> None:
            try:
                info = fetch_video_info(url)
                self._run_on_ui(lambda: self._on_info_success(info))
            except Exception as exc:
                self._run_on_ui(lambda err=exc: self._on_error(f"Bilgi alınamadı: {err}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_info_success(self, info: VideoInfo) -> None:
        self._set_busy(False)
        self.info_title_lbl.text = info.title
        heights_text = (
            ", ".join(f"{h}p" for h in info.available_heights[:6])
            if info.available_heights
            else "Belirtilmemiş"
        )
        self.info_meta_lbl.text = (
            f"Kanal: {info.uploader} | Süre: {format_duration(info.duration_seconds)} | "
            f"Çözünürlükler: {heights_text}"
        )
        self.status_lbl.text = "Bilgiler alındı. Video veya MP3 indirmeyi seçebilirsiniz."

    def start_video_download(self) -> None:
        quality_key = self._video_label_to_key.get(self.video_quality_spinner.text, "best")
        self._start_download(quality_key, is_audio=False)

    def start_audio_download(self) -> None:
        quality_key = self._audio_label_to_key.get(self.audio_quality_spinner.text, "audio_192")
        self._start_download(quality_key, is_audio=True)

    def _start_download(self, quality_key: str, *, is_audio: bool) -> None:
        if self._is_busy:
            return
        try:
            url = validate_url(self.url_input.text)
        except ValueError as exc:
            self.status_lbl.text = str(exc)
            return

        self._cancel_event = threading.Event()
        self.progress_bar.value = 0
        self.status_lbl.text = "MP3 indirme başlatılıyor..." if is_audio else "Video indirme başlatılıyor..."
        self.detail_lbl.text = ""
        self._set_busy(True, allow_cancel=True)

        def _on_progress(prog: DownloadProgress) -> None:
            def _apply() -> None:
                self.progress_bar.value = prog.percent
                self.status_lbl.text = prog.status_text
                parts = [p for p in (prog.speed_text, prog.eta_text) if p]
                self.detail_lbl.text = " | ".join(parts)

            self._run_on_ui(_apply)

        def _worker() -> None:
            try:
                result = download_video(
                    url=url,
                    output_dir=self._download_dir,
                    quality_key=quality_key,
                    cancel_event=self._cancel_event,
                    on_progress=_on_progress,
                )
                self._run_on_ui(lambda: self._on_download_success(result))
            except DownloadCancelledError:
                self._run_on_ui(self._on_download_cancelled)
            except Exception as exc:
                self._run_on_ui(lambda err=exc: self._on_error(f"Hata: {err}"))

        threading.Thread(target=_worker, daemon=True).start()

    def cancel_download(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.status_lbl.text = "İptal ediliyor..."
            self.cancel_btn.disabled = True

    def _on_download_success(self, result: DownloadResult) -> None:
        self._set_busy(False)
        self.progress_bar.value = 100
        self.status_lbl.text = f"Tamamlandı: {result.title}"
        self.detail_lbl.text = f"Klasör: {result.output_dir}"

    def _on_download_cancelled(self) -> None:
        self._set_busy(False)
        self.progress_bar.value = 0
        self.status_lbl.text = "İndirme iptal edildi."
        self.detail_lbl.text = ""

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self.progress_bar.value = 0
        self.status_lbl.text = message
        self.detail_lbl.text = ""


if __name__ == "__main__":
    VideoDownloaderMobileApp().run()
