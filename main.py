"""kscreeber - gravador de voz em tray com tres modos e transcricao offline.

Fluxo: atalho global -> gravacao WAV 16 kHz -> faster-whisper (CUDA/CPU)
-> acao do modo -> exclusao garantida do .wav temporario.
"""

from __future__ import annotations

import gc
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime
from enum import Enum
from pathlib import Path

import pyperclip
import pystray
from PIL import Image, ImageDraw
from pynput import keyboard

from hotkeys import (
    canonical_combo,
    canonical_key,
    combo_is_held,
    format_hotkey,
    normalize_hotkey,
)
from parakeet_transcriber import (
    DEFAULT_PARAKEET_MODEL,
    PARAKEET_MODELS,
    ParakeetTranscriber,
    gguf_cache_dir,
    gguf_is_cached,
)
from recorder import AudioRecorder, wav_duration
from transcriber import (
    DownloadCancelled,
    ModelDownloadProgress,
    WhisperTranscriber,
    model_is_cached,
)
from ui_confirm import confirm_async
from ui_progress import DownloadProgressWindow
from ui_settings_app import SettingsWindow
from windows_startup import is_enabled as startup_is_enabled
from windows_startup import set_enabled as set_startup_enabled

try:  # winsound so existe no Windows (alvo do projeto)
    import winsound
except ImportError:  # pragma: no cover
    winsound = None  # type: ignore[assignment]

# Formato do autor: ver.ANO.MÊS.DIA.HORA.MINUTO (identifica o build exato).
APP_VERSION = "ver.2026.11.29.01.00"

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
README_PATH = BASE_DIR / "README.md"
LOG_PATH = BASE_DIR / "kscreeber.log"
TEMP_DIR = BASE_DIR / "temp_audio"
TRANSCRIPTIONS_DIR = BASE_DIR / "transcriptions"
NOTES_DIR = TRANSCRIPTIONS_DIR / "notes"
# O arquivo de historico fica dentro da pasta de notas e nomeado com prefixo
# numerico para aparecer sempre primeiro no Explorer.
HISTORY_PATH = NOTES_DIR / "00_historico_geral.txt"
LEGACY_HISTORY_PATH = TRANSCRIPTIONS_DIR / "kscreeber_history.txt"
# Estado interno do app: nunca dentro de transcriptions/notes/, que e uma
# pasta de uso do usuario e costuma ser compactada/compartilhada.
STATE_DIR = BASE_DIR / ".kscreeber"
CLEANUP_STATE_PATH = STATE_DIR / "cleanup_state.json"
LEGACY_CLEANUP_STATE_PATH = NOTES_DIR / ".kscreeber_cleanup.json"
MODELS_DIR = BASE_DIR / "models"

# Watchdog do atalho: apos suspensao/bloqueio da tela, o Windows pode nao
# entregar o key-up e o conjunto de teclas pressionadas fica "preso". Isso
# explica o atalho parar de funcionar ate Pausar/Retomar (que limpa esse
# conjunto). O watchdog re-sincroniza automaticamente e reinicia o listener
# se a thread do pynput tiver morrido.
KEY_STALE_SECONDS = 8.0
WATCHDOG_INTERVAL_SECONDS = 2.0

DEFAULT_CONFIG: dict[str, object] = {
    "hotkey": "f8",
    "active_mode": 1,
    "model": "large-v3-turbo",
    "language": "pt",
    "auto_start": False,
    "paused": False,
    "device": "cuda",
    "compute_type": "float16",
    "model_preload": True,
    "quality_preset": "balanced",
    # Primario: Parakeet 110M, o mais leve. E obrigatorio na primeira execucao
    # e so pode ser atualizado (nunca limpo/removido pela interface).
    "backend": "parakeet",
    "parakeet_model": DEFAULT_PARAKEET_MODEL,
    "parakeet_backend": "auto",
    "fallback_models": ["small", "tiny"],
    "download_fallbacks": True,
    "local_files_only": "offline",
    "vad_filter": False,
    "beam_size": 5,
    "initial_prompt": (
        "Transcrição em português do Brasil, com pontuação correta. "
        "Exemplos: Olá, como você está? Estou bem, obrigado. Vamos começar."
    ),
    "condition_on_previous_text": True,
    "min_duration": 0.5,
    "paste_delay_ms": 150,
    # Comportamento do atalho durante uma transcricao:
    # block (padrao) = impede nova gravacao/transcricao e avisa;
    # queue = grava e enfileira a nova transcricao.
    "busy_hotkey_action": "block",
    # 0 desativa a limpeza por tempo; 1..30 dias. A limpeza so roda no boot.
    "history_retention_days": 7,
    # Permissao unica para baixar o modelo escolhido mesmo com Acesso = Offline.
    # Depois do download bem-sucedido volta a "" e o modo Offline permanece.
    "pending_model_download": "",
}

# Presets locais do faster-whisper. Nenhum deles envia audio para a internet;
# 'fast' e 'max' podem exigir download unico do modelo correspondente.
QUALITY_PRESETS: dict[str, dict[str, object]] = {
    "fast": {
        "label": "Rápido (small, greedy)",
        "size": "~464 MB",
        "model": "small",
        "compute_type": "float16",
        "beam_size": 1,
        "vad_filter": False,
        "condition_on_previous_text": False,
    },
    "balanced": {
        "label": "Balanceado (large-v3-turbo)",
        "size": "~1,6 GB",
        "model": "large-v3-turbo",
        "compute_type": "float16",
        "beam_size": 5,
        "vad_filter": False,
        "condition_on_previous_text": True,
    },
    "max": {
        "label": "Máxima precisão (large-v3)",
        "size": "~3,1 GB",
        "model": "large-v3",
        "compute_type": "float16",
        "beam_size": 8,
        "vad_filter": True,
        "condition_on_previous_text": True,
    },
}

MODEL_ACCESS_MODES = ("auto", "offline", "online")


def is_offline_access(config: dict[str, object]) -> bool:
    """True somente quando o usuario escolheu Acesso ao Modelo = Offline."""
    setting = str(config.get("local_files_only", "auto")).strip().lower()
    return setting in ("offline", "1", "true", "sim", "yes")


