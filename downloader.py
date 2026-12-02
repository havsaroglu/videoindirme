"""Video indirme ve kalite seçimi iş mantığı (yt-dlp sarmalayıcısı)."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import threading
from typing import Any, Callable
from urllib.parse import urlparse

import yt_dlp


class DownloadCancelledError(Exception):
    """Kullanıcı indirmeyi iptal ettiğinde fırlatılır."""


@dataclass(frozen=True)
class QualityOption:
    """Kullanıcıya sunulan bir kalite seçeneğini temsil eder."""

    key: str
    label: str
    max_height: int | None = None
    audio_only: bool = False
    audio_bitrate: str | None = None


VIDEO_QUALITY_OPTIONS: tuple[QualityOption, ...] = (
    QualityOption(key="best", label="En İyi Kalite (Otomatik)"),
    QualityOption(key="1440p", label="1440p (Full HD)", max_height=1440),
    QualityOption(key="1080p", label="1080p (Full HD)", max_height=1080),
    QualityOption(key="720p", label="720p (HD)", max_height=720),
    QualityOption(key="480p", label="480p (SD)", max_height=480),
    QualityOption(key="360p", label="360p (Düşük)", max_height=360),
)

AUDIO_QUALITY_OPTIONS: tuple[QualityOption, ...] = (
    QualityOption(key="audio_320", label="320 kbps (Yüksek MP3)", audio_only=True, audio_bitrate="320"),
    QualityOption(key="audio_192", label="192 kbps (Standart MP3)", audio_only=True, audio_bitrate="192"),
    QualityOption(key="audio_128", label="128 kbps (Ekonomik MP3)", audio_only=True, audio_bitrate="128"),
)

QUALITY_OPTIONS: tuple[QualityOption, ...] = VIDEO_QUALITY_OPTIONS + AUDIO_QUALITY_OPTIONS

_QUALITY_BY_KEY: dict[str, QualityOption] = {
    **{opt.key: opt for opt in QUALITY_OPTIONS},
    "audio": AUDIO_QUALITY_OPTIONS[1],
}


@dataclass(frozen=True)
class VideoInfo:
    """Video bağlantısından alınan özet bilgiler."""

    url: str
    title: str
    uploader: str
    duration_seconds: int | None
    available_heights: tuple[int, ...]


@dataclass(frozen=True)
class DownloadProgress:
    """İndirme ilerleme durumunu arayüze iletmek için veri yapısı."""

    percent: float
    status_text: str
    speed_text: str = ""
    eta_text: str = ""


@dataclass(frozen=True)
class DownloadResult:
    """Tamamlanan indirme işleminin sonucu."""

    title: str
    output_dir: Path
    used_ffmpeg: bool


def find_ffmpeg() -> str | None:
    """Sistemde veya imageio-ffmpeg paketinde ffmpeg çalıştırılabilir dosyasını arar."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled and os.path.isfile(bundled):
            return bundled
    except Exception:
        pass

    return None


def validate_url(url: str) -> str:
    """Girilen URL'yi temizler ve temel http/https biçimini doğrular."""
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Lütfen bir video bağlantısı (URL) girin.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Geçerli bir http:// veya https:// bağlantısı girin.")

    return cleaned