def model_permission_key(config: dict[str, object]) -> str:
    """Identifica o modelo selecionado para a permissao unica de download."""
    if str(config.get("backend") or "whisper").strip().lower() == "parakeet":
        key = str(config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
        return f"parakeet:{key}"
    return f"whisper:{str(config.get('model') or 'large-v3-turbo')}"


def selected_ui_key(config: dict[str, object]) -> str:
    """Chave usada pelos radiobuttons: ``backend:chave-do-preset``."""
    if str(config.get("backend") or "whisper").strip().lower() == "parakeet":
        return f"parakeet:{config.get('parakeet_model') or DEFAULT_PARAKEET_MODEL}"
    return f"whisper:{config.get('quality_preset') or 'balanced'}"


def primary_model_key() -> str:
    """Modelo basico obrigatorio, definido pelos padroes do app."""
    backend = str(DEFAULT_CONFIG.get("backend") or "whisper").strip().lower()
    if backend == "parakeet":
        return f"parakeet:{DEFAULT_PARAKEET_MODEL}"
    return f"whisper:{DEFAULT_CONFIG.get('quality_preset') or 'balanced'}"


def grant_first_download(config: dict[str, object]) -> None:
    """Libera um unico download do modelo ativo quando ele ainda nao existe."""
    config["pending_model_download"] = ""
    if not is_offline_access(config):
        return
    backend = str(config.get("backend") or "whisper").strip().lower()
    if backend == "parakeet":
        model = str(config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
    else:
        model = str(config.get("model") or "large-v3-turbo")
    if model_cache_exists(model, backend):
        return
    config["pending_model_download"] = model_permission_key(config)


def normalize_retention_days(value: object) -> int:
    """Dias de retencao do historico: 0 desativa; acima de 30 e limitado a 30."""
    try:
        days = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 7
    return min(30, max(0, days))


def boot_tick_ms() -> int | None:
    """Milissegundos desde o boot do Windows (zera a cada reinicio)."""
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetTickCount64())
    except Exception:  # noqa: BLE001 - ambiente nao-Windows/testes
        return None


def load_cleanup_state() -> dict[str, object]:
    if not CLEANUP_STATE_PATH.is_file():
        return {}
    try:
        loaded = json.loads(CLEANUP_STATE_PATH.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_cleanup_state(state: dict[str, object]) -> None:
    try:
        CLEANUP_STATE_PATH.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except OSError:
        pass


def clear_history_file() -> bool:
    """Zera o arquivo de historico sem apagar as notas ou a area de transferencia."""
    try:
        HISTORY_PATH.write_text("", encoding="utf-8")
        return True
    except OSError:
        return False


def apply_history_retention_on_boot(config: dict[str, object]) -> None:
    """Aplica a retencao apenas na inicializacao seguinte a um reinicio.

    O `GetTickCount64` volta a zero quando o PC reinicia. Guardamos o ultimo
    valor conhecido em `.kscreeber/cleanup_state.json`; se o valor atual for menor,
    houve reboot e a idade do arquivo pode ser avaliada. Reinicios do app dentro
    da mesma sessao nao disparam limpeza alguma.
    """
    state = load_cleanup_state()
    tick = boot_tick_ms()
    last_tick = state.get("last_boot_ms", 0)
    try:
        last = int(last_tick)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        last = 0

    rebooted = tick is None or last == 0 or tick < last
    if not rebooted:
        return

    days = normalize_retention_days(config.get("history_retention_days"))
    if days > 0 and HISTORY_PATH.is_file():
        try:
            age_days = (time.time() - HISTORY_PATH.stat().st_mtime) / 86400
        except OSError:
            age_days = 0.0
        if age_days >= days:
            if clear_history_file():
                log_without_app(
                    f"Historico limpo no boot: {age_days:.1f} dias >= {days} dias configurados"
                )

    state["last_boot_ms"] = tick if tick is not None else 0
    save_cleanup_state(state)


def whisper_option_label(key: str) -> str:
    """Rotulo do menu com o tamanho do download no final do texto."""
    preset = QUALITY_PRESETS.get(key)
    if preset is None:
        return f"Whisper · {key}"
    return f"Whisper · {preset['label']} · Download: {preset['size']}"


def parakeet_option_label(key: str) -> str:
    spec = PARAKEET_MODELS.get(key)
    if spec is None:
        return f"Parakeet · {key}"
    return f"{spec['label']} · Download: {spec['size']}"


def selected_model_summary(config: dict[str, object]) -> str:
    """Resumo do motor ativo, incluindo o tamanho do arquivo baixado."""
    if str(config.get("backend") or "whisper").strip().lower() == "parakeet":
        return parakeet_option_label(str(config.get("parakeet_model") or ""))
    key = str(config.get("quality_preset") or "")
    if key in QUALITY_PRESETS and str(QUALITY_PRESETS[key]["model"]) == str(
        config.get("model")
    ):
        return whisper_option_label(key)
    return f"Whisper · {config.get('model') or 'modelo atual'}"


def model_is_installed(backend: str, key: str) -> bool:
    """True quando os pesos do modelo ja estao completos no cache local."""
    if backend == "parakeet":
        if key not in PARAKEET_MODELS:
            return False
        return gguf_is_cached(key, MODELS_DIR)
    preset = QUALITY_PRESETS.get(key)
    if preset is None:
        return False
    return model_is_cached(str(preset["model"]), MODELS_DIR)


def model_option_label(backend: str, key: str) -> str:
    """Rotulo da aba Motor/Modelo: tamanho do download + estado do cache."""
    base = (
        whisper_option_label(key)
        if backend == "whisper"
        else parakeet_option_label(key)
    )
    status = "Instalado ✓" if model_is_installed(backend, key) else "Não baixado"
    return f"{base} · {status}"


class State(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    PROCESSING = "processing"


def ensure_directories() -> None:
    for directory in (TEMP_DIR, TRANSCRIPTIONS_DIR, NOTES_DIR, MODELS_DIR, STATE_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    if not HISTORY_PATH.exists():
        HISTORY_PATH.touch(exist_ok=True)
    # O historico antigo ficava na raiz de transcriptions; agora ele vive dentro
    # de notes/ com o prefixo 00_. Remove apenas o caminho antigo.
    if LEGACY_HISTORY_PATH.exists():
        try:
            LEGACY_HISTORY_PATH.unlink()
            log_without_app("Historico antigo (raiz de transcriptions) removido")
        except OSError:
            pass
    # Migra o estado de limpeza para a pasta reservada do aplicativo. O arquivo
    # antigo ficava em notes/ e era incluido nos backups das transcricoes.
    if LEGACY_CLEANUP_STATE_PATH.exists():
        try:
            if not CLEANUP_STATE_PATH.exists():
                LEGACY_CLEANUP_STATE_PATH.replace(CLEANUP_STATE_PATH)
                log_without_app("Estado de limpeza movido para .kscreeber/")
            else:
                LEGACY_CLEANUP_STATE_PATH.unlink()
                log_without_app("Estado de limpeza antigo removido de notes/")
        except OSError:
            pass
    # Remove sobras de uma execucao anterior encerrada abruptamente (RF04).
    for leftover in TEMP_DIR.glob("*.wav"):
        try:
            leftover.unlink(missing_ok=True)
        except OSError:
            pass
    make_readme_readonly()


def make_readme_readonly() -> None:
    """Marca o README como somente leitura (no Windows, atributo Read-only)."""
    if not README_PATH.is_file():
        return
    try:
        os.chmod(README_PATH, 0o444)
    except OSError:
        pass


def model_cache_dir(model: str) -> Path:
    """Pasta do cache Hugging Face para um modelo faster-whisper."""
    from transcriber import model_repo_id

    return MODELS_DIR / ("models--" + model_repo_id(model).replace("/", "--"))


def model_cache_exists(model: str, backend: str = "whisper") -> bool:
    """True quando o modelo especificado ja esta completo no cache local."""
    if backend == "parakeet":
        return gguf_is_cached(model, MODELS_DIR)
    return model_is_cached(model, MODELS_DIR)


def cleanup_partial_download(cache_dir: Path | None) -> None:
    """Remove residuos de um download cancelado sem apagar modelo instalado.

    O cache do Hugging Face guarda arquivos ainda em transferencia como
    ``*.incomplete`` dentro de ``blobs/`` e usa ``tmp/`` para trabalho. Os
    ``snapshots/`` e ``refs/`` so sao gravados ao concluir: permanecem intactos
    quando o modelo ja estava instalado e apenas recebia uma atualizacao.
    """
    if cache_dir is None or not cache_dir.is_dir():
        return
    try:
        for pattern in ("blobs/*.incomplete", "blobs/*.tmp", "tmp/*", "*.incomplete"):
            for item in cache_dir.glob(pattern):
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    try:
                        item.unlink(missing_ok=True)
                    except OSError:
                        pass
        for name in ("blobs", "tmp"):
            folder = cache_dir / name
            if folder.is_dir():
                try:
                    folder.rmdir()  # so se estiver vazia
                except OSError:
                    pass
        snapshots = cache_dir / "snapshots"
        has_snapshot = snapshots.is_dir() and any(snapshots.glob("*/*"))
        if not has_snapshot:
            # Download interrompido antes do commit: refs/snapshots vazios
            # tambem sao descarte e nao devem ficar como resquicio.
            for name in ("refs", "snapshots"):
                folder = cache_dir / name
                if folder.is_dir():
                    shutil.rmtree(folder, ignore_errors=True)
            if not any(cache_dir.iterdir()):
                shutil.rmtree(cache_dir, ignore_errors=True)
    except OSError:
        pass


def resolve_local_files_only(config: dict[str, object]) -> bool:
    """Traduz a preferencia de acesso ao modelo em local_files_only."""
    setting = str(config.get("local_files_only", "auto")).strip().lower()
    if setting in ("1", "true", "offline", "sim", "yes"):
        return True
    if setting in ("0", "false", "online", "nao", "no"):
        return False
    # 'auto': so usa-sem-rede se o modelo escolhido estiver realmente em cache
    if str(config.get("backend") or "whisper").lower() == "parakeet":
        return gguf_is_cached(
            str(config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL), MODELS_DIR
        )
    return model_cache_exists(str(config.get("model") or "large-v3-turbo"))


def load_config() -> dict[str, object]:
    config = dict(DEFAULT_CONFIG)
    first_run = not CONFIG_PATH.is_file()
    if CONFIG_PATH.is_file():
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass

    config["hotkey"] = normalize_hotkey(str(config.get("hotkey") or "")) or "f8"
    try:
        mode = int(config.get("active_mode", 1))
    except (TypeError, ValueError):
        mode = 1
    config["active_mode"] = mode if mode in (1, 2, 3) else 1
    config["model"] = str(config.get("model") or "large-v3-turbo")
    config["language"] = str(config.get("language") or "auto").lower()
    config["paused"] = bool(config.get("paused", False))
    config["auto_start"] = bool(config.get("auto_start", False))

    preset = str(config.get("quality_preset", "balanced")).strip().lower()
    config["quality_preset"] = preset if preset in QUALITY_PRESETS else "balanced"

    backend = str(config.get("backend", "whisper")).strip().lower()
    config["backend"] = backend if backend in ("whisper", "parakeet") else "whisper"
    parakeet_model = str(config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
    config["parakeet_model"] = (
        parakeet_model if parakeet_model in PARAKEET_MODELS else DEFAULT_PARAKEET_MODEL
    )
    parakeet_backend = str(config.get("parakeet_backend") or "auto").strip().lower()
    config["parakeet_backend"] = (
        parakeet_backend
        if parakeet_backend in ("auto", "cpu", "vulkan", "cuda")
        else "auto"
    )

    raw_access = config.get("local_files_only", "auto")
    if isinstance(raw_access, bool):
        access = "offline" if raw_access else "online"
    else:
        access = str(raw_access).strip().lower()
    if access in ("true", "1", "sim", "yes"):
        access = "offline"
    elif access in ("false", "0", "nao", "no"):
        access = "online"
    config["local_files_only"] = access if access in MODEL_ACCESS_MODES else "auto"
    config["history_retention_days"] = normalize_retention_days(
        config.get("history_retention_days")
    )
    busy_action = str(config.get("busy_hotkey_action", "block")).strip().lower()
    config["busy_hotkey_action"] = busy_action if busy_action in ("queue", "block") else "block"
    config["pending_model_download"] = str(
        config.get("pending_model_download") or ""
    ).strip()
    # Na primeira execucao o modelo padrao ainda nao existe: libera um download
    # unico mesmo com o Acesso = Offline. Depois disso permanece 100% local.
    if first_run:
        grant_first_download(config)
    return config


def save_config_file(config: dict[str, object]) -> None:
    try:
        CONFIG_PATH.write_text(
            json.dumps(config, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


_SINGLE_INSTANCE_SOCKET: socket.socket | None = None
_SINGLE_INSTANCE_PORT = 47653


def acquire_single_instance() -> bool:
    """Impede duas instancias (ex.: VBS + pythonw solto) disputando o hotkey."""
    global _SINGLE_INSTANCE_SOCKET
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", _SINGLE_INSTANCE_PORT))
        sock.listen(1)
        _SINGLE_INSTANCE_SOCKET = sock
        return True
    except OSError:
        return False


def log_without_app(message: str) -> None:
    """Log minimo para mensagens de inicializacao (antes do app existir)."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {message}\n")
    except OSError:
        pass


# kscreeber.ico: icone principal (visual/icone.svg), usado nos atalhos .lnk.
# window_icon.png: visual/System Icon Window.svg, usado na janela de configuracoes.
ICON_PATH = BASE_DIR / "visual" / "kscreeber.ico"
WINDOW_ICON_PATH = BASE_DIR / "visual" / "window_icon.png"
BANNER_PATH = BASE_DIR / "visual" / "banner.png"
TRAY_ICON_PATHS: dict[State, Path] = {
    State.IDLE: BASE_DIR / "visual" / "tray_idle.png",
    State.RECORDING: BASE_DIR / "visual" / "tray_recording.png",
    State.PROCESSING: BASE_DIR / "visual" / "tray_processing.png",
}
_ICON_CACHE: dict[State, Image.Image] = {}


def create_icon_image(state: State) -> Image.Image:
    """Icones de tray desenhados no SVG: ocioso, gravando, processando."""
    cached = _ICON_CACHE.get(state)
    if cached is not None:
        return cached

    colors = {
        State.IDLE: (102, 153, 255, 255),
        State.RECORDING: (255, 0, 0, 255),
        State.PROCESSING: (255, 204, 0, 255),
    }
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    try:
        icon = Image.open(TRAY_ICON_PATHS[state]).convert("RGBA")
        image.alpha_composite(
            icon.resize((64, 64), Image.Resampling.LANCZOS), (0, 0)
        )
    except Exception:  # noqa: BLE001 - arquivo ausente: desenho simples de fallback
        draw = ImageDraw.Draw(image)
        draw.ellipse(
            (6, 6, 58, 58), fill=colors[state], outline=(255, 255, 255, 255), width=2
        )
        white = (255, 255, 255, 255)
        draw.rounded_rectangle((26, 16, 38, 38), radius=6, fill=white)
        draw.arc((20, 28, 44, 46), start=0, end=180, fill=white, width=3)
        draw.line((32, 46, 32, 52), fill=white, width=3)
        draw.line((25, 52, 39, 52), fill=white, width=3)
    _ICON_CACHE[state] = image
    return image


class kscreeberApp:
    """Orquestra tray, maquina de estados, gravacao, transcricao e acoes."""

    def __init__(self) -> None:
        ensure_directories()
        # A janela de download so permite cancelar depois da primeira execucao:
        # nela o modelo basico e obrigatorio para qualquer uso futuro.
        self._first_run = not CONFIG_PATH.is_file()
        self.config = load_config()
        # Verificacao de retencao so aqui (inicializacao), nunca durante o uso.
        apply_history_retention_on_boot(self.config)
        self.hotkey = str(self.config["hotkey"])
        self.mode = int(self.config["active_mode"])
        self.paused = bool(self.config["paused"])
        self.min_duration = float(self.config.get("min_duration", 0.5) or 0.5)
        self.paste_delay = float(self.config.get("paste_delay_ms", 150) or 150) / 1000.0
        self.busy_action = str(self.config.get("busy_hotkey_action", "block"))

        self.state = State.IDLE
        self.recorder = AudioRecorder(TEMP_DIR)
        self.transcriber: WhisperTranscriber | ParakeetTranscriber | None = None
        self._active_progress_window: DownloadProgressWindow | None = None
        self._download_cancel_event = threading.Event()
        self._download_cancelled = False
        self._previous_transcriber: WhisperTranscriber | ParakeetTranscriber | None = None
        self._previous_selection: dict[str, object] | None = None
        self._model_event = threading.Event()
        self._model_error: BaseException | None = None
        self._model_loader_started = False
        self._model_generation = 0
        self._model_start_lock = threading.Lock()
        self._waiting_model = False
        self._download_status = ""
        self._settings_window: SettingsWindow | None = None
        self._state_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._hotkey_lock = threading.RLock()
        # Transcricoes em andamento e ordem de entrega das saidas (copiar/colar).
        self._active_jobs = 0
        self._job_counter = 0
        self._next_output_seq = 1
        self._output_condition = threading.Condition()
        self._transcription_lock = threading.Lock()

        self._pressed: set[str] = set()
        self._hold_active = False
        self._ui_capture_active = False
        self._injecting_paste = False
        self._last_key_event = time.monotonic()
        self._stop_event = threading.Event()
        self._keyboard_controller = keyboard.Controller()
        self.icon: pystray.Icon | None = None
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)

        self._sync_startup_at_boot()
        if bool(self.config.get("model_preload", True)):
            self._start_model_loader()

    # ------------------------------------------------------------------ log/config
    def _log(self, message: str) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._log_lock:
            try:
                with LOG_PATH.open("a", encoding="utf-8") as handle:
                    handle.write(f"[{stamp}] {message}\n")
            except OSError:
                pass

    def save_config(self) -> None:
        self.config["hotkey"] = self.hotkey
        self.config["active_mode"] = self.mode
        self.config["paused"] = self.paused
        self.config["auto_start"] = bool(self.config.get("auto_start", False))
        save_config_file(self.config)

    def _sync_startup_at_boot(self) -> None:
        wanted = bool(self.config.get("auto_start", False))
        try:
            current = startup_is_enabled()
            if wanted != current:
                self.config["auto_start"] = set_startup_enabled(wanted)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Nao foi possivel sincronizar auto-start: {exc}")

    # ------------------------------------------------------------------ modelo
    def _start_model_loader(self) -> None:
        """Dispara um unico carregador em background (download + VRAM)."""
        with self._model_start_lock:
            if self._model_loader_started:
                return
            self._model_loader_started = True
            self._download_cancel_event.clear()
            self._download_cancelled = False
            generation = self._model_generation
        threading.Thread(
            target=self._load_model_worker,
            args=(generation,),
            name="kscreeberPreload",
            daemon=True,
        ).start()

    def _build_transcriber(
        self, on_progress
    ) -> WhisperTranscriber | ParakeetTranscriber:
        """Constroi o motor escolhido no config (Whisper ou Parakeet)."""
        backend = str(self.config.get("backend") or "whisper").strip().lower()
        explicit_offline = is_offline_access(self.config)
        local_files_only = resolve_local_files_only(self.config)
        # Permissao de download unico concedida ao selecionar um modelo que ainda
        # nao estava em cache. Nao muda a preferencia Offline do usuario.
        allow_first_download = (
            str(self.config.get("pending_model_download") or "")
            == model_permission_key(self.config)
        )

        if backend == "parakeet":
            return ParakeetTranscriber(
                model=str(self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL),
                language=str(self.config.get("language") or "auto"),
                download_root=MODELS_DIR,
                local_files_only=local_files_only,
                allow_initial_download=allow_first_download,
                backend=str(self.config.get("parakeet_backend") or "auto"),
                progress_callback=on_progress,
                on_attempt=self._log,
                cancel_event=self._download_cancel_event,
            )

        fallback_models = self.config.get("fallback_models", ["small", "tiny"])
        if not isinstance(fallback_models, (list, tuple)):
            fallback_models = ["small", "tiny"]
        return WhisperTranscriber(
            model=str(self.config.get("model") or "large-v3-turbo"),
            device=str(self.config.get("device") or "cuda"),
            compute_type=str(self.config.get("compute_type") or "float16"),
            language=str(self.config.get("language") or "auto"),
            download_root=MODELS_DIR,
            local_files_only=local_files_only,
            allow_initial_download=allow_first_download,
            vad_filter=bool(self.config.get("vad_filter", False)),
            beam_size=int(self.config.get("beam_size", 5) or 5),
            initial_prompt=str(self.config.get("initial_prompt") or "") or None,
            condition_on_previous_text=bool(
                self.config.get("condition_on_previous_text", True)
            ),
            progress_callback=on_progress,
            fallback_models=[str(name) for name in fallback_models],
            # No modo Offline explicito nao baixamos modelos de contingencia.
            download_fallbacks=bool(self.config.get("download_fallbacks", True))
            and not explicit_offline,
            on_attempt=self._log,
            cancel_event=self._download_cancel_event,
        )

    def _load_model_worker(self, generation: int) -> None:
        progress: dict[str, DownloadProgressWindow | None] = {"window": None}

        def on_progress(info: ModelDownloadProgress) -> None:
            if generation != self._model_generation:
                return
            self._report_download(info, progress)

        loaded_ok = False
        cancelled = False
        try:
            transcriber = self._build_transcriber(on_progress)
            if generation != self._model_generation:
                return  # preset trocado enquanto carregava: descarta este resultado
            self.transcriber = transcriber
            for attempt in transcriber.attempts:
                self._log(attempt)
            backend_name = (
                "Parakeet" if isinstance(transcriber, ParakeetTranscriber) else "Whisper"
            )
            self._log(
                "Modelo carregado: "
                f"{backend_name} | {transcriber.model_name} | "
                f"device={transcriber.device} | "
                f"compute={transcriber.compute_type} | "
                f"offline={transcriber.local_files_only}"
            )
            if transcriber.fallback_reason:
                self._log(f"Fallback usado porque: {transcriber.fallback_reason}")
            if (
                str(self.config.get("pending_model_download") or "")
                == model_permission_key(self.config)
            ):
                self.config["pending_model_download"] = ""
                save_config_file(self.config)
                self._log(
                    "Download unico concluido; o Acesso ao Modelo continua Offline."
                )
            # Este e agora o ultimo estado comprovadamente funcional.
            self._previous_transcriber = transcriber
            self._previous_selection = self._selection_snapshot()
            loaded_ok = True
        except DownloadCancelled:
            # BaseException: nao pode cair no fallback nem no log de falha.
            if generation != self._model_generation:
                return
            cancelled = True
            self._download_cancelled = True
            self._log("Download cancelado pelo usuario; limpando arquivos parciais.")
        except BaseException as exc:  # noqa: BLE001 - sinaliza erro a quem aguarda
            if generation != self._model_generation:
                return
            self._model_error = exc
            self._log(f"Falha ao carregar modelo: {exc!r}")
        finally:
            window = progress["window"]
            if window is not None:
                self._active_progress_window = window
                if generation == self._model_generation and loaded_ok:
                    # Barra em 100% + botao OK: o usuario vê que terminou.
                    window.finish()
                else:
                    window.close()
                    if self._active_progress_window is window:
                        self._active_progress_window = None
            if generation == self._model_generation:
                if cancelled:
                    # A seleção acidental volta para o último modelo que
                    # funcionou (ou para o primário) e nada de parcial fica.
                    cleanup_partial_download(self.selected_model_cache_dir())
                    self.config["pending_model_download"] = ""
                    self._restore_previous_selection()
                    self._refresh_settings_model_status()
                    return
                self._download_status = ""
                self._model_event.set()
                self._waiting_model = False
                self._update_tray()
                self._refresh_settings_model_status()

    def _report_download(
        self,
        info: ModelDownloadProgress,
        holder: dict[str, DownloadProgressWindow | None],
    ) -> None:
        """Atualiza a janela de progresso e o tooltip do tray.

        A janela usa uma barra indeterminada: nao existe mais a ilusao de um
        "0 MB de 464 MB" que so salta para 100% no final. Mostramos apenas
        quais arquivos estao sendo preparados.
        """
        percent = 100.0 if info.finished else 0.0
        if info.finished:
            detail = f"Arquivo {info.index} de {info.count} concluido."
        else:
            detail = f"Arquivo {info.index} de {info.count} • aguarde..."

        if holder["window"] is None:
            self._log(
                f"Baixando modelo {info.model} ({info.count} arquivos) — "
                "acompanhe a janela de progresso"
            )
            holder["window"] = DownloadProgressWindow(
                allow_cancel=not self._first_run,
                on_cancel=self._cancel_download,
            )
            self._active_progress_window = holder["window"]
        holder["window"].update(f"Baixando {info.model}: {info.filename}", percent, detail)
        self._download_status = f"Baixando {info.model}..."
        self._update_tray()

    def _cancel_download(self) -> None:
        """Chamado pela janela de progresso; interrompe o download na origem."""
        if self._download_cancel_event.is_set():
            return
        self._download_cancel_event.set()
        self._download_cancelled = True
        self._log("Cancelamento solicitado na janela de download.")
        self._download_status = "Cancelando download..."
        self._update_tray()

    def _selection_snapshot(self) -> dict[str, object]:
        """Copia da seleção que efetivamente funcionou na última carga."""
        return {
            "backend": str(self.config.get("backend") or "whisper"),
            "quality_preset": str(self.config.get("quality_preset") or "balanced"),
            "model": str(self.config.get("model") or "large-v3-turbo"),
            "parakeet_model": str(
                self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL
            ),
            "compute_type": str(self.config.get("compute_type") or "float16"),
        }

    def _restore_previous_selection(self) -> None:
        """Volta ao último modelo utilizável após um cancelamento."""
        if self._previous_selection is not None:
            self.config.update(self._previous_selection)
        else:
            # Ainda nao havia modelo carregado: garante o primario padrao.
            self.config["backend"] = str(DEFAULT_CONFIG["backend"])
            self.config["quality_preset"] = str(DEFAULT_CONFIG["quality_preset"])
            self.config["model"] = str(DEFAULT_CONFIG["model"])
            self.config["parakeet_model"] = DEFAULT_PARAKEET_MODEL
            self.config["compute_type"] = str(DEFAULT_CONFIG["compute_type"])
        self.config["pending_model_download"] = ""
        self.save_config()
        self._log(
            "Seleção restaurada para "
            f"{self.selected_model_label()} após cancelamento."
        )
        if self._previous_transcriber is not None:
            self.transcriber = self._previous_transcriber
            self._model_error = None
            self._waiting_model = False
            self._download_status = ""
            self._model_event.set()
        else:
            # Nao havia modelo em memoria: dispara o carregamento do padrao.
            self._model_error = None
            self._waiting_model = False
            self._download_status = ""
            self._model_event.clear()
            with self._model_start_lock:
                self._model_loader_started = False
            self._start_model_loader()
        self._update_tray()
        self._refresh_settings_selection()

    def _refresh_settings_selection(self) -> None:
        """Atualiza os radiobuttons quando a seleção muda fora da janela."""
        settings = self._settings_window
        if settings is None or not settings.is_alive():
            return
        settings.set_selected_model(
            self._active_backend(),
            str(self.config.get("quality_preset") or "balanced"),
            str(self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL),
        )

    def _reload_model(self) -> None:
        """Recarrega o modelo apos troca de motor, preset ou acesso a rede."""
        # Guarda o ultimo estado que realmente funcionou: se o novo download
        # for cancelado, e para ele que a interface volta.
        if self.transcriber is not None:
            self._previous_transcriber = self.transcriber
            self._previous_selection = self._selection_snapshot()
        old_window = self._active_progress_window
        if old_window is not None:
            old_window.close()
            self._active_progress_window = None
        with self._model_start_lock:
            self._model_generation += 1
            self._model_loader_started = False
        self._model_event.clear()
        self._model_error = None
        self.transcriber = None
        self._waiting_model = False
        self._start_model_loader()

    def _get_transcriber(self) -> WhisperTranscriber | ParakeetTranscriber:
        """Retorna o modelo, aguardando o carregamento sem travar outros fluxos."""
        self._start_model_loader()
        if not self._model_event.is_set():
            self._waiting_model = True
            self._log("Aguardando o modelo ficar pronto para transcrever...")
            self._update_tray()
        if not self._model_event.wait(timeout=900):
            raise RuntimeError("tempo limite ao carregar o modelo")
        if self._model_error is not None:
            raise RuntimeError(f"modelo indisponivel: {self._model_error}")
        if self.transcriber is None:
            raise RuntimeError("modelo nao carregado")
        self._waiting_model = False
        self._update_tray()
        return self.transcriber

    # ------------------------------------------------------------------ feedback
    def _beep(self, kind: str) -> None:
        if winsound is None:
            return

        def play() -> None:
            try:
                if kind == "start":
                    winsound.Beep(880, 130)
                elif kind == "blocked":
                    winsound.Beep(300, 120)
                    winsound.Beep(220, 180)
                else:
                    winsound.Beep(440, 100)
            except Exception:
                pass

        threading.Thread(target=play, name="kscreeberBeep", daemon=True).start()

    def _header_text(self) -> str:
        """Item inativo do menu: apenas nome e versao (menu mais enxuto).

        Motor, modo, atalho e estado continuam disponiveis no tooltip do icone
        (`_status_text`), sem alargar o menu do tray.
        """
        return f"kscreeber {APP_VERSION}"

    def _status_text(self) -> str:
        text = (
            f"kscreeber {APP_VERSION} - {selected_model_summary(self.config)} - "
            f"Modo {self.mode} | Atalho: {format_hotkey(self.hotkey)}"
        )
        if self._download_status:
            text += f" | {self._download_status}"
        elif self._waiting_model:
            text += " | Carregando modelo..."
        if getattr(self, "_active_jobs", 0) > 1:
            text += f" | {self._active_jobs} transcrições na fila"
        elif getattr(self, "_active_jobs", 0) == 1:
            text += " | Transcrevendo..."
        if self.paused:
            text += " | PAUSADO"
        return text

    def _update_tray(self) -> None:
        if self.icon is None:
            return
        try:
            self.icon.title = self._status_text()
            self.icon.icon = create_icon_image(self.state)
            self.icon.update_menu()
        except Exception:
            pass

    # ------------------------------------------------------------------ tray
    def _mode_item(self, number: int, label: str) -> pystray.MenuItem:
        # O pystray chama a action com (icon, item) e o checked com (item).
        # Closures explicitas evitam que o default 'n=number' seja sobrescrito.
        def on_click(_icon, _item) -> None:
            self.set_mode(number)

        def is_checked(_item) -> bool:
            return self.mode == number

        return pystray.MenuItem(label, on_click, checked=is_checked, radio=True)

    def _build_menu(self) -> pystray.Menu:
        """Menu enxuto: modos, Configurações (unica janela), notas, pausa e sair."""
        return pystray.Menu(
            pystray.MenuItem(lambda _item: self._header_text(), lambda _item: None, enabled=False),
            pystray.MenuItem(
                "Modo de Transcrição",
                pystray.Menu(
                    self._mode_item(1, "Modo 1: Nota Markdown (Apertar/Apertar)"),
                    self._mode_item(2, "Modo 2: Copiar Texto (Segurar)"),
                    self._mode_item(3, "Modo 3: Copiar e Colar Auto (Segurar)"),
                ),
            ),
            pystray.MenuItem("Configurações...", lambda _item: self.open_settings()),
            pystray.MenuItem("Abrir Pasta de Notas", lambda _item: self.open_notes_folder()),
            pystray.MenuItem(
                lambda _item: "Retomar" if self.paused else "Pausar",
                lambda _item: self.toggle_pause(),
                checked=lambda _item: self.paused,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sair", lambda _item: self.exit_app()),
        )

    def run(self) -> None:
        self._listener.start()
        threading.Thread(
            target=self._hotkey_watchdog, name="kscreeberHotkeyWatchdog", daemon=True
        ).start()
        self.icon = pystray.Icon(
            "kscreeber",
            create_icon_image(State.IDLE),
            self._status_text(),
            self._build_menu(),
        )
        self._log("kscreeber iniciado")
        self.icon.run()

    # ------------------------------------------------------------------ acoes do tray
    def set_mode(self, mode: int) -> None:
        if mode not in (1, 2, 3):
            return
        with self._state_lock:
            recording = self.state == State.RECORDING
            current_mode = self.mode
        if recording:
            self._stop_recording(current_mode)
        self.mode = mode
        self._hold_active = False
        self.save_config()
        self._log(f"Modo alterado para {mode}")
        self._update_tray()

    def _active_backend(self) -> str:
        """Motor atualmente selecionado no menu unico."""
        return str(self.config.get("backend") or "whisper").strip().lower()

    def select_model(self, backend: str, key: str) -> None:
        """Seleciona motor + modelo no menu unico.

        So o modelo escolhido e recarregado: o cache dos outros modelos
        permanece no disco, mas nada e baixado sem essa escolha explicita.
        """
        backend = backend.strip().lower()
        old_backend = self._active_backend()
        old_whisper = str(self.config.get("model") or "")
        old_parakeet = str(self.config.get("parakeet_model") or "")
        old_compute = str(self.config.get("compute_type") or "")

        if backend == "whisper":
            preset = QUALITY_PRESETS.get(key)
            if preset is None:
                return
            self.config["backend"] = "whisper"
            self.config["quality_preset"] = key
            for setting, value in preset.items():
                if setting != "label":
                    self.config[setting] = value
            chosen = str(preset["label"])
        elif backend == "parakeet":
            spec = PARAKEET_MODELS.get(key)
            if spec is None:
                return
            self.config["backend"] = "parakeet"
            self.config["parakeet_model"] = key
            chosen = str(spec["label"])
        else:
            return

        changed = (
            backend != old_backend
            or (
                backend == "whisper"
                and (
                    str(self.config.get("model")) != old_whisper
                    or str(self.config.get("compute_type")) != old_compute
                )
            )
            or (
                backend == "parakeet"
                and str(self.config.get("parakeet_model")) != old_parakeet
            )
        )
        # Escolher explicitamente um modelo ausente permite o download uma vez,
        # mesmo com o Acesso = Offline; a preferencia continua inalterada.
        grant_first_download(self.config)
        self._log(
            "Permissao de primeiro download concedida ao modelo selecionado."
            if self.config.get("pending_model_download")
            else "Modelo selecionado ja estava disponivel localmente."
        )
        self.save_config()
        self._log(f"Motor / modelo selecionado: {chosen}")
        if changed:
            self._reload_model()
        self._update_tray()

    def set_preset(self, key: str) -> None:
        """Compatibilidade: aplica um preset Whisper pelo seletor unico."""
        self.select_model("whisper", key)

    def set_backend(self, backend: str, parakeet_model: str | None = None) -> None:
        """Compatibilidade: troca de motor pelo seletor unico."""
        if backend == "whisper":
            key = str(self.config.get("quality_preset") or "balanced")
            if key not in QUALITY_PRESETS:
                key = "balanced"
            self.select_model("whisper", key)
        elif backend == "parakeet":
            key = parakeet_model or str(
                self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL
            )
            if key not in PARAKEET_MODELS:
                key = DEFAULT_PARAKEET_MODEL
            self.select_model("parakeet", key)

    def set_model_access(self, value: str) -> None:
        """Define se o motor escolhido pode consultar/baixar modelos online."""
        if value not in MODEL_ACCESS_MODES:
            return
        self.config["local_files_only"] = value
        if value == "offline":
            # Offline continua sem rede apos o carregamento; se o modelo ativo
            # faltar, permitimos somente esse primeiro download.
            grant_first_download(self.config)
            if self.config.get("pending_model_download"):
                self._log("Primeiro download do modelo selecionado liberado.")
        else:
            self.config["pending_model_download"] = ""
        self.save_config()
        self._log(f"Acesso ao modelo: {value}")
        self._reload_model()
        self._update_tray()

    def set_busy_action(self, value: str) -> None:
        """Escolhe o que acontece se o atalho for usado durante uma transcricao."""
        if value not in ("queue", "block"):
            return
        self.busy_action = value
        self.config["busy_hotkey_action"] = value
        self.save_config()
        self._log(
            "Atalho durante transcricao: "
            + ("nova gravacao enfileirada" if value == "queue" else "gravacao bloqueada com aviso")
        )
        self._update_tray()

    def _handle_busy_hotkey(self, mode: int) -> None:
        """Atalho pressionado enquanto ainda ha transcricao em andamento."""
        if self.busy_action == "queue":
            self._log("Transcricao em andamento: iniciando gravacao seguinte.")
            self._start_recording(mode)
            return
        self._beep("blocked")
        self._log("Gravacao bloqueada: aguarde a transcricao terminar.")
        if self.icon is not None:
            try:
                self.icon.title = "kscreeber - Aguarde a transcrição terminar para gravar"
                self.icon.notify(
                    "Aguarde a transcrição terminar antes de gravar.", "kscreeber"
                )
                threading.Thread(
                    target=lambda: (time.sleep(3), self._update_tray()),
                    name="kscreeberBusyAlert",
                    daemon=True,
                ).start()
            except Exception:  # noqa: BLE001 - aviso e opcional
                pass

    def _settle_state(self) -> None:
        """Recalcula o estado; deve ser chamado com _state_lock adquirido."""
        recording = self.state == State.RECORDING
        if self._active_jobs:
            self.state = State.RECORDING if recording else State.PROCESSING
        else:
            self.state = State.RECORDING if recording else State.IDLE

    def _deliver_transcription(self, seq: int, text: str, mode: int) -> None:
        """Entrega a saida na ordem das gravacoes, mesmo se a siguiente acabar antes."""
        with self._output_condition:
            while seq != self._next_output_seq:
                self._output_condition.wait(timeout=30)
            try:
                if not text:
                    self._log(f"Transcricao {seq} sem texto reconhecido")
                else:
                    self._write_history(text, mode)
                    if mode == 1:
                        note = self._write_note(text)
                        self._log(f"Nota salva: {note.name}")
                    elif mode == 2:
                        pyperclip.copy(text)
                        self._log("Texto copiado para a area de transferencia")
                    else:
                        pyperclip.copy(text)
                        time.sleep(self.paste_delay)
                        self._paste_from_clipboard()
                        self._log("Texto copiado e colado no cursor ativo")
            except Exception as exc:  # noqa: BLE001
                self._log(f"Erro ao entregar transcricao {seq}: {exc!r}")
            finally:
                self._next_output_seq += 1
                self._output_condition.notify_all()

    # ------------------------------------------------------------------ manutencao
    def selected_model_cache_dir(self) -> Path | None:
        """Pasta do cache do unico modelo selecionado no menu Motor / Modelo."""
        if self._active_backend() == "parakeet":
            key = str(self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
            return gguf_cache_dir(key, MODELS_DIR)
        model = str(self.config.get("model") or "")
        return model_cache_dir(model) if model else None

    def selected_model_label(self) -> str:
        """Rotulo legivel do modelo selecionado (para a confirmacao)."""
        if self._active_backend() == "parakeet":
            key = str(self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL)
            return str(PARAKEET_MODELS.get(key, {}).get("label", key))
        preset = QUALITY_PRESETS.get(str(self.config.get("quality_preset") or ""))
        if preset and str(preset.get("model")) == str(self.config.get("model")):
            return f"Whisper · {preset['label']}"
        return f"Whisper · {self.config.get('model') or 'modelo atual'}"

    def ask_clear_models(self) -> None:
        """Pedem confirmacao antes de apagar apenas o modelo selecionado."""
        if selected_ui_key(self.config) == primary_model_key():
            self._log("Modelo primario so pode ser atualizado; limpeza bloqueada.")
            return
        if self.state == State.PROCESSING:
            self._log("Nao e possivel limpar modelos durante uma transcricao.")
            return
        target = self.selected_model_cache_dir()
        if target is None:
            self._log("Nao foi possivel localizar o cache do modelo selecionado.")
            return
        label = self.selected_model_label()
        status = (
            "Esse modelo esta instalado e sera apagado."
            if target.is_dir()
            else "Esse modelo ainda nao foi baixado (nada sera apagado)."
        )
        confirm_async(
            "Limpar modelo selecionado",
            f"Modelo selecionado: {label}\n"
            f"Cache: {target}\n\n"
            f"{status}\n"
            "Os demais modelos, notas e transcricoes NAO serao afetados.\n"
            "Depois da limpeza o app so baixara este modelo novamente quando "
            "voce gravar audio ou seleciona-lo de novo.",
            self._clear_models_confirmed,
            confirm_label="Limpar modelo",
            cancel_label="Cancelar",
        )

    def _clear_models_confirmed(self, confirmed: bool) -> None:
        """Apaga somente o cache do modelo selecionado, apos confirmacao."""
        if selected_ui_key(self.config) == primary_model_key():
            self._log("Modelo primario so pode ser atualizado; limpeza bloqueada.")
            return
        if not confirmed:
            self._log("Limpeza de modelo cancelada.")
            return

        target = self.selected_model_cache_dir()
        label = self.selected_model_label()
        if target is None:
            self._log("Nao foi possivel localizar o cache do modelo selecionado.")
            return

        # Invalida qualquer carregador em andamento e solta a referencia do
        # modelo para que o Windows permita apagar os arquivos.
        with self._model_start_lock:
            self._model_generation += 1
            self._model_loader_started = False
        self._model_event.clear()
        self._model_error = None
        self._waiting_model = False
        self.transcriber = None
        window = self._active_progress_window
        if window is not None:
            window.close()
            self._active_progress_window = None
        gc.collect()

        errors: list[str] = []
        removed = False
        if target.is_dir():
            try:
                shutil.rmtree(target)
                removed = True
            except OSError as exc:  # arquivo em uso, permissao, etc.
                errors.append(f"{target.name}: {exc}")

        self._download_status = ""
        if errors:
            self._log(
                f"Falha ao limpar o modelo selecionado ({label}): "
                f"{'; '.join(errors)}"
            )
        elif removed:
            self._log(f"Modelo selecionado removido: {label} ({target}).")
        else:
            self._log(f"Modelo selecionado ja nao estava instalado: {label}.")
        self._update_tray()
        self._refresh_settings_model_status()

    def _settings_model_options(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Opcoes atuais da aba Motor/Modelo, com estado do cache local."""
        whisper = [
            (key, model_option_label("whisper", key)) for key in QUALITY_PRESETS
        ]
        parakeet = [
            (key, model_option_label("parakeet", key)) for key in PARAKEET_MODELS
        ]
        return whisper, parakeet

    def _refresh_settings_model_status(self) -> None:
        """Atualiza os indicadores Instalado / Nao baixado sem reabrir a janela."""
        if self._settings_window is None or not self._settings_window.is_alive():
            return
        whisper, parakeet = self._settings_model_options()
        self._settings_window.refresh_model_options(whisper, parakeet)

    def open_settings(self) -> None:
        """Abre (ou traz para a frente) a unica janela de configuracoes."""
        if self._settings_window is not None and self._settings_window.is_alive():
            self._settings_window.focus()
            return
        help_text = ""
        if README_PATH.is_file():
            make_readme_readonly()
            try:
                help_text = README_PATH.read_text(encoding="utf-8")
            except OSError as exc:  # noqa: BLE001
                self._log(f"Falha ao ler README: {exc}")
        else:
            self._log(f"README nao encontrado: {README_PATH}")
        whisper_options, parakeet_options = self._settings_model_options()
        self._settings_window = SettingsWindow(
            hotkey=self.hotkey,
            retention_days=normalize_retention_days(
                self.config.get("history_retention_days")
            ),
            help_text=help_text,
            version=APP_VERSION,
            icon_path=str(WINDOW_ICON_PATH),
            banner_path=str(BANNER_PATH),
            busy_action=self.busy_action,
            on_busy_action=self.set_busy_action,
            whisper_options=whisper_options,
            parakeet_options=parakeet_options,
            access_options=[
                ("auto", "Automático (usa o cache e baixa apenas se faltar)"),
                (
                    "offline",
                    "Offline (padrão: sem internet; permite 1 download ao trocar de modelo)",
                ),
                ("online", "Online (pode consultar/baixar a qualquer momento)"),
            ],
            backend=self._active_backend(),
            whisper_key=str(self.config.get("quality_preset") or "balanced"),
            parakeet_key=str(
                self.config.get("parakeet_model") or DEFAULT_PARAKEET_MODEL
            ),
            access=str(self.config.get("local_files_only") or "auto"),
            auto_start_check=startup_is_enabled,
            on_hotkey=self._apply_hotkey,
            on_model=self.select_model,
            on_access=self.set_model_access,
            on_retention=self.set_retention_days,
            on_clear_history=self.clear_history,
            on_clear_model=self.ask_clear_models,
            on_auto_start=self.set_auto_start_enabled,
            on_capture_state_change=self._set_ui_capture,
            primary_model_key=primary_model_key(),
        )
        self._log("Janela unica de configuracoes aberta")

    def _set_ui_capture(self, active: bool) -> None:
        with self._hotkey_lock:
            self._ui_capture_active = bool(active)
            if active:
                self._pressed.clear()
                self._hold_active = False

    def _apply_hotkey(self, value: str | None) -> None:
        if not value:
            return
        normalized = normalize_hotkey(value)
        if not normalized:
            return
        self.hotkey = normalized
        with self._hotkey_lock:
            self._pressed.clear()
        self.save_config()
        self._log(f"Atalho alterado para {format_hotkey(normalized)} ({normalized})")
        self._update_tray()

    def set_retention_days(self, days: object) -> None:
        """Define por quantos dias (0-30) o historico e mantido apos o boot."""
        value = normalize_retention_days(days)
        self.config["history_retention_days"] = value
        self.save_config()
        self._log(
            f"Retencao do historico: {value} dia(s) "
            "(limpeza apenas na inicializacao apos reinicio)"
        )

    def clear_history(self) -> None:
        """Botao explicito da janela de configuracoes: zera o historico agora."""
        if clear_history_file():
            self._log("Historico limpo manualmente (notas e clipboard intactos)")
        else:
            self._log("Falha ao limpar o historico")

    def set_auto_start_enabled(self, wanted: bool) -> None:
        try:
            ok = set_startup_enabled(bool(wanted))
            if ok:
                self.config["auto_start"] = bool(wanted)
                self.save_config()
            state = "ativado" if wanted and ok else "desativado"
            self._log(f"Iniciar com o Windows: {state}")
        except Exception as exc:  # noqa: BLE001
            self._log(f"Falha ao alterar auto-start: {exc}")

    def open_notes_folder(self) -> None:
        """Abre a pasta das notas, nao a visualizacao do arquivo de historico."""
        try:
            os.startfile(str(NOTES_DIR))  # type: ignore[attr-defined]
        except AttributeError:  # pragma: no cover
            subprocess.Popen(["explorer", str(NOTES_DIR)])
        except Exception as exc:  # noqa: BLE001
            self._log(f"Falha ao abrir pasta de notas: {exc}")

    def toggle_pause(self) -> None:
        self.paused = not self.paused
        if self.paused:
            with self._hotkey_lock:
                self._pressed.clear()
                self._hold_active = False
            with self._state_lock:
                recording = self.state == State.RECORDING
                current_mode = self.mode
            if recording:
                self._stop_recording(current_mode)
        self.save_config()
        self._log("kscreeber pausado" if self.paused else "kscreeber retomado")
        self._update_tray()

    def exit_app(self) -> None:
        self._stop_event.set()
        if self._settings_window is not None:
            self._settings_window.close()
            self._settings_window = None
        if self._active_progress_window is not None:
            self._active_progress_window.close()
            self._active_progress_window = None
        with self._state_lock:
            recording = self.state == State.RECORDING
        if recording:
            self.recorder.stop()  # descarta audio sem transcrever
        try:
            self._listener.stop()
        except Exception:
            pass
        self.save_config()
        self._log("kscreeber encerrado")
        if self.icon is not None:
            self.icon.stop()

    # ---------------------------------------------------------------- watchdog
    def _ensure_listener(self) -> None:
        """Reinicia o listener do pynput se a thread tiver morrido."""
        if self._stop_event.is_set():
            return
        try:
            if self._listener.is_alive():
                return
        except Exception:  # noqa: BLE001
            pass
        self._log("Listener de teclado parou; reiniciando...")
        with self._hotkey_lock:
            self._pressed.clear()
        try:
            self._listener.stop()
        except Exception:  # noqa: BLE001
            pass
        listener = keyboard.Listener(
            on_press=self._on_press, on_release=self._on_release
        )
        self._listener = listener
        try:
            listener.start()
        except Exception as exc:  # noqa: BLE001
            self._log(f"Falha ao reiniciar listener de teclado: {exc!r}")

    def _hotkey_watchdog(self) -> None:
        """Re-sincroniza o atalho após inatividade/suspensão do Windows.

        Diagnostico do problema relatado: o icone de tray continuava ativo e
        Pausar/Retomar fazia o atalho voltar. Esse fluxo apenas limpa
        ``_pressed`` — ou seja, o Windows nao entregou um key-up (dormencia,
        bloqueio de tela ou troca de foco) e a tecla ficou "presa" na memoria
        do app, fazendo o key-repeat ser ignorado para sempre. Aqui essa
        limpeza passa a acontecer sozinha, sem exigir accao do usuario.
        """
        last_mono = time.monotonic()
        last_wall = time.time()
        while not self._stop_event.wait(WATCHDOG_INTERVAL_SECONDS):
            now_mono = time.monotonic()
            now_wall = time.time()
            # Se o relogio de parede avancou muito mais que o monotonico,
            # o PC suspendeu e voltou (ou o relogio foi ajustado).
            resumed = (now_wall - last_wall) - (now_mono - last_mono) > 5.0
            last_mono, last_wall = now_mono, now_wall

            self._ensure_listener()

            with self._hotkey_lock:
                stale = bool(self._pressed) and (
                    now_mono - self._last_key_event >= KEY_STALE_SECONDS
                )
                should_reset = stale or resumed
                had_keys = bool(self._pressed)
                if should_reset:
                    self._pressed.clear()
                    with self._state_lock:
                        recording = self.state == State.RECORDING
                    if not recording:
                        self._hold_active = False
                    self._last_key_event = now_mono
            if should_reset and (had_keys or resumed):
                reason = "retorno de suspensao" if resumed else "tecla presa por inatividade"
                self._log(f"Atalho re-sincronizado ({reason})")

    # ------------------------------------------------------------------ teclado
    def _on_press(self, key) -> None:
        token = canonical_key(key)
        with self._hotkey_lock:
            self._last_key_event = time.monotonic()
            if self._ui_capture_active or self._injecting_paste or self.paused:
                return
            if token is None or token in self._pressed:
                return  # ignora key-repeat
            self._pressed.add(token)
            matched = canonical_combo(self._pressed) == self.hotkey
        if not matched:
            return

        with self._state_lock:
            state, mode = self.state, self.mode
        if state == State.RECORDING:
            if mode == 1:
                self._stop_recording(mode)
            return
        if state == State.IDLE:
            if mode != 1:
                with self._hotkey_lock:
                    self._hold_active = True
            self._start_recording(mode)
            return
        if state == State.PROCESSING:
            self._handle_busy_hotkey(mode)

    def _on_release(self, key) -> None:
        token = canonical_key(key)
        with self._hotkey_lock:
            self._last_key_event = time.monotonic()
            if token is not None:
                self._pressed.discard(token)
            if self._ui_capture_active or self._injecting_paste or self.paused:
                return
            stop_hold = (
                self.mode in (2, 3)
                and self._hold_active
                and not combo_is_held(self.hotkey, self._pressed)
            )
            if stop_hold:
                self._hold_active = False
        if not stop_hold:
            return
        with self._state_lock:
            state, mode = self.state, self.mode
        if state == State.RECORDING:
            self._stop_recording(mode)

    # ------------------------------------------------------------------ gravacao
    def _start_recording(self, mode: int) -> None:
        with self._state_lock:
            if self.state == State.RECORDING:
                return
            if self.state == State.PROCESSING and self.busy_action != "queue":
                return
            self.state = State.RECORDING
            self._hold_active = mode != 1
        try:
            self.recorder.start()
        except Exception as exc:  # noqa: BLE001
            with self._state_lock:
                self._hold_active = False
                self._settle_state()
            self._log(f"Falha ao abrir microfone: {exc}")
            return
        self._update_tray()
        self._beep("start")
        self._log(f"Gravacao iniciada (modo {mode})")

    def _stop_recording(self, mode: int) -> None:
        with self._state_lock:
            if self.state != State.RECORDING:
                return
            self.state = State.PROCESSING
            self._job_counter += 1
            self._active_jobs += 1
            seq = self._job_counter
        self._hold_active = False
        wav_path = self.recorder.stop()
        self._update_tray()
        self._beep("stop")
        threading.Thread(
            target=self._process_audio,
            args=(wav_path, mode, seq),
            name=f"kscreeberTranscribe-{seq}",
            daemon=True,
        ).start()

    def _process_audio(self, wav_path, mode: int, seq: int) -> None:
        text = ""
        try:
            if wav_path is None:
                self._log("Nenhum audio capturado")
            else:
                duration = wav_duration(wav_path)
                if duration < self.min_duration:
                    self._log(
                        f"Gravacao {seq} de {duration:.2f}s descartada "
                        f"(minimo {self.min_duration}s)"
                    )
                else:
                    # Um modelo por vez; a gravacao seguinte comeca na hora, mas
                    # sua transcricao espera a anterior terminar.
                    with self._transcription_lock:
                        text = self._get_transcriber().transcribe(wav_path)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Erro no processamento da gravacao {seq}: {exc!r}")
        finally:
            if wav_path is not None:
                try:
                    Path(wav_path).unlink(missing_ok=True)
                except Exception:  # noqa: BLE001 - never trava a fila de saida
                    pass

        self._deliver_transcription(seq, text, mode)
        with self._state_lock:
            self._active_jobs = max(0, self._active_jobs - 1)
            self._settle_state()
        self._update_tray()

    def _paste_from_clipboard(self) -> None:
        """Simula Ctrl+V ignorando os eventos sinteticos no listener global."""
        self._injecting_paste = True
        try:
            self._keyboard_controller.press(keyboard.Key.ctrl)
            self._keyboard_controller.press("v")
            self._keyboard_controller.release("v")
            self._keyboard_controller.release(keyboard.Key.ctrl)
        finally:
            self._injecting_paste = False

    # ------------------------------------------------------------------ saida
    def _write_history(self, text: str, mode: int) -> None:
        """Acumula somente as transcricoes imediatas (Modos 2 e 3).

        O Modo 1 vira nota Markdown em arquivo proprio e NAO entra no historico
        geral: isso evita que 00_historico_geral.txt seja sobrecarregado pelas
        transcricoes destinadas a notas. A limpeza por tempo continua sendo
        avaliada apenas na inicializacao seguinte a um reinicio do PC.
        """
        if mode == 1:
            return
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        flat = " ".join(text.split())
        with HISTORY_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] [Modo {mode}] {flat}\n")

    def _write_note(self, text: str) -> Path:
        now = datetime.now()
        filename = now.strftime("%Y-%m-%d_%H-%M-%S") + ".md"
        path = NOTES_DIR / filename
        suffix = 1
        while path.exists():
            path = NOTES_DIR / f"{now.strftime('%Y-%m-%d_%H-%M-%S')}_{suffix}.md"
            suffix += 1
        header = now.strftime("%d/%m/%Y %H:%M:%S")
        path.write_text(f"# Nota de Voz - {header}\n\n{text}\n", encoding="utf-8")
        return path


def main() -> None:
    if not acquire_single_instance():
        log_without_app("Outra instancia do kscreeber ja esta em execucao; encerrando.")
        return
    app = kscreeberApp()
    try:
        app.run()
    except KeyboardInterrupt:
        app.exit_app()


if __name__ == "__main__":
    main()