def format_duration(seconds: int | float | None) -> str:
    """Saniye cinsinden süreyi SS:DD:SS biçiminde okunabilir metne çevirir."""
    if seconds is None or seconds < 0:
        return "Bilinmiyor"
    total = int(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_speed(speed_bytes: float | None) -> str:
    """Bayt/sn cinsinden indirme hızını okunabilir metne dönüştürür."""
    if not speed_bytes or speed_bytes <= 0:
        return ""
    units = ("B/s", "KB/s", "MB/s", "GB/s")
    value = float(speed_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return ""


def get_quality_option(key: str) -> QualityOption:
    """Anahtara göre kalite seçeneğini döndürür."""
    if key not in _QUALITY_BY_KEY:
        raise ValueError(f"Bilinmeyen kalite anahtarı: {key}")
    return _QUALITY_BY_KEY[key]


def build_format_selector(option: QualityOption, has_ffmpeg: bool) -> str:
    """Seçilen kalite ve ffmpeg durumuna göre yt-dlp format seçici dizesi üretir."""
    if option.audio_only:
        return "bestaudio/best"

    if option.max_height is None:
        if has_ffmpeg:
            return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"
        return "best[ext=mp4]/best"

    h = option.max_height
    if has_ffmpeg:
        return (
            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={h}]+bestaudio/"
            f"best[height<={h}][ext=mp4]/best[height<={h}]/best"
        )
    return f"best[height<={h}][ext=mp4]/best[height<={h}]/best"


def build_ydl_options(
    *,
    quality_key: str,
    output_dir: Path,
    ffmpeg_path: str | None,
    progress_hook: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """yt-dlp için indirme ayar sözlüğünü oluşturur."""
    option = get_quality_option(quality_key)
    has_ffmpeg = bool(ffmpeg_path)
    outtmpl = str(output_dir / "%(title).150B [%(id)s].%(ext)s")

    ydl_opts: dict[str, Any] = {
        "format": build_format_selector(option, has_ffmpeg),
        "outtmpl": outtmpl,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "windowsfilenames": True,
    }

    if progress_hook is not None:
        ydl_opts["progress_hooks"] = [progress_hook]

    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = ffmpeg_path
        if option.audio_only:
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": option.audio_bitrate or "192",
                }
            ]
        else:
            ydl_opts["merge_output_format"] = "mp4"

    return ydl_opts


def fetch_video_info(url: str) -> VideoInfo:
    """Video indirmeden önce başlık, süre ve mevcut çözünürlükleri çeker."""
    cleaned_url = validate_url(url)
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(cleaned_url, download=False)

    if not isinstance(info, dict):
        raise ValueError("Video bilgileri okunamadı.")

    formats = info.get("formats") or []
    heights = sorted(
        {
            int(fmt["height"])
            for fmt in formats
            if isinstance(fmt, dict)
            and fmt.get("height")
            and fmt.get("vcodec") not in (None, "none")
        },
        reverse=True,
    )

    return VideoInfo(
        url=cleaned_url,
        title=str(info.get("title") or "İsimsiz Video"),
        uploader=str(info.get("uploader") or info.get("channel") or "Bilinmiyor"),
        duration_seconds=info.get("duration"),
        available_heights=tuple(heights),
    )


def _compute_percent(hook_data: dict[str, Any]) -> float:
    total = hook_data.get("total_bytes") or hook_data.get("total_bytes_estimate")
    downloaded = hook_data.get("downloaded_bytes") or 0
    if total and total > 0:
        return max(0.0, min(100.0, (float(downloaded) / float(total)) * 100.0))
    return 0.0


def download_video(
    *,
    url: str,
    output_dir: str | Path,
    quality_key: str,
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[DownloadProgress], None] | None = None,
) -> DownloadResult:
    """Verilen URL'deki videoyu seçilen kalitede belirtilen klasöre indirir."""
    cleaned_url = validate_url(url)
    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_path = find_ffmpeg()

    def _hook(data: dict[str, Any]) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelledError("İndirme kullanıcı tarafından iptal edildi.")

        if on_progress is None:
            return

        status = data.get("status")
        if status == "downloading":
            pct = _compute_percent(data)
            speed_str = format_speed(data.get("speed"))
            eta_val = data.get("eta")
            eta_str = f"Kalan: {format_duration(eta_val)}" if eta_val is not None else ""
            on_progress(
                DownloadProgress(
                    percent=pct,
                    status_text=f"İndiriliyor... %{pct:.1f}",
                    speed_text=speed_str,
                    eta_text=eta_str,
                )
            )
        elif status == "finished":
            on_progress(
                DownloadProgress(
                    percent=100.0,
                    status_text="Dosya işleniyor / birleştiriliyor...",
                )
            )

    ydl_opts = build_ydl_options(
        quality_key=quality_key,
        output_dir=target_dir,
        ffmpeg_path=ffmpeg_path,
        progress_hook=_hook,
    )

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(cleaned_url, download=True)

    title = "Video"
    if isinstance(info, dict) and info.get("title"):
        title = str(info["title"])

    return DownloadResult(
        title=title,
        output_dir=target_dir,
        used_ffmpeg=bool(ffmpeg_path),
    )
