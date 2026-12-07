"""

OnStep Controller v2.6.1
======================
Полнофункциональный GUI-контроллер для OnStep / OnStepX.

ДОБАВЛЕНО в v2.6.1:
  • Всплывающие подсказки (tooltips) для кнопок, чекбоксов и радиокнопок.
    При наведении видно LX200-команду и краткое пояснение действия.
    Список подсказок — словарь TOOLTIPS в начале файла.
  • Блок «Парковка и Дом»: добавлена кнопка «📌 Задать парковку :hQ#»
    (Set Park). Исправлены подписи: «🏠 Задать Home» (:hC#),
    «🔍 Найти Home» (:hF#), «↺ Home Reset» (:hZ#). Операции :hQ# и :hC#
    теперь запрашивают подтверждение (перезаписывают сохранённые точки).
ДОБАВЛЕНО в v2.6.0:
  • АВТОУСТАНОВКА ЗАВИСИМОСТЕЙ. При запуске на «чистом» ПК программа сама
    проверяет наличие нужных пакетов (pyserial, esptool) и доустанавливает
    недостающие через pip, показывая окно с журналом установки.
    Учитываются venv, --user и PEP 668 (--break-system-packages).
    Отключить: переменная окружения ONSTEP_NO_AUTOINSTALL=1
    Проверка вручную: вкладка «🔧 Сервис» → «📦 Зависимости».
  • НОВАЯ ВКЛАДКА «🌌 Небо»: интерактивная небесная сфера с горизонтом
    и перекрестьем, показывающим, куда направлена труба ПРЯМО СЕЙЧАС
    (по координатам монтировки, времени и координатам сайта).
      - два режима: «Купол» (вид сверху) и «3D-сфера» (вращение мышью);
      - горизонт, сетка высот/азимутов, меридиан, небесный экватор, полюс;
      - каталог 1105 звёзд до 4.5ᵐ (535 с собственными именами) и фигуры
        всех 88 созвездий с подписями; Солнце и Луна;
      - регулятор предела звёздной величины, при увеличении показываются
        более слабые звёзды и больше названий;
      - след движения трубы, маркер цели GoTo;
      - клик по небу/звезде → координаты RA/Dec, кнопка «Навестись».

ИСПРАВЛЕНО в v2.6.0:
  • Знаки долготы и часового пояса. OnStep, следуя LX200, хранит долготу
    с обратным знаком (восток отрицательный) и смещение UTC, обратное
    часовому поясу. Раньше поля вкладки «Сайт» уходили в монтировку как
    есть, и место получалось зеркальным по долготе (для Москвы — 37° з.д.
    вместо в.д., LST мимо на ~5 часов). Теперь интерфейс остаётся
    человеческим (восток «+», MSK = UTC+3), а знак переворачивается при
    записи и при чтении.
  • Формат параметров LX200: секунды передаются через «:», а не апостроф
    (иначе прошивка откатывалась на низкую точность и отбрасывала их),
    градусы дополняются нулями до нужной разрядности — :Sd/:Sa/:St ждут
    две цифры, :Sz/:Sg — три. Касается и целей GoTo.
  • Ответы «1»/«0» на команды записи теперь читаются и показываются в
    журнале. Раньше они не разбирались и склеивались со следующим
    ответом монтировки, портя его.

ИЗМЕНЕНО в v2.5.4:
  • Меридиан (сторона трубы) запрашивается отдельной командой :Gm#
    (в коротком формате GW# этот параметр не передаётся).
  • _decode_gw полностью переписан под реальный формат прошивки
    OnStep 10.x: строка "GT0" — 3 символа (тип/трекинг/состояние).
    Третий символ одновременно кодирует парковку и движение.
  • Разгрузка потока команд: теперь опрос разбит на уровни частоты:
      - каждые 3 с  (каждый тик): STATUS, PIER, LTIME, RA, DEC, ALT, AZ
      - каждые 15 с (каждый 5-й тик): DATE, LST
      - каждые 30 с (каждый 10-й тик): LAT_SITE, LON_SITE, UTC_SITE,
                                        FW_PROD, FW_VER, FW_DATE

ИЗМЕНЕНО в v2.5.3:
  • В выпадающих списках COM-портов теперь видно описание устройства.

ИЗМЕНЕНО в v2.5.2:
  • Вкладка «📥 Прошивка» упрощена (только файл, порт, две кнопки).

ИСПРАВЛЕНО в v2.5.1:
  • Прошивка переписана под ESP32 / esptool.

Зависимости ставятся автоматически   |   Python 3.9+
"""

import sys, os, re, math, socket, threading, queue, collections, datetime, time, subprocess, shutil
import importlib, importlib.util
from abc import ABC, abstractmethod
from typing import Optional, Callable, List, Tuple

# ══════════════════════════════════════════════════════════════════════
#  БЛОК АВТОУСТАНОВКИ ЗАВИСИМОСТЕЙ
#  Выполняется ДО импорта сторонних библиотек.
# ══════════════════════════════════════════════════════════════════════
MIN_PY = (3, 9)

#            модуль      пакет pip     обязателен  зачем нужен
REQUIREMENTS = [
    ("serial",  "pyserial", True,  "связь с OnStep по COM/USB"),
    ("esptool", "esptool",  False, "прошивка плат ESP32 (вкладка «📥 Прошивка»)"),
]

_PIP_NAME = {"serial": "pyserial"}
_ENV_RETRY = "ONSTEP_DEPS_RETRY"


def _noconsole() -> int:
    """Не открывать чёрное окно консоли под Windows."""
    return 0x08000000 if sys.platform == "win32" else 0


def _module_present(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def module_version(mod: str) -> str:
    """Версия установленного пакета (или '?')."""
    try:
        from importlib import metadata
        for pkg in (_PIP_NAME.get(mod, mod), mod):
            try:
                return metadata.version(pkg)
            except Exception:
                continue
    except Exception:
        pass
    try:
        return str(getattr(importlib.import_module(mod), "__version__", "?"))
    except Exception:
        return "?"


def missing_requirements(required_only: bool = False) -> list:
    out = []
    for mod, pkg, req, why in REQUIREMENTS:
        if required_only and not req:
            continue
        if not _module_present(mod):
            out.append((mod, pkg, req, why))
    return out


def _in_venv() -> bool:
    return hasattr(sys, "real_prefix") or sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def _run_stream(cmd: list, log: Callable[[str], None]) -> int:
    """Запускает процесс и построчно отдаёт вывод в log(). Возвращает код возврата."""
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, bufsize=1, encoding="utf-8", errors="replace",
                             creationflags=_noconsole())
    except Exception as e:
        log(f"   ✗ не удалось запустить: {e}")
        return -1
    try:
        for line in p.stdout:
            line = line.rstrip()
            if line:
                log("   " + line[:200])
    except Exception:
        pass
    return p.wait()


def _ensure_pip(log: Callable[[str], None]) -> bool:
    if _module_present("pip"):
        return True
    log("pip не найден — пробуем ensurepip…")
    try:
        subprocess.run([sys.executable, "-m", "ensurepip", "--default-pip"],
                       capture_output=True, text=True, timeout=300,
                       creationflags=_noconsole())
    except Exception as e:
        log(f"   ✗ ensurepip: {e}")
    importlib.invalidate_caches()
    return _module_present("pip")


def pip_install(pkg: str, log: Callable[[str], None] = print) -> bool:
    """
    Ставит пакет, последовательно пробуя разные стратегии:
      1) обычная установка
      2) --user                      (нет прав на system site-packages)
      3) --break-system-packages     (Debian/Ubuntu, PEP 668)
      4) --user --break-system-packages
    """
    if not _ensure_pip(log):
        log("❌ pip недоступен. Установите пакеты вручную.")
        return False
    base = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    attempts = [base + [pkg]]
    if not _in_venv():
        attempts += [base + ["--user", pkg],
                     base + ["--break-system-packages", pkg],
                     base + ["--user", "--break-system-packages", pkg]]
    for i, cmd in enumerate(attempts, 1):
        log(f"→ попытка {i}/{len(attempts)}: pip install {' '.join(cmd[5:])}")
        if _run_stream(cmd, log) == 0:
            log(f"   ✅ {pkg} установлен")
            _refresh_import_paths()
            return True
    log(f"   ❌ не удалось установить {pkg}")
    return False


def _refresh_import_paths():
    """Чтобы только что установленные пакеты стали видны без перезапуска."""
    try:
        import site
        usp = site.getusersitepackages() if hasattr(site, "getusersitepackages") else None
        paths = [usp] if isinstance(usp, str) else list(usp or [])
        for p in paths:
            if p and os.path.isdir(p) and p not in sys.path:
                sys.path.append(p)
    except Exception:
        pass
    importlib.invalidate_caches()


class _BootWindow:
    """Маленькое окно с журналом установки (или печать в консоль, если нет Tk)."""

    def __init__(self, title: str = "OnStep Controller — установка зависимостей"):
        self.tk = None
        self.txt = None
        self.bar = None
        try:
            import tkinter as _tk
            from tkinter import ttk as _ttk
            self.tk = _tk.Tk()
            self.tk.title(title)
            self.tk.geometry("700x360")
            self.tk.configure(bg="#12121e")
            _tk.Label(self.tk, text="🔧  Проверка и установка недостающих библиотек",
                      bg="#12121e", fg="#00aaff",
                      font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
            self.bar = _ttk.Progressbar(self.tk, mode="determinate", maximum=100)
            self.bar.pack(fill="x", padx=12, pady=(0, 6))
            self.txt = _tk.Text(self.tk, bg="#080814", fg="#00ee88", relief="flat",
                                font=("Consolas", 9), wrap="none")
            self.txt.pack(fill="both", expand=True, padx=12, pady=(0, 12))
            self.tk.update()
        except Exception:
            self.tk = None

    def log(self, msg: str):
        if self.tk is None:
            print(msg)
            return
        try:
            self.txt.insert("end", msg + "\n")
            self.txt.see("end")
            self.tk.update()
        except Exception:
            print(msg)

    def progress(self, pct: float):
        if self.bar is not None:
            try:
                self.bar.configure(value=max(0, min(100, pct)))
                self.tk.update()
            except Exception:
                pass

    def wait_and_close(self, hold: float = 1.2):
        if self.tk is None:
            return
        try:
            self.tk.update()
            time.sleep(hold)
            self.tk.destroy()
        except Exception:
            pass


def bootstrap_dependencies():
    """Главная функция автоустановки. Вызывается один раз при старте."""
    if os.environ.get("ONSTEP_NO_AUTOINSTALL") == "1":
        return

    if sys.version_info < MIN_PY:
        print(f"⚠ Нужен Python {MIN_PY[0]}.{MIN_PY[1]}+ — у вас "
              f"{sys.version_info.major}.{sys.version_info.minor}")

    # tkinter через pip не ставится — только системным пакетом
    if not _module_present("tkinter"):
        msg = ("❌ Не найден модуль tkinter (графический интерфейс).\n"
               "   Debian/Ubuntu:  sudo apt install python3-tk\n"
               "   Fedora:         sudo dnf install python3-tkinter\n"
               "   Windows/macOS:  переустановите Python с python.org "
               "(галочка «tcl/tk and IDLE»).")
        print(msg)
        sys.exit(1)

    miss = missing_requirements()
    if not miss:
        return

    ui = _BootWindow()
    ui.log(f"Python  : {sys.version.split()[0]}  ({sys.executable})")
    ui.log(f"Окружение: {'venv' if _in_venv() else 'системное'}")
    ui.log(f"Не хватает пакетов: {len(miss)}")
    ui.log("─" * 72)

    installed_any = False
    for i, (mod, pkg, req, why) in enumerate(miss, 1):
        ui.progress(100.0 * (i - 1) / len(miss))
        ui.log(f"📦 [{i}/{len(miss)}] {pkg} — {why}"
               f"{'' if req else '   (не обязателен)'}")
        if pip_install(pkg, ui.log):
            installed_any = True
        ui.log("─" * 72)
    ui.progress(100)

    _refresh_import_paths()
    still = missing_requirements()
    still_req = [m for m in still if m[2]]

    if not still:
        ui.log("✅ Все зависимости на месте. Запускаем программу…")
        ui.wait_and_close()
        return

    # Иногда пакет установлен, но виден только после перезапуска интерпретатора
    if still_req and installed_any and os.environ.get(_ENV_RETRY) != "1":
        ui.log("♻ Перезапуск программы для подхвата новых пакетов…")
        ui.wait_and_close(0.6)
        env = os.environ.copy()
        env[_ENV_RETRY] = "1"
        try:
            subprocess.Popen([sys.executable] + sys.argv, env=env)
        except Exception as e:
            print(f"Не удалось перезапустить: {e}")
        sys.exit(0)

    if still_req:
        names = ", ".join(m[1] for m in still_req)
        ui.log("")
        ui.log(f"❌ Не установлены обязательные пакеты: {names}")
        ui.log(f"   Установите вручную:  {os.path.basename(sys.executable)} -m pip install {names}")
        ui.log("   Окно закроется через 15 секунд.")
        if ui.tk is not None:
            try:
                ui.tk.update(); time.sleep(15)
            except Exception:
                pass
        sys.exit(1)

    ui.log("⚠ Необязательные пакеты не установлены — часть функций будет недоступна.")
    ui.wait_and_close()


bootstrap_dependencies()

# ── теперь можно импортировать всё остальное ─────────────────────────
from tkinter import *
from tkinter import ttk, messagebox, filedialog

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    print("Не удалось импортировать pyserial. Установите: pip install pyserial")
    sys.exit(1)

# ──────────────────────────────────────────────────────────────────────
C_BG  = "#12121e"; C_BG2 = "#1a1a2e"; C_BG3 = "#0f3460"
C_FG  = "#e0e0e0"; C_DIM = "#778888"; C_ACC = "#00aaff"
C_GREEN = "#00ee88"; C_YEL = "#ffcc33"; C_RED = "#ff4455"
C_LOG = "#080814";  C_ORG = "#ff8833"

# ══════════════════════════════════════════════════════════════════════
#  ПОДСКАЗКИ (tooltips)
#  Ключ = точный текст виджета (кнопка/чекбокс/радио).
#  Значение = пояснение, появляющееся при наведении мыши.
# ══════════════════════════════════════════════════════════════════════
TOOLTIPS = {

    # ── Слежение ─────────────────────────────────────────────────────
    "▶ Вкл.":      ":Te#  включить ведение",
    "■ Стоп (ротатор)": ":rQ#  остановить ротатор",
    "■ Выкл.":     ":Td#  выключить ведение",
    "⭐ Sidereal": ":TS#  звёздная скорость (по умолчанию для астрофото)",
    "☽ Lunar":     ":TL#  лунная скорость",
    "☀ Solar":     ":TG#  солнечная скорость",
    "♦ King":      ":TK#  King — компенсация рефракции у горизонта",
    "➕ Freq+":    ":T+#  увеличить частоту ведения",
    "➖ Freq-":    ":T-#  уменьшить частоту ведения",
    "🔄 Reset":    ":TR#  сбросить частоту к номиналу",

    # ── Джойстик ─────────────────────────────────────────────────────
    "■\nСТОП": ":Q#   остановить движение",
    "↖":       ":Mn# + :Mw#  движение на северо-запад",
    "↑ С":     ":Mn#  движение на север (Dec+/Alt+)",
    "↗":       ":Mn# + :Me#  движение на северо-восток",
    "← З":     ":Mw#  движение на запад (RA−/Az−)",
    "В →":     ":Me#  движение на восток (RA+/Az+)",
    "↙":       ":Ms# + :Mw#  движение на юго-запад",
    "↓ Ю":     ":Ms#  движение на юг (Dec−/Alt−)",
    "↘":       ":Ms# + :Me#  движение на юго-восток",

    # ── GoTo / синхронизация ────────────────────────────────────────
    "🎯  Навестись RA/Dec":      ":Sr# :Sd# :MS#  наведение по экваториальным координатам",
    "🎯  Навестись Alt/Az":      ":Sa# :Sz# :MA#  наведение по горизонтальным координатам",
    "⏱  Синхр. Время+Дату с ПК": ":SC# :SL#  записать дату и время с компьютера в монтировку",
    "⭐  Sync позиции (:CM#)":   ":CM#  сообщить монтировке, что она смотрит именно на эту точку",

    # ── Лимиты ──────────────────────────────────────────────────────
    "Применить": ":Sh# :So#  записать минимальный и максимальный лимиты высоты",
    "🔄":        "перечитать значение с монтировки",

    # ── Фокусер ─────────────────────────────────────────────────────
    "🔄 Позиция":  ":FP#  запросить текущую позицию фокусера",
    "🌡 Темп.":    ":Ft#  запросить температуру фокусера",
    "▶  Перейти":  ":FG#  переместить фокусер в заданную позицию",
    "⬆ Внутрь":    ":F-#  движение внутрь",
    "⬇ Наружу":    ":F+#  движение наружу",
    "■ Стоп":      ":FQ#  остановить фокусер",
    "🐇 Быстро":   ":FF#  быстрая скорость",
    "🐢 Медленно": ":FS#  медленная скорость",
    "↺ Обнулить":  ":FZ#  обнулить счётчик позиции",

    # ── Ротатор ─────────────────────────────────────────────────────
    "◀ По часовой":     ":r>#  вращение по часовой стрелке",
    "▶ Против часовой": ":r<#  вращение против часовой стрелки",
    "■ Стоп":           ":rQ#  остановить ротатор",
    "↺ В ноль":         ":rZ#  обнулить позицию ротатора",
    "▶  Перейти":       ":rS#  повернуть в заданный угол",
    "▶ ВКЛ (:r+#)":     ":r+#  включить де-ротацию (для Alt/Az монтировок)",
    "■ ВЫКЛ (:r-#)":    ":r-#  выключить де-ротацию",

    # ── PEC / Align ─────────────────────────────────────────────────
    "▶ Включить PEC":        ":$QZ+#  включить периодическую коррекцию ошибки червяка",
    "■ Выключить PEC":       ":$QZ-#  выключить PEC",
    "⏺ Начать запись":       ":$QZ/#  начать запись кривой PEC",
    "💾 Сохранить в EEPROM": ":$QZ!#  сохранить кривую PEC в энергонезависимую память",
    "🗑 Очистить буфер":     ":$QZC#  очистить буфер PEC",
    "➕ Добавить (:A+#)":    ":A+#  добавить текущую точку к модели выравнивания",
    "✅ Принять (:A:#)":     ":A:#  принять выравнивание и пересчитать модель",
    "🗑 Сбросить (:AR#)":    ":AR#  сбросить все точки выравнивания",
    "🧭  Начать (:AP#)":     ":AP#  начать процедуру полярной юстировки",

    # ── Сайт ────────────────────────────────────────────────────────
    "💾  Сохранить": ":St# :Sg# :SG#  записать широту, долготу и часовой пояс в монтировку",
    "🔄 Широта":     ":Gt#  перечитать широту",
    "🔄 Долгота":    ":Gg#  перечитать долготу",
    "🔄 UTC":        ":GG#  перечитать смещение UTC",
    "Актив.":        ":W#  сделать этот слот активным сайтом",
    "💾":            "сохранить значение",

    # ── Конфигурация ────────────────────────────────────────────────
    "📥  Считать всё":     "прочитать тип монтировки, обе оси и параметр червяка",
    "🔓 Advanced ON":      ":SXAC,0#  разрешить запись параметров конфигурации",
    "📥 Считать":          ":GXEM#  прочитать тип монтировки",
    "💾 Записать":         ":SXEM#  записать тип монтировки (нужна перезагрузка)",
    "📥 Считать ось 1":    ":GXA1#  прочитать параметры оси 1 (RA/Az)",
    "📥 Считать ось 2":    ":GXA2#  прочитать параметры оси 2 (Dec/Alt)",
    "💾 Записать ось 1":   ":SXA1#  записать параметры оси 1",
    "💾 Записать ось 2":   ":SXA2#  записать параметры оси 2",
    "↩ Вернуть (Revert)": ":SXA#,R#  откатить несохранённые изменения оси",
    "▶  Рассчитать":       "посчитать шаги/градус и шаги/оборот червяка",
    "→ Применить к Оси 1": "перенести результат расчёта в поля оси 1",
    "→ Применить к Оси 2": "перенести результат расчёта в поля оси 2",

    # ── Сервис ──────────────────────────────────────────────────────
    "⏱ Синхр. с ПК":               ":SC# :SL#  синхронизировать время и дату с компьютером",
    "🔄 Время":                    ":GL#  перечитать местное время",
    "🔄 Дата":                     ":GC#  перечитать дату",
    "🔍 Проверить":                "проверить наличие pyserial и esptool",
    "⬇ Установить недостающие":    "установить отсутствующие пакеты через pip",
    "🔄  Перезагрузить (:ERESET#)": ":ERESET#  программная перезагрузка контроллера",
    "🗑  Сброс EEPROM (:ENVRESET#)":":ENVRESET#  стереть все настройки в EEPROM",
    "🔔  Пищалка ВКЛ":              ":SXX9:1#  включить пищалку",
    "🔇  Пищалка ВЫКЛ":             ":SXX9:0#  выключить пищалку",
    "▶ ОТПРАВИТЬ":                  "отправить введённую LX200-команду",

    # ── Прошивка ────────────────────────────────────────────────────
    "🔍  Проверить плату": "считать тип чипа ESP32 через esptool (без записи)",
    "🚀  ПРОШИТЬ":         "записать BIN-файл в плату по адресу 0x10000",
    "✖  Отмена":           "прервать текущую прошивку",
    "🧹 Журнал":           "очистить журнал прошивки",
    "📂 Обзор…":           "выбрать файл прошивки .bin",
    "⟳ Обновить":          "перечитать список COM-портов",
    "⟳":                   "обновить список COM-портов",

    # ── Подключение ─────────────────────────────────────────────────
    "▶ ПОДКЛЮЧИТЬ": "открыть соединение с монтировкой (Serial или WiFi/TCP)",
    "■ ОТКЛ.":      "закрыть соединение",

    # ── Статус ──────────────────────────────────────────────────────
    "🔄  Полный опрос прямо сейчас": "принудительно запросить все параметры у монтировки",

    # ── Питание ─────────────────────────────────────────────────────
    "ВКЛ": "включить/выключить выход (реле или нагреватель)",

    # ── Небо: режим и слои ──────────────────────────────────────────
    "🗺  Купол (вид сверху)":     "плоская карта неба: центр — зенит, край — горизонт",
    "🌐  3D-сфера (вращение)":    "объёмная полусфера; вращение — перетаскиванием мыши",
    "⟳ Сброс":                    "вернуть исходный вид и масштаб (зум ×1, камера на юг)",
    "🔍+":                        "приблизить карту (то же — колесо мыши вверх)",
    "🔍−":                        "отдалить карту (то же — колесо мыши вниз)",
    "🎯 Следить за трубой (3D)":  "автоматически поворачивать камеру вслед за телескопом",
    "🖱 Обратить вращение мышью": "инвертировать направление вращения при перетаскивании",

    # ── Небо: что показывать ────────────────────────────────────────
    "Сетка высот/азимутов":  "круги равных высот (15°/30°/45°/60°/75°) и радиальные азимуты",
    "Звёзды":                "рисовать звёзды из каталога (1105 шт. до 4.5ᵐ)",
    "Названия звёзд":        "подписывать имена ярких звёзд",
    "Линии созвездий":       "соединять звёзды линиями фигур 88 созвездий",
    "Названия созвездий":    "подписывать названия созвездий в их центре",
    "Солнце и Луна":         "показывать положение Солнца и Луны на текущий момент",
    "След трубы":            "рисовать траекторию движения телескопа за сеанс",
    "Зеркально (вид с земли)": "отразить карту по горизонтали — как если смотреть вверх лёжа",

    # ── Небо: данные и точки ────────────────────────────────────────
    "Долгота: восток «+»":   "интерпретация знака долготы: снимите галочку, если восток у вас «−»",
    "🧹 Очистить след":      "удалить накопленную траекторию движения трубы",
    "📌 В поля GoTo (без наведения)":
        "перенести координаты выбранной точки в поля вкладки «Управление»",
    "🎯 Навестись на точку": "навести телескоп на выбранную точку (ниже горизонта — отказ)",
}
# ──────────────────────────────────────────────────────────────────────
#  ТРАНСПОРТ
# ──────────────────────────────────────────────────────────────────────
class Transport(ABC):
    @abstractmethod
    def open(self): ...
    @abstractmethod
    def close(self): ...
    @abstractmethod
    def write(self, d: bytes): ...
    @abstractmethod
    def read_available(self) -> bytes: ...
    @abstractmethod
    def is_open(self) -> bool: ...

class SerialTransport(Transport):
    def __init__(self, p, b): self._p, self._b, self._s = p, b, None
    def open(self):  self._s = serial.Serial(self._p, self._b, timeout=0.1)
    def close(self):
        if self._s and self._s.is_open: self._s.close()
        self._s = None
    def write(self, d):
        if self._s and self._s.is_open: self._s.write(d)
    def read_available(self):
        if self._s and self._s.is_open and self._s.in_waiting:
            return self._s.read(self._s.in_waiting)
        return b""
    def is_open(self): return bool(self._s and self._s.is_open)
    def __repr__(self): return f"Serial({self._p}@{self._b})"

class SocketTransport(Transport):
    def __init__(self, h, p): self._h, self._p, self._sk = h, p, None
    def open(self):
        s = socket.socket(); s.settimeout(3)
        s.connect((self._h, self._p)); s.settimeout(0.1); self._sk = s
    def close(self):
        if self._sk:
            try: self._sk.close()
            except: pass
        self._sk = None
    def write(self, d):
        if self._sk: self._sk.send(d)
    def read_available(self):
        if not self._sk: return b""
        try:
            return self._sk.recv(4096)
        except socket.timeout:
            return b""
        except (OSError, ConnectionResetError):
            self._sk = None
            return b""
    def is_open(self): return self._sk is not None
    def __repr__(self): return f"Socket({self._h}:{self._p})"

# ──────────────────────────────────────────────────────────────────────
#  РАЗБОР ОТВЕТА :GXAn#
# ──────────────────────────────────────────────────────────────────────
class AxisSettings:
    def __init__(self):
        self.spm = self.min_lim = self.max_lim = "0"
        self.driver = 0
        self.ustep = "16"; self.ustep_goto = "OFF"
        self.ihold = self.irun = self.igoto = "OFF"
        self.reverse = False
        self.p = self.i = self.d = "0"
        self.pgoto = self.igoto_pid = self.dgoto = "0"
        self.raw = ""

def decode_axis_settings(raw: str) -> Optional[AxisSettings]:
    parts = [p.strip() for p in raw.split(",")]
    if not parts: return None
    a = AxisSettings(); a.raw = raw
    def _v(p): return "OFF" if p in ("-1","") else p
    try:
        a.spm = parts[0]
        if len(parts) > 1: a.reverse = (parts[1] == "-2")
        if len(parts) > 2: a.min_lim = parts[2]
        if len(parts) > 3: a.max_lim = parts[3]
        if len(parts) > 4: a.ustep      = _v(parts[4])
        if len(parts) > 5: a.ustep_goto = _v(parts[5])
        if len(parts) > 6: a.ihold      = _v(parts[6])
        if len(parts) > 7: a.irun       = _v(parts[7])
        if len(parts) > 8: a.igoto      = _v(parts[8])
        has_cur = a.irun not in ("OFF","0")
        has_us  = a.ustep != "OFF"
        a.driver = 2 if (has_cur and has_us) else (1 if has_us else 3)
        if a.driver == 3 and len(parts) > 4:
            a.p = _v(parts[4]); a.i = _v(parts[5]) if len(parts)>5 else "0"
            a.d = _v(parts[6]) if len(parts)>6 else "0"
            a.pgoto = _v(parts[7]) if len(parts)>7 else "0"
            a.igoto_pid = _v(parts[8]) if len(parts)>8 else "0"
            a.dgoto = _v(parts[9]) if len(parts)>9 else "0"
    except: pass
    return a

DRIVER_NAMES = {1:"Standard step/dir", 2:"TMC SPI/UART", 3:"Servo / Legacy"}
MT_NAMES = {"1":"GEM","2":"Fork","3":"AltAzm","4":"ALTAZM_UNEQ","5":"EQ_Platform","6":"Portable"}
MT_CODES = {"GEM":"1","Fork":"2","AltAzm":"3","ALTAZM_UNEQ":"4","EQ_Platform":"5","Portable":"6"}

# ──────────────────────────────────────────────────────────────────────
#  ГЛАВНАЯ ОЧЕРЕДЬ КОМАНД
# ──────────────────────────────────────────────────────────────────────
TAG_CMD = {
    "RA":       ":GR#",
    "DEC":      ":GD#",
    "ALT":      ":GA#",
    "AZ":       ":GZ#",
    "LST":      ":GS#",
    "LTIME":    ":GL#",
    "DATE":     ":GC#",
    "STATUS":   ":GW#",
    "PIER":     ":Gm#",
    "FW_PROD":  ":GVP#",
    "FW_VER":   ":GVN#",
    "FW_DATE":  ":GVD#",
    "LAT_SITE": ":Gt#",
    "LON_SITE": ":Gg#",
    "UTC_SITE": ":GG#",
}

def _valid(tag: str, v: str) -> bool:
    v = v.strip()
    if tag == "RA":       return bool(re.match(r"^\d{2}:\d{2}:\d{2}$", v))
    if tag == "DEC":      return bool(re.match(r"^[+\-]\d{2,3}[*°]\d{2}[:']\d{2}", v))
    if tag == "ALT":      return bool(re.match(r"^[+\-]\d{2,3}[*°]\d{2}", v))
    if tag == "AZ":       return bool(re.match(r"^\d{3}[*°]\d{2}", v))
    if tag == "LST":      return bool(re.match(r"^\d{2}:\d{2}:\d{2}$", v))
    if tag == "LTIME":    return bool(re.match(r"^\d{1,2}:\d{2}:\d{2}", v))
    if tag == "DATE":     return bool(re.match(r"^\d{2}/\d{2}/\d{2}$", v))
    if tag == "STATUS":   return len(v) >= 3 and not re.search(r"[^A-Za-z0-9]", v)
    if tag == "PIER":     return len(v) == 1 and v in "EWNn"
    if tag == "FW_PROD":  return len(v) >= 4 and not v[0].isdigit()
    if tag == "FW_VER":   return bool(re.match(r"^\d+\.\d+", v))
    if tag == "FW_DATE":  return bool(re.match(r"^\d{2}/\d{2}/\d{4}|^[A-Za-z]{3}\s+\d", v))
    if tag == "LAT_SITE": return bool(re.match(r"^[+\-]\d{1,3}[*°]\d{2}", v))
    if tag == "LON_SITE": return bool(re.match(r"^[+\-]?\d{1,3}[*°]\d{2}", v))
    if tag == "UTC_SITE":
        return bool(re.match(r"^[+\-]?\d{1,3}([.:]\d{1,2})?$", v)) and 1 <= len(v) <= 9
    if tag == "GX_EM":    return bool(re.match(r"^\d{1,2}$", v))
    if tag == "GX_E7":    return bool(re.match(r"^\d+$", v))
    if tag in ("GX_A1","GX_A2","GX_A3"):
        pts = v.split(",")
        return len(pts) >= 3 and bool(re.match(r"^-?\d+(\.\d+)?$", pts[0].strip()))
    return True


# ──────────────────────────────────────────────────────────────────────
#  ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ: форматирование угла DMS для LX200
# ──────────────────────────────────────────────────────────────────────
def _dms_cmd(val: Optional[float], deg_digits: int, signed: bool = True) -> Optional[str]:
    """Градусы → параметр LX200: «sDD*MM:SS» либо «DDD*MM:SS».

    Разделитель секунд именно «:»: апостроф прошивка в режиме высокой
    точности не принимает и молча отбрасывает секунды (Astro.ino,
    dmsToDouble).  Число цифр градусов задано командой: :Sd/:Sa/:St
    ждут знак и две цифры, :Sz/:Sg — три.
    """
    if val is None:
        return None
    neg = val < 0
    tot = int(round(abs(val) * 3600.0))
    d, rem = divmod(tot, 3600)
    m, sec = divmod(rem, 60)
    if d >= 10 ** deg_digits:
        return None
    head = ("-" if neg else "+") if signed else ""
    return f"{head}{d:0{deg_digits}d}*{m:02d}:{sec:02d}"


def _hms_cmd(val: Optional[float]) -> Optional[str]:
    """Часы → «ЧЧ:ММ:СС» для :Sr#."""
    if val is None:
        return None
    tot = int(round(val % 24.0 * 3600.0))
    h, rem = divmod(tot, 3600)
    m, sec = divmod(rem, 60)
    return f"{h % 24:02d}:{m:02d}:{sec:02d}"


def _parse_tz(s) -> Optional[float]:
    """«+3», «-3:30», «5.75» → часы. None если не разобрать."""
    if s is None:
        return None
    t = str(s).strip().replace(",", ".")
    if not t:
        return None
    neg = t.startswith("-")
    t = t.lstrip("+-").strip()
    try:
        if ":" in t:
            h, m = t.split(":", 1)
            v = float(int(h)) + float(int(m)) / 60.0
        else:
            v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _utc_lx200(tz: float) -> Tuple[str, float]:
    """Часовой пояс (человеческий: MSK = +3) → параметр :SG# и то значение,
    которое реально будет записано.

    OnStep хранит «часы, добавляемые к местному времени до UTC», то есть
    знак обратный, и принимает только целые часы плюс :30 / :45.
    """
    v = -float(tz)                      # соглашение LX200
    neg = v < 0
    a = abs(v)
    h = int(a)
    best = min(((h, 0.0, ""), (h, 0.5, ":30"), (h, 0.75, ":45"), (h + 1, 0.0, "")),
               key=lambda c: abs(c[0] + c[1] - a))
    hh, fr, tail = best
    eff = (hh + fr) * (-1.0 if neg else 1.0)
    return f"{'-' if neg else '+'}{hh:d}{tail}", -eff + 0.0


# ──────────────────────────────────────────────────────────────────────
#  ESP32 FLASHER
# ──────────────────────────────────────────────────────────────────────
class ESP32Flasher:
    PROG_RE = re.compile(r"\((\d{1,3})\s*%\)")

    def __init__(self, port: str, baud: int = 921600,
                 chip: str = "esp32",
                 flash_mode: str = "qio",
                 flash_freq: str = "80m",
                 flash_size: str = "detect",
                 log_cb: Callable = None,
                 progress_cb: Callable = None):
        self.port = port
        self.baud = baud
        self.chip = chip
        self.flash_mode = flash_mode
        self.flash_freq = flash_freq
        self.flash_size = flash_size
        self.log = log_cb or (lambda *a, **k: None)
        self.progress = progress_cb or (lambda *a, **k: None)
        self._proc: Optional[subprocess.Popen] = None

    @staticmethod
    def check_esptool() -> Optional[str]:
        try:
            r = subprocess.run(
                [sys.executable, "-u", "-m", "esptool", "version"],
                capture_output=True, text=True, timeout=10,
                creationflags=ESP32Flasher._noconsole_flags(),
            )
            out = (r.stdout or "") + (r.stderr or "")
            m = re.search(r"esptool(?:\.py)?\s+v([\d.]+)", out, re.I)
            if m: return m.group(1)
            for ln in out.splitlines():
                ln = ln.strip()
                if ln: return ln
            return None
        except Exception:
            return None

    @staticmethod
    def _noconsole_flags() -> int:
        if sys.platform == "win32":
            return 0x08000000
        return 0

    def detect_chip(self) -> Optional[str]:
        try:
            cmd = [sys.executable, "-u", "-m", "esptool",
                   "--port", self.port, "--baud", str(self.baud), "chip_id"]
            self.log(f"→ {' '.join(cmd[2:])}")
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30,
                               creationflags=self._noconsole_flags())
            out = (r.stdout or "") + (r.stderr or "")
            for ln in out.splitlines():
                if ln.strip(): self.log(ln.rstrip())
            m = re.search(r"Chip is\s+([^\r\n]+)", out)
            if m: return m.group(1).strip()
            m = re.search(r"Detecting chip type\.\.\.\s*([A-Za-z0-9\-]+)", out)
            if m: return m.group(1).strip()
            return None
        except Exception as e:
            self.log(f"⚠ chip_id ошибка: {e}")
            return None

    def flash_file(self, filepath: str, start_addr: int = 0x10000, erase_all: bool = False):
        if not os.path.isfile(filepath):
            raise RuntimeError(f"Файл не найден: {filepath}")
        cmd = [sys.executable, "-u", "-m", "esptool",
               "--chip", self.chip, "--port", self.port, "--baud", str(self.baud),
               "write_flash",
               "--flash_mode", self.flash_mode,
               "--flash_freq", self.flash_freq,
               "--flash_size", self.flash_size]
        if erase_all:
            cmd.append("--erase-all")
        cmd += [f"0x{start_addr:X}", filepath]
        self.log(f"→ Запуск esptool: {' '.join(cmd[2:])}")
        self._proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, encoding="utf-8", errors="replace",
            creationflags=self._noconsole_flags(),
        )
        last_pct = -1
        try:
            for raw_line in self._proc.stdout:
                line = raw_line.rstrip()
                if not line: continue
                line = re.sub(r"\x1b\[[0-9;]*m", "", line)
                self.log(line)
                m = self.PROG_RE.search(line)
                if m:
                    pct = int(m.group(1))
                    if pct != last_pct:
                        last_pct = pct
                        self.progress(pct)
        finally:
            ret = self._proc.wait()
            self._proc = None
        if ret != 0:
            raise RuntimeError(f"esptool завершился с кодом {ret}")
        self.progress(100)

    def cancel(self):
        if self._proc and self._proc.poll() is None:
            try: self._proc.terminate()
            except: pass


# ══════════════════════════════════════════════════════════════════════
#  АСТРОНОМИЯ: разбор координат, преобразования, каталог
# ══════════════════════════════════════════════════════════════════════
def _sex(s) -> Optional[float]:
    """
    «12:34:56» → 12.5822 (часы)
    «+45°30'12"» / «+45*30:12» → 45.5033 (градусы)
    «---», «±--°--'» → None
    """
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    nums = re.findall(r"\d+(?:\.\d+)?", s)
    if not nums:
        return None
    neg = s.lstrip().startswith("-")
    v = float(nums[0])
    if len(nums) > 1: v += float(nums[1]) / 60.0
    if len(nums) > 2: v += float(nums[2]) / 3600.0
    return -v if neg else v


def fmt_h(hours: Optional[float]) -> str:
    """Часы → «ЧЧ:ММ:СС»."""
    if hours is None: return "--:--:--"
    h = hours % 24.0
    tot = int(round(h * 3600))
    return f"{(tot//3600)%24:02d}:{(tot//60)%60:02d}:{tot%60:02d}"


def fmt_d(deg: Optional[float], width: int = 2) -> str:
    """Градусы → «+ДД°ММ'СС"»."""
    if deg is None: return "---°--'--\""
    sign = "-" if deg < 0 else "+"
    a = abs(deg)
    tot = int(round(a * 3600))
    d, m, s = tot // 3600, (tot // 60) % 60, tot % 60
    return f"{sign}{d:0{width}d}°{m:02d}'{s:02d}\""


def _julian_day(dt: datetime.datetime) -> float:
    y, m = dt.year, dt.month
    day = dt.day + (dt.hour + dt.minute / 60.0 +
                    (dt.second + dt.microsecond / 1e6) / 3600.0) / 24.0
    if m <= 2:
        y -= 1; m += 12
    a = y // 100
    b = 2 - a + a // 4
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + day + b - 1524.5


def gmst_hours(dt_utc: datetime.datetime) -> float:
    """Гринвичское звёздное время, часы."""
    d = _julian_day(dt_utc) - 2451545.0
    t = d / 36525.0
    g = 280.46061837 + 360.98564736629 * d + 0.000387933 * t * t - (t ** 3) / 38710000.0
    return (g % 360.0) / 15.0


def lst_hours(dt_utc: datetime.datetime, lon_east_deg: float) -> float:
    """Местное звёздное время, часы (долгота: восток положительный)."""
    return (gmst_hours(dt_utc) + lon_east_deg / 15.0) % 24.0


def radec_to_altaz(ra_h: float, dec_deg: float, lst_h: float, lat_deg: float):
    """RA/Dec → Alt/Az (азимут от севера к востоку)."""
    ha = math.radians((lst_h - ra_h) * 15.0)
    dec = math.radians(dec_deg); lat = math.radians(lat_deg)
    sd, cd = math.sin(dec), math.cos(dec)
    sl, cl = math.sin(lat), math.cos(lat)
    ch, sh = math.cos(ha), math.sin(ha)
    up = max(-1.0, min(1.0, sd * sl + cd * cl * ch))
    alt = math.degrees(math.asin(up))
    north = sd * cl - cd * ch * sl
    east = -cd * sh
    az = math.degrees(math.atan2(east, north)) % 360.0
    return alt, az


def altaz_to_radec(alt_deg: float, az_deg: float, lst_h: float, lat_deg: float):
    """Alt/Az → RA/Dec."""
    alt = math.radians(alt_deg); az = math.radians(az_deg); lat = math.radians(lat_deg)
    up = math.sin(alt)
    north = math.cos(alt) * math.cos(az)
    east = math.cos(alt) * math.sin(az)
    z = max(-1.0, min(1.0, up * math.sin(lat) + north * math.cos(lat)))
    dec = math.degrees(math.asin(z))
    x = up * math.cos(lat) - north * math.sin(lat)
    y = -east
    ha = math.degrees(math.atan2(y, x)) / 15.0
    return (lst_h - ha) % 24.0, dec


def sun_radec(dt_utc: datetime.datetime):
    """Положение Солнца (точность ~0.01°) → RA(ч), Dec(°)."""
    d = _julian_day(dt_utc) - 2451545.0
    L = math.radians((280.460 + 0.9856474 * d) % 360.0)
    g = math.radians((357.528 + 0.9856003 * d) % 360.0)
    lam = L + math.radians(1.915) * math.sin(g) + math.radians(0.020) * math.sin(2 * g)
    eps = math.radians(23.439 - 0.0000004 * d)
    ra = (math.degrees(math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))) % 360.0) / 15.0
    dec = math.degrees(math.asin(math.sin(eps) * math.sin(lam)))
    return ra, dec


def moon_radec(dt_utc: datetime.datetime):
    """Положение Луны (упрощённо, точность ~0.3°) → RA(ч), Dec(°)."""
    d = _julian_day(dt_utc) - 2451545.0
    L = math.radians((218.316 + 13.176396 * d) % 360.0)
    M = math.radians((134.963 + 13.064993 * d) % 360.0)
    F = math.radians((93.272 + 13.229350 * d) % 360.0)
    lam = L + math.radians(6.289) * math.sin(M)
    beta = math.radians(5.128) * math.sin(F)
    eps = math.radians(23.439 - 0.0000004 * d)
    cb = math.cos(beta); sb = math.sin(beta)
    x = cb * math.cos(lam)
    y = math.cos(eps) * cb * math.sin(lam) - math.sin(eps) * sb
    z = math.sin(eps) * cb * math.sin(lam) + math.cos(eps) * sb
    ra = (math.degrees(math.atan2(y, x)) % 360.0) / 15.0
    dec = math.degrees(math.asin(max(-1.0, min(1.0, z))))
    return ra, dec


# ── векторы для 3D-сферы (X=восток, Y=север, Z=зенит) ─────────────────
def _vec3(alt_deg: float, az_deg: float):
    a = math.radians(alt_deg); z = math.radians(az_deg)
    ca = math.cos(a)
    return (ca * math.sin(z), ca * math.cos(z), math.sin(a))

def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])

def _len3(v):
    return math.sqrt(v[0]*v[0] + v[1]*v[1] + v[2]*v[2])

def _unit(v):
    n = _len3(v) or 1.0
    return (v[0]/n, v[1]/n, v[2]/n)


# ── каталог звёзд: (имя, RA ч, Dec °, зв. величина); ~1105 шт. до 4.5ᵐ ──
STARS: List[Tuple[str, float, float, float]] = [
    ("Сириус", 6.7525, -16.7161, -1.44),
    ("Канопус", 6.3992, -52.6957, -0.62),
    ("Арктур", 14.2610, +19.1824, -0.05),
    ("Ригиль Кентаурус", 14.6601, -60.8340, -0.01),
    ("Вега", 18.6156, +38.7837, 0.03),
    ("Капелла", 5.2782, +45.9980, 0.08),
    ("Ригель", 5.2423, -8.2016, 0.18),
    ("Процион", 7.6550, +5.2250, 0.40),
    ("Ахернар", 1.6286, -57.2368, 0.45),
    ("Бетельгейзе", 5.9195, +7.4071, 0.45),
    ("Хадар", 14.0637, -60.3730, 0.61),
    ("Альтаир", 19.8464, +8.8683, 0.76),
    ("Акрукс", 12.4433, -63.0991, 0.77),
    ("Альдебаран", 4.5987, +16.5093, 0.87),
    ("Спика", 13.4199, -11.1613, 0.98),
    ("Антарес", 16.4901, -26.4320, 1.06),
    ("Поллукс", 7.7553, +28.0262, 1.16),
    ("Фомальгаут", 22.9608, -29.6222, 1.17),
    ("Мимоза", 12.7954, -59.6888, 1.25),
    ("Денеб", 20.6905, +45.2803, 1.25),
    ("Толиман", 14.6597, -60.8372, 1.35),
    ("Регул", 10.1395, +11.9672, 1.36),
    ("Адара", 6.9771, -28.9721, 1.50),
    ("Кастор", 7.5766, +31.8883, 1.58),
    ("Гакрукс", 12.5194, -57.1132, 1.59),
    ("Шаула", 17.5601, -37.1038, 1.62),
    ("Беллатрикс", 5.4189, +6.3497, 1.64),
    ("Эльнатх", 5.4382, +28.6075, 1.65),
    ("Миаплацид", 9.2200, -69.7172, 1.67),
    ("Альнилам", 5.6036, -1.2019, 1.69),
    ("Альнаир", 22.1372, -46.9610, 1.73),
    ("Альнитак", 5.6793, -1.9426, 1.74),
    ("Регор", 8.1589, -47.3366, 1.75),
    ("Алиот", 12.9005, +55.9598, 1.76),
    ("Мирфак", 3.4054, +49.8612, 1.79),
    ("Каус Аустралис", 18.4029, -34.3846, 1.79),
    ("Дубхе", 11.0621, +61.7510, 1.81),
    ("Везен", 7.1399, -26.3932, 1.83),
    ("Алькаид", 13.7923, +49.3133, 1.85),
    ("Авиор", 8.3752, -59.5095, 1.86),
    ("Саргас", 17.6220, -42.9978, 1.86),
    ("Менкалинан", 5.9921, +44.9474, 1.90),
    ("Атрия", 16.8111, -69.0277, 1.91),
    ("Альхена", 6.6285, +16.3993, 1.93),
    ("Альзефина", 8.7451, -54.7088, 1.93),
    ("Павлин", 20.4275, -56.7351, 1.94),
    ("Полярная", 2.5303, +89.2641, 1.97),
    ("Мирзам", 6.3783, -17.9559, 1.98),
    ("Альфард", 9.4598, -8.6586, 1.99),
    ("Гамаль", 2.1196, +23.4624, 2.01),
    ("Альгиеба", 10.3329, +19.8415, 2.01),
    ("Дифда", 0.7265, -17.9866, 2.04),
    ("Нунки", 18.9211, -26.2967, 2.05),
    ("Менкент", 14.1114, -36.3700, 2.06),
    ("Альферац", 0.1398, +29.0904, 2.07),
    ("Мирах", 1.1622, +35.6206, 2.07),
    ("Сайф", 5.7959, -9.6696, 2.07),
    ("Кохаб", 14.8451, +74.1555, 2.07),
    ("Тиаки", 22.7111, -46.8846, 2.07),
    ("Рас Альхаг", 17.5822, +12.5600, 2.08),
    ("Алголь", 3.1361, +40.9556, 2.09),
    ("Альмах", 2.0650, +42.3297, 2.10),
    ("Денебола", 11.8177, +14.5721, 2.14),
    ("Нави", 0.9451, +60.7167, 2.15),
    ("Мухлифайн", 12.6920, -48.9599, 2.20),
    ("Наос", 8.0597, -40.0031, 2.21),
    ("Аспидиске", 9.2848, -59.2752, 2.21),
    ("Альфекка", 15.5781, +26.7147, 2.22),
    ("Сухаиль", 9.1333, -43.4326, 2.23),
    ("Мицар", 13.3988, +54.9254, 2.23),
    ("Садр", 20.3705, +40.2567, 2.23),
    ("Шедар", 0.6751, +56.5373, 2.24),
    ("Эльтанин", 17.9434, +51.4889, 2.24),
    ("Минтака", 5.5334, -0.2991, 2.25),
    ("Каф", 0.1530, +59.1498, 2.28),
    ("ε Центавра", 13.6648, -53.4664, 2.29),
    ("Джубба", 16.0056, -22.6217, 2.29),
    ("Лараваг", 16.8361, -34.2932, 2.29),
    ("α Волка", 14.6988, -47.3882, 2.30),
    ("η Центавра", 14.5918, -42.1578, 2.33),
    ("Мерак", 11.0307, +56.3824, 2.34),
    ("Изар", 14.7498, +27.0742, 2.35),
    ("Эниф", 21.7364, +9.8750, 2.38),
    ("Мула", 17.7081, -39.0300, 2.39),
    ("Анкаа", 0.4381, -42.3060, 2.40),
    ("Фекда", 11.8972, +53.6948, 2.41),
    ("Сабик", 17.1730, -15.7249, 2.43),
    ("Шеат", 23.0629, +28.0828, 2.44),
    ("Алудра", 7.4016, -29.3031, 2.45),
    ("Альдерамин", 21.3097, +62.5856, 2.45),
    ("Маркеб", 9.3686, -55.0107, 2.47),
    ("Альджанах", 20.7702, +33.9703, 2.48),
    ("Маркаб", 23.0793, +15.2053, 2.49),
    ("Менкар", 3.0380, +4.0897, 2.54),
    ("Саик", 16.6193, -10.5671, 2.54),
    ("ζ Центавра", 13.9257, -47.2884, 2.55),
    ("Зосма", 11.2351, +20.5237, 2.56),
    ("Акраб", 16.0906, -19.8055, 2.56),
    ("Арнеб", 5.5455, -17.8223, 2.58),
    ("δ Центавра", 12.1393, -50.7224, 2.58),
    ("Гиенах", 12.2634, -17.5419, 2.58),
    ("Асцелла", 19.0435, -29.8801, 2.60),
    ("Зубен эль Шемали", 15.2834, -9.3829, 2.61),
    ("Унукалхаи", 15.7378, +6.4256, 2.63),
    ("Шератан", 1.9107, +20.8080, 2.64),
    ("Факт", 5.6608, -34.0741, 2.65),
    ("Махазим", 5.9954, +37.2126, 2.65),
    ("Крац", 12.5731, -23.3968, 2.65),
    ("Рукбах", 1.4303, +60.2353, 2.66),
    ("Муфрид", 13.9114, +18.3977, 2.68),
    ("β Волка", 14.9755, -43.1340, 2.68),
    ("Хассале", 4.9499, +33.1661, 2.69),
    ("μ Парусов", 10.7795, -49.4203, 2.69),
    ("α Мухи", 12.6197, -69.1356, 2.69),
    ("Лесат", 17.5127, -37.2958, 2.70),
    ("π Кормы", 7.2857, -37.0975, 2.71),
    ("Каус Медиа", 18.3499, -29.8281, 2.72),
    ("Таразед", 19.7710, +10.6133, 2.72),
    ("Йед Приор", 16.2391, -3.6943, 2.73),
    ("Афебын", 16.3999, +61.5142, 2.73),
    ("θ Киля", 10.7159, -64.3945, 2.74),
    ("Поррима", 12.6943, -1.4494, 2.74),
    ("Хатыса", 5.5906, -5.9099, 2.75),
    ("ι Центавра", 13.3433, -36.7123, 2.75),
    ("Зубен Эльгенуби", 14.8480, -16.0418, 2.75),
    ("Кебалраи", 17.7245, +4.5673, 2.76),
    ("Курса", 5.1308, -5.0864, 2.78),
    ("Корнефорос", 16.5037, +21.4896, 2.78),
    ("Рас Альгети", 17.2441, +14.3903, 2.78),
    ("Имай", 12.2524, -58.7489, 2.79),
    ("Растабан", 17.5072, +52.3014, 2.79),
    ("γ Волка", 15.5857, -41.1668, 2.80),
    ("Нихаль", 5.4708, -20.7594, 2.81),
    ("ζ Геркулеса", 16.6881, +31.6027, 2.81),
    ("β Южной Гидры", 0.4292, -77.2542, 2.82),
    ("Пайкаухалэ", 16.5980, -28.2160, 2.82),
    ("Каус Бореалис", 18.4662, -25.4217, 2.82),
    ("Альгениб", 0.2206, +15.1836, 2.83),
    ("Турейс", 8.1257, -24.3043, 2.83),
    ("β Южного Треугольника", 15.9190, -63.4307, 2.83),
    ("Атик", 3.9022, +31.8836, 2.84),
    ("β Жертвенника", 17.4217, -55.5299, 2.84),
    ("α Жертвенника", 17.5307, -49.8761, 2.84),
    ("Альциона", 3.7914, +24.1051, 2.85),
    ("Виндемиатрикс", 13.0363, +10.9592, 2.85),
    ("Денеб Альгеди", 21.7840, -16.1273, 2.85),
    ("α Южной Гидры", 1.9795, -61.5699, 2.86),
    ("Фаварис", 19.7496, +45.1308, 2.86),
    ("Тейят", 6.3827, +22.5136, 2.87),
    ("γ Южного Треугольника", 15.3152, -68.6795, 2.87),
    ("α Тукана", 22.3084, -60.2596, 2.87),
    ("Акамар", 2.9710, -40.3047, 2.88),
    ("Альбалдах", 19.1627, -21.0236, 2.88),
    ("Гомейса", 7.4525, +8.2893, 2.89),
    ("Кор Кароли", 12.9338, +38.3184, 2.89),
    ("Фанг", 15.9809, -26.1141, 2.89),
    ("ε Персея", 3.9642, +40.0102, 2.90),
    ("Альният", 16.3531, -25.5928, 2.90),
    ("Садалсууд", 21.5260, -5.5712, 2.90),
    ("γ Персея", 3.0799, +53.5064, 2.91),
    ("υ Киля", 9.7850, -65.0720, 2.92),
    ("Матар", 22.7167, +30.2212, 2.93),
    ("τ Кормы", 6.8323, -50.6146, 2.94),
    ("Альгораб", 12.4977, -16.5154, 2.94),
    ("Садалмелик", 22.0964, -0.3199, 2.95),
    ("Заурак", 3.9672, -13.5085, 2.97),
    ("Тиангвен", 5.6274, +21.1425, 2.97),
    ("Альгенуби", 9.7642, +23.7743, 2.97),
    ("Альнасл", 18.0968, -30.4241, 2.98),
    ("γ Гидры", 13.3154, -23.1715, 2.99),
    ("Гиртаб", 17.7931, -40.1270, 2.99),
    ("Окаб", 19.0902, +13.8635, 2.99),
    ("Мизан", 2.1591, +34.9873, 3.00),
    ("ψ Большой Медведицы", 11.1611, +44.4985, 3.00),
    ("Феркад", 15.3455, +71.8340, 3.00),
    ("Ксамидимура", 16.8645, -38.0474, 3.00),
    ("Альданаб", 21.8988, -37.3649, 3.00),
    ("δ Персея", 3.7154, +47.7876, 3.01),
    ("Фуруд", 6.3386, -30.0634, 3.02),
    ("Аль Зара", 7.0504, -23.8333, 3.02),
    ("Минкар", 12.1687, -22.6198, 3.02),
    ("Алмааз", 5.0328, +43.8233, 3.03),
    ("β Мухи", 12.7713, -68.1081, 3.04),
    ("Сегинус", 14.5346, +38.3083, 3.04),
    ("Альбирео", 19.5120, +27.9597, 3.05),
    ("Дабих", 20.3502, -14.7814, 3.05),
    ("Мебсута", 6.7322, +25.1311, 3.06),
    ("Танийа Аустралис", 10.3722, +41.4995, 3.06),
    ("Альтаис", 19.2093, +67.6615, 3.07),
    ("Гамальварид", 18.2938, -36.7617, 3.10),
    ("ζ Гидры", 8.9232, +5.9456, 3.11),
    ("ν Гидры", 10.8271, -16.1936, 3.11),
    ("λ Центавра", 11.5964, -63.0198, 3.11),
    ("Перс", 20.6261, -47.2915, 3.11),
    ("Вазн", 5.8493, -35.7683, 3.12),
    ("Талита", 8.9868, +48.0418, 3.12),
    ("ζ Жертвенника", 16.9770, -55.9901, 3.12),
    ("Сарин", 17.2505, +24.8392, 3.12),
    ("κ Центавра", 14.9860, -42.1042, 3.13),
    ("α Рыси", 9.3509, +34.3926, 3.14),
    ("N Парусов", 9.5204, -57.0344, 3.16),
    ("π Геркулеса", 17.2508, +36.8092, 3.16),
    ("ν Кормы", 6.6294, -43.1959, 3.17),
    ("θ Большой Медведицы", 9.5476, +51.6773, 3.17),
    ("Алдиба", 17.1464, +65.7147, 3.17),
    ("Намальсадира", 18.7609, -26.9908, 3.17),
    ("Геди", 5.1086, +41.2345, 3.18),
    ("α Циркуля", 14.7084, -64.9751, 3.18),
    ("Табит", 4.8307, +6.9613, 3.19),
    ("ε Зайца", 5.0910, -22.3710, 3.19),
    ("κ Змееносца", 16.9611, +9.3750, 3.19),
    ("Файю", 17.8310, -37.0433, 3.19),
    ("ζ Лебедя", 21.2156, +30.2269, 3.21),
    ("Эррай", 23.6558, +77.6323, 3.21),
    ("δ Волка", 15.3562, -40.6475, 3.22),
    ("Йед Постериор", 16.3054, -4.6925, 3.23),
    ("η Змеи", 18.3552, -2.8988, 3.23),
    ("Альфирк", 21.4777, +70.5607, 3.23),
    ("α Живописца", 6.8032, -61.9414, 3.24),
    ("θ Орла", 20.1884, -0.8215, 3.24),
    ("σ Кормы", 7.4872, -43.3014, 3.25),
    ("π Гидры", 14.1062, -26.6824, 3.25),
    ("Брачиум", 15.0678, -25.2820, 3.25),
    ("Сулафат", 18.9824, +32.6896, 3.25),
    ("γ Южной Гидры", 3.7873, -74.2390, 3.26),
    ("δ Андромеды", 0.6555, +30.8610, 3.27),
    ("Гарафса", 17.3668, -24.9995, 3.27),
    ("Скат", 22.9108, -15.8208, 3.27),
    ("μ Зайца", 5.2155, -16.2055, 3.29),
    ("ω Киля", 10.2289, -70.0379, 3.29),
    ("Эдасих", 15.4155, +58.9661, 3.29),
    ("α Золотой Рыбы", 4.5666, -55.0450, 3.30),
    ("p Киля", 10.5337, -61.6853, 3.30),
    ("Пропус", 6.2480, +22.5068, 3.31),
    ("γ Жертвенника", 17.4232, -56.3777, 3.31),
    ("β Феникса", 1.1014, -46.7184, 3.32),
    ("Горгонеа Терция", 3.0863, +38.8403, 3.32),
    ("Мегрец", 12.2571, +57.0326, 3.32),
    ("η Скорпиона", 17.2026, -43.2392, 3.32),
    ("ν Змееносца", 17.9838, -9.7736, 3.32),
    ("τ Стрельца", 19.1157, -27.6704, 3.32),
    ("α Сетки", 4.2404, -62.4739, 3.33),
    ("θ Льва", 11.2373, +15.4296, 3.33),
    ("Азмиди", 7.8216, -24.8598, 3.34),
    ("Сегин", 1.9066, +63.6701, 3.35),
    ("Саиф аль Джаббар", 5.4079, -2.3971, 3.35),
    ("Альзирр", 6.7548, +12.8956, 3.35),
    ("Мусцида", 8.5044, +60.7182, 3.35),
    ("Альмизан", 19.4250, +3.1148, 3.36),
    ("ε Волка", 15.3780, -44.6896, 3.37),
    ("Ашлеша", 8.7796, +6.4188, 3.38),
    ("Хеза", 13.5782, -0.5958, 3.38),
    ("Меисса", 5.5856, +9.9342, 3.39),
    ("q Киля", 10.2847, -61.3323, 3.39),
    ("Минелаува", 12.9267, +3.3975, 3.39),
    ("ζ Цефея", 22.1809, +58.2013, 3.39),
    ("Чамукуй", 4.4777, +15.8709, 3.40),
    ("γ Феникса", 1.4728, -43.3182, 3.41),
    ("λ Тельца", 4.0113, +12.4903, 3.41),
    ("ν Центавра", 13.8251, -41.6877, 3.41),
    ("ζ Волка", 15.2047, -52.0992, 3.41),
    ("Кабальфирд", 20.7548, +61.8388, 3.41),
    ("Хомам", 22.6910, +10.8314, 3.41),
    ("Моталлах", 1.8847, +29.5788, 3.42),
    ("η Волка", 16.0020, -38.3967, 3.42),
    ("μ Геркулеса", 17.7743, +27.7207, 3.42),
    ("β Павлина", 20.7493, -66.2032, 3.42),
    ("a Киля", 9.1828, -58.9669, 3.43),
    ("Адхафера", 10.2782, +23.4173, 3.43),
    ("Альталимайн Приор", 19.1041, -4.8826, 3.43),
    ("Танийа Бореалис", 10.2849, +42.9144, 3.45),
    ("Ахирд", 0.8184, +57.8152, 3.46),
    ("Дхенеб", 1.1432, -10.1823, 3.46),
    ("χ Киля", 7.9463, -52.9824, 3.46),
    ("Тхиба", 15.2584, +33.3148, 3.46),
    ("Каффалджима", 2.7217, +3.2358, 3.47),
    ("μ Центавра", 13.8269, -42.4737, 3.47),
    ("Аль Джабхах", 10.1222, +16.7627, 3.48),
    ("η Геркулеса", 16.7149, +38.9223, 3.48),
    ("τ Кита", 1.7345, -15.9375, 3.49),
    ("Унургуните", 7.0287, -27.9348, 3.49),
    ("Алула Бореалис", 11.3080, +33.0943, 3.49),
    ("Неккар", 15.0324, +40.3906, 3.49),
    ("α Телескопа", 18.4496, -45.9685, 3.49),
    ("ε Журавля", 22.8092, -51.3169, 3.49),
    ("κ Большого Пса", 6.8307, -32.5085, 3.50),
    ("Васат", 7.3354, +21.9823, 3.50),
    ("ι Цефея", 22.8280, +66.2004, 3.50),
    ("γ Стрелы", 19.9793, +19.4921, 3.51),
    ("Садалбари", 22.8334, +24.6016, 3.51),
    ("Рана", 3.7208, -9.7634, 3.52),
    ("Субра", 9.6858, +9.8923, 3.52),
    ("φ Парусов", 9.9477, -54.5678, 3.52),
    ("Шелиак", 18.8347, +33.3627, 3.52),
    ("ξ2 Стрельца", 18.9622, -21.1067, 3.52),
    ("Бихам", 22.1700, +6.1979, 3.52),
    ("Аин", 4.4769, +19.1804, 3.53),
    ("Тарф", 8.2753, +9.1855, 3.53),
    ("ξ Гидры", 11.5500, -31.8576, 3.54),
    ("μ Змеи", 15.8270, -3.4302, 3.54),
    ("ξ Змеи", 17.6264, -15.3986, 3.54),
    ("Беемин", 4.2982, -33.7983, 3.55),
    ("ζ Зайца", 5.7826, -14.8220, 3.55),
    ("ι Волка", 14.3234, -46.0581, 3.55),
    ("Алахакан", 18.3509, +72.7328, 3.55),
    ("δ Павлина", 20.1454, -66.1821, 3.55),
    ("Денеб Кайтос Шемали", 0.3238, -8.8239, 3.56),
    ("φ Эридана", 2.2752, -51.5122, 3.56),
    ("δ Чаши", 11.3223, -14.7785, 3.56),
    ("Пипирима", 16.8723, -38.0175, 3.56),
    ("κ Близнецов", 7.7408, +24.3980, 3.57),
    ("Алькафра", 9.0604, +47.1565, 3.57),
    ("ρ Волопаса", 14.5305, +30.3714, 3.57),
    ("φ1 Волка", 15.3634, -36.2614, 3.57),
    ("λ Близнецов", 7.3015, +16.5404, 3.58),
    ("Альгеди", 20.3009, -12.5449, 3.58),
    ("Нембус", 1.6332, +48.6282, 3.59),
    ("τ Ориона", 5.2934, -6.8444, 3.59),
    ("Курси аль Джаббар", 5.7411, -22.4484, 3.59),
    ("Завийява", 11.8449, +1.7647, 3.59),
    ("Гинан", 12.3560, -60.4011, 3.59),
    ("Аль Наймат", 1.4004, -8.1833, 3.60),
    ("θ Близнецов", 6.8798, +33.9613, 3.60),
    ("ο Парусов", 8.6716, -52.9219, 3.60),
    ("ψ Парусов", 9.5117, -40.4668, 3.60),
    ("υ Весов", 15.6171, -28.1351, 3.60),
    ("δ Жертвенника", 17.5183, -60.6838, 3.60),
    ("Бхарани", 2.8331, +27.2605, 3.61),
    ("ο Тельца", 3.4136, +9.0289, 3.61),
    ("λ Гидры", 10.1765, -12.3541, 3.61),
    ("δ Мухи", 13.0379, -71.5489, 3.61),
    ("η Павлина", 17.7622, -64.7239, 3.61),
    ("Альферг", 1.5247, +15.3458, 3.62),
    ("Атлас", 3.8194, +24.0534, 3.62),
    ("c Кормы", 7.7542, -37.9686, 3.62),
    ("ζ2 Скорпиона", 16.9097, -42.3613, 3.62),
    ("ο Андромеды", 23.0320, +42.3260, 3.62),
    ("λ Мухи", 11.7601, -66.7288, 3.63),
    ("Ротанев", 20.6258, +14.5951, 3.64),
    ("Прима Гиадум", 4.3299, +15.6276, 3.65),
    ("h Большой Медведицы", 9.5255, +63.0619, 3.65),
    ("Насак Шамийа", 15.7698, +15.4218, 3.65),
    ("θ Жертвенника", 18.1105, -50.0915, 3.65),
    ("Садалтагер", 22.4805, -0.0200, 3.65),
    ("Нусакан", 15.4638, +29.1057, 3.66),
    ("τ Весов", 15.6443, -29.7778, 3.66),
    ("Тубан", 14.0732, +64.3759, 3.67),
    ("β Индейца", 20.9135, -58.4542, 3.67),
    ("π4 Ориона", 4.8534, +5.6051, 3.68),
    ("α Компаса", 8.7265, -33.1864, 3.68),
    ("δ Стрелы", 19.7898, +18.5343, 3.68),
    ("c2 Водолея", 23.1574, -21.1724, 3.68),
    ("Фулу", 0.6162, +53.8969, 3.69),
    ("χ Эридана", 1.9326, -51.6089, 3.69),
    ("Сацлатени", 5.0413, +41.0758, 3.69),
    ("l Киля", 9.7541, -62.5079, 3.69),
    ("Тайянгшу", 11.7675, +47.7794, 3.69),
    ("Нашира", 21.6682, -16.6623, 3.69),
    ("τ4 Эридана", 3.3253, -21.7579, 3.70),
    ("ξ Геркулеса", 17.9627, +29.2479, 3.70),
    ("γ Рыб", 23.2861, +3.2823, 3.70),
    ("π5 Ориона", 4.9042, +2.4407, 3.71),
    ("η Зайца", 5.9401, -14.1677, 3.71),
    ("a Кормы", 7.8703, -40.5758, 3.71),
    ("ε Змеи", 15.8469, +4.4777, 3.71),
    ("72 Змееносца", 18.1225, +9.5638, 3.71),
    ("Альшаин", 19.9219, +6.4068, 3.71),
    ("Ран", 3.5488, -9.4583, 3.72),
    ("Электра", 3.7479, +24.1133, 3.72),
    ("δ Возничего", 5.9921, +54.2847, 3.72),
    ("ξ Лебедя", 21.0822, +43.9279, 3.72),
    ("ξ Тельца", 3.4528, +9.7327, 3.73),
    ("109 Девы", 14.7708, +1.8929, 3.73),
    ("Грумиум", 17.8921, +56.8726, 3.73),
    ("ν Октанта", 21.6913, -77.3900, 3.73),
    ("Хидор", 22.8769, -7.5796, 3.73),
    ("Батен Кайтос", 1.8577, -10.3350, 3.74),
    ("γ Геркулеса", 16.3653, +19.1531, 3.74),
    ("τ Лебедя", 21.2465, +38.0453, 3.74),
    ("c Парусов", 9.0692, -47.0977, 3.75),
    ("Мулифен", 17.7982, +2.7073, 3.75),
    ("β Золотой Рыбы", 5.5604, -62.4898, 3.76),
    ("Арш аль Джаузах", 5.8554, -20.8791, 3.76),
    ("β Единорога", 6.4803, -7.0331, 3.76),
    ("ο Стрельца", 19.0781, -21.7415, 3.76),
    ("ι Лебедя", 19.4951, +51.7298, 3.76),
    ("α Ящерицы", 22.5215, +50.2825, 3.76),
    ("Мирам", 2.8449, +55.8955, 3.77),
    ("ν Персея", 3.7532, +42.5785, 3.77),
    ("Секунда Гиадум", 4.3822, +17.5425, 3.77),
    ("σ Ориона", 5.6458, -2.6001, 3.77),
    ("β Летучей Рыбы", 8.4289, -66.1369, 3.77),
    ("b Парусов", 8.6771, -46.6487, 3.77),
    ("η Жертвенника", 16.8298, -59.0414, 3.77),
    ("Суалоцин", 20.6606, +15.9121, 3.77),
    ("ζ Козерога", 21.4445, -22.4113, 3.77),
    ("ι Пегаса", 22.1169, +25.3451, 3.77),
    ("γ2 Летучей Рыбы", 7.1458, -70.4989, 3.78),
    ("ι Близнецов", 7.4288, +27.7981, 3.78),
    ("υ Большой Медведицы", 9.8498, +59.0387, 3.78),
    ("u Киля", 10.8916, -58.8532, 3.78),
    ("ζ Волопаса", 14.6858, +13.7283, 3.78),
    ("Альбали", 20.7946, -9.4958, 3.78),
    ("Мисам", 3.1583, +44.8575, 3.79),
    ("Проципа", 10.8885, +34.2149, 3.79),
    ("Алула Аустралис", 11.3031, +31.5308, 3.79),
    ("Далим", 3.2013, -28.9876, 3.80),
    ("κ1 Кормы", 7.6472, -26.8038, 3.80),
    ("Насак Йамани", 15.5800, +10.5389, 3.80),
    ("κ Лебедя", 19.2850, +53.3685, 3.80),
    ("ο1 Лебедя", 20.2272, +46.7413, 3.80),
    ("Тхеемин", 4.5925, -30.5623, 3.81),
    ("s Киля", 10.4646, -58.7394, 3.81),
    ("γ Северной Короны", 15.7124, +26.2956, 3.81),
    ("λ Андромеды", 23.6261, +46.4582, 3.81),
    ("Альриша", 2.0341, +2.7638, 3.82),
    ("38 Рыси", 9.3141, +36.8026, 3.82),
    ("Гиаусар", 11.5234, +69.3311, 3.82),
    ("Марфик", 16.5152, +1.9839, 3.82),
    ("ι Геркулеса", 17.6577, +46.0063, 3.82),
    ("μ Гидры", 10.4348, -16.8363, 3.83),
    ("φ Центавра", 13.9712, -42.1008, 3.83),
    ("α Райской Птицы", 14.7977, -79.0448, 3.83),
    ("β Сетки", 3.7367, -64.8069, 3.84),
    ("ο Персея", 3.7386, +32.2882, 3.84),
    ("θ1 Тельца", 4.4762, +15.9622, 3.84),
    ("c Киля", 8.9175, -60.6446, 3.84),
    ("ρ Льва", 10.5469, +9.3066, 3.84),
    ("p Парусов", 10.6217, -48.2256, 3.84),
    ("γ Мухи", 12.5411, -72.1330, 3.84),
    ("ο Геркулеса", 18.1257, +28.7625, 3.84),
    ("Полис", 18.2294, -21.0588, 3.84),
    ("Тыл", 19.8029, +70.2679, 3.84),
    ("α Часов", 4.2334, -42.2944, 3.85),
    ("β Живописца", 5.7881, -51.0665, 3.85),
    ("δ Голубя", 6.3686, -33.4364, 3.85),
    ("q Парусов", 10.2456, -42.1219, 3.85),
    ("κ Дракона", 12.5580, +69.7882, 3.85),
    ("τ Центавра", 12.6284, -48.5413, 3.85),
    ("γ Змеи", 15.9409, +15.6616, 3.85),
    ("109 Геркулеса", 18.3950, +21.7698, 3.85),
    ("α Щита", 18.5868, -8.2441, 3.85),
    ("μ Андромеды", 0.9459, +38.4993, 3.86),
    ("Скептрум", 4.6363, -14.3040, 3.86),
    ("ε Голубя", 5.5202, -35.4705, 3.86),
    ("δ Южного Треугольника", 16.2573, -63.6857, 3.86),
    ("γ Райской Птицы", 16.5575, -78.8971, 3.86),
    ("θ Геркулеса", 17.9376, +37.2505, 3.86),
    ("Садахбиа", 22.3609, -1.3873, 3.86),
    ("Майя", 3.7638, +24.3677, 3.87),
    ("a Парусов", 8.7671, -46.0415, 3.87),
    ("υ1 Центавра", 13.9780, -44.8036, 3.87),
    ("Риджл аль Авва", 14.7177, -5.6582, 3.87),
    ("Иклиль", 15.9481, -29.2141, 3.87),
    ("η Орла", 19.8745, +1.0057, 3.87),
    ("ε Феникса", 0.1568, -45.7474, 3.88),
    ("Месартим", 1.8922, +19.2939, 3.88),
    ("Расалас", 9.8794, +26.0070, 3.88),
    ("κ1 Волка", 15.1989, -48.7378, 3.88),
    ("ι Журавля", 23.1726, -45.2467, 3.88),
    ("Азха", 2.9405, -8.8981, 3.89),
    ("Удра", 6.9022, -24.1842, 3.89),
    ("θ Гидры", 9.2394, +2.3143, 3.89),
    ("Заниах", 12.3318, -0.6668, 3.89),
    ("η Лебедя", 19.9384, +35.0834, 3.89),
    ("Укдах", 9.6643, -1.1428, 3.90),
    ("π Центавра", 11.3501, -54.4910, 3.90),
    ("d Центавра", 13.5174, -39.4073, 3.90),
    ("ν Тельца", 4.0526, +5.9893, 3.91),
    ("C Гидры", 8.4277, -3.9064, 3.91),
    ("σ Центавра", 12.4673, -50.2306, 3.91),
    ("π Волка", 15.0853, -47.0512, 3.91),
    ("Зубенальхакраби", 15.5921, -14.7895, 3.91),
    ("τ Геркулеса", 16.3290, +46.3134, 3.91),
    ("ε Геркулеса", 17.0048, +30.9264, 3.92),
    ("ρ1 Стрельца", 19.3612, -17.8472, 3.92),
    ("Китальфа", 21.2637, +5.2478, 3.92),
    ("κ Феникса", 0.4367, -43.6798, 3.93),
    ("δ Феникса", 1.5209, -49.0727, 3.93),
    ("τ Персея", 2.9043, +52.7625, 3.93),
    ("ν Эридана", 4.6053, -3.3525, 3.93),
    ("ζ Летучей Рыбы", 7.6970, -72.6061, 3.93),
    ("x Киля", 11.1432, -58.9750, 3.93),
    ("Джабхат Акраби", 16.1135, -20.6692, 3.93),
    ("67 Змееносца", 18.0108, +2.9316, 3.93),
    ("Вуррен", 1.1397, -55.2458, 3.94),
    ("α Единорога", 7.6875, -9.5511, 3.94),
    ("l Кормы", 7.7301, -28.9548, 3.94),
    ("Азеллус Аустралис", 8.7447, +18.1543, 3.94),
    ("ν Лебедя", 20.9529, +41.1671, 3.94),
    ("50 Кассиопеи", 2.0573, +72.4213, 3.95),
    ("ν2 Большого Пса", 6.6114, -19.2559, 3.95),
    ("c Персея", 4.1444, +47.7125, 3.96),
    ("η Голубя", 5.9858, -42.8151, 3.96),
    ("10 Большой Медведицы", 9.0107, +41.7829, 3.96),
    ("i Киля", 9.1880, -62.3170, 3.96),
    ("Аркаб Приор", 19.3773, -44.4590, 3.96),
    ("Рукбат", 19.3981, -40.6159, 3.96),
    ("ο2 Лебедя", 20.2579, +47.7142, 3.96),
    ("b1 Водолея", 23.3828, -20.1006, 3.96),
    ("undefined3 Эридана", 4.4006, -34.0168, 3.97),
    ("ν Возничего", 5.8582, +39.1485, 3.97),
    ("δ Летучей Рыбы", 7.2805, -67.9572, 3.97),
    ("β Компаса", 8.6684, -35.3084, 3.97),
    ("ρ Центавра", 12.1942, -52.3685, 3.97),
    ("χ Волка", 15.8493, -33.6272, 3.97),
    ("ε Павлина", 20.0099, -72.9105, 3.97),
    ("δ1 Журавля", 22.4878, -43.4956, 3.97),
    ("Садалнази", 22.7755, +23.5657, 3.97),
    ("Менкиб", 3.9828, +35.7910, 3.98),
    ("ρ Лебедя", 21.5663, +45.5918, 3.98),
    ("υ Кита", 2.0001, -21.0778, 3.99),
    ("γ Единорога", 6.2476, -6.2748, 3.99),
    ("I Киля", 10.4066, -74.0316, 3.99),
    ("Алькор", 13.4204, +54.9880, 3.99),
    ("γ Тукана", 23.2905, -58.2357, 3.99),
    ("α Летучей Рыбы", 9.0408, -66.3961, 4.00),
    ("ι Льва", 11.3987, +10.5295, 4.00),
    ("Джабба", 16.1999, -19.4607, 4.00),
    ("φ Персея", 1.7277, +50.6887, 4.01),
    ("μ Эридана", 4.7584, -3.2547, 4.01),
    ("Мекбуда", 7.0685, +20.5703, 4.01),
    ("ω Большого Пса", 7.2468, -26.7727, 4.01),
    ("b Центавра", 14.6993, -37.7935, 4.01),
    ("θ Дракона", 16.0315, +58.5653, 4.01),
    ("γ2 Наугольника", 16.3307, -50.1555, 4.01),
    ("ζ Павлина", 18.7173, -71.4281, 4.01),
    ("41 Лебедя", 20.4899, +30.3686, 4.01),
    ("γ Компаса", 8.8422, -27.7098, 4.02),
    ("Альхиба", 12.1402, -24.7289, 4.02),
    ("Денеб аль Окаб Бореалис", 18.9937, +15.0683, 4.02),
    ("i Орла", 19.0280, -5.7391, 4.02),
    ("γ Треугольника", 2.2886, +33.8472, 4.03),
    ("β Жирафа", 5.0570, +60.4422, 4.03),
    ("Зубанах", 8.7783, +28.7599, 4.03),
    ("μ1 Южного Креста", 12.9099, -57.1779, 4.03),
    ("p Змееносца", 18.0909, +2.5001, 4.03),
    ("Алдульфин", 20.5535, +11.3033, 4.03),
    ("ω Рыб", 23.9885, +6.8633, 4.03),
    ("Бейд", 4.1978, -6.8376, 4.04),
    ("ν Девы", 11.7643, +6.5294, 4.04),
    ("Азеллус Примус", 14.4199, +51.8507, 4.04),
    ("η Водолея", 22.5893, -0.1175, 4.04),
    ("ι Персея", 3.1511, +49.6133, 4.05),
    ("α Хамелеона", 8.3088, -76.9197, 4.05),
    ("d Парусов", 8.7400, -42.6493, 4.05),
    ("σ Льва", 11.3523, +6.0293, 4.05),
    ("υ Волопаса", 13.8246, +15.7979, 4.05),
    ("ψ Центавра", 14.3426, -37.8853, 4.05),
    ("ρ Волка", 14.6315, -49.4258, 4.05),
    ("τ2 Водолея", 22.8265, -13.5926, 4.05),
    ("ο2 Ориона", 4.9395, +13.5145, 4.06),
    ("υ Близнецов", 7.5987, +26.8957, 4.06),
    ("γ Чаши", 11.4147, -17.6840, 4.06),
    ("ε Мухи", 12.2929, -67.9607, 4.06),
    ("ζ Южного Креста", 12.3073, -64.0031, 4.06),
    ("c1 Центавра", 14.7276, -35.1737, 4.06),
    ("ε1 Жертвенника", 16.9931, -53.1604, 4.06),
    ("Сырма", 14.2669, -6.0005, 4.07),
    ("λ Волка", 15.1474, -45.2799, 4.07),
    ("β Циркуля", 15.2919, -58.8012, 4.07),
    ("δ Цефея", 22.4862, +58.4152, 4.07),
    ("ζ Андромеды", 0.7890, +24.2672, 4.08),
    ("δ Южной Гидры", 2.3625, -68.6594, 4.08),
    ("δ Кита", 2.6580, +0.3285, 4.08),
    ("τ3 Эридана", 3.0399, -23.6245, 4.08),
    ("θ Большого Пса", 6.9032, -12.0386, 4.08),
    ("h Киля", 9.5741, -59.2298, 4.08),
    ("Алькес", 10.9962, -18.2988, 4.08),
    ("13 Лиры", 18.9223, +43.9461, 4.08),
    ("θ Козерога", 21.0991, -17.2329, 4.08),
    ("1 Пегаса", 21.3681, +19.8045, 4.08),
    ("φ2 Ориона", 5.6151, +9.2907, 4.09),
    ("Гуджэ", 15.8123, +18.1416, 4.09),
    ("Титавин", 1.6133, +41.4055, 4.10),
    ("θ Персея", 2.7367, +49.2284, 4.10),
    ("P Кормы", 7.8206, -46.3732, 4.10),
    ("ζ Телескопа", 18.4805, -49.0706, 4.10),
    ("β Южной Короны", 19.1672, -39.3408, 4.10),
    ("ι Эридана", 2.6778, -39.8554, 4.11),
    ("Мулифейн", 7.0626, -15.6333, 4.11),
    ("e Парусов", 8.6274, -42.9891, 4.11),
    ("Чжан", 9.8580, -14.8466, 4.11),
    ("γ Хамелеона", 10.5911, -78.6078, 4.11),
    ("HIP 57439", 11.7752, -61.1784, 4.11),
    ("ε Южного Треугольника", 15.6120, -66.3170, 4.11),
    ("Меридиана", 19.1579, -37.9045, 4.11),
    ("ζ Журавля", 23.0147, -52.7541, 4.11),
    ("ε Южной Гидры", 2.6598, -68.2669, 4.12),
    ("μ Персея", 4.2483, +48.4093, 4.12),
    ("μ Ориона", 6.0397, +9.6473, 4.12),
    ("ο Девы", 12.0868, +8.7330, 4.12),
    ("ι Стрельца", 19.9210, -41.8683, 4.12),
    ("ω Козерога", 20.8637, -26.9191, 4.12),
    ("δ2 Журавля", 22.4960, -43.7492, 4.12),
    ("e Ориона", 5.3991, -7.8081, 4.13),
    ("Нукатай", 6.4827, +20.2121, 4.13),
    ("θ Весов", 15.8971, -16.7293, 4.13),
    ("ψ Козерога", 20.7683, -25.2709, 4.13),
    ("β Октанта", 22.7676, -81.3816, 4.13),
    ("ι Рыб", 23.6658, +5.6263, 4.13),
    ("f Тельца", 3.5145, +12.9367, 4.14),
    ("Меропа", 3.7721, +23.9484, 4.14),
    ("Миназал", 8.6276, +5.7038, 4.14),
    ("η Южного Креста", 12.1147, -64.6137, 4.14),
    ("θ Северной Короны", 15.5488, +31.3591, 4.14),
    ("ε Северной Короны", 15.9598, +26.8779, 4.14),
    ("κ Пегаса", 21.7441, +25.6450, 4.14),
    ("1 Ящерицы", 22.2662, +37.7487, 4.14),
    ("δ Единорога", 7.1977, -0.4928, 4.15),
    ("ρ Геркулеса", 17.3947, +37.1459, 4.15),
    ("κ Андромеды", 23.6735, +44.3339, 4.15),
    ("1 Близнецов", 6.0687, +23.2633, 4.16),
    ("ρ Близнецов", 7.4852, +31.7846, 4.16),
    ("Графиас", 16.0727, -11.3736, 4.16),
    ("b Змееносца", 17.4395, -24.1753, 4.16),
    ("κ Кассиопеи", 0.5500, +62.9318, 4.17),
    ("g Эридана", 3.8242, -36.2003, 4.17),
    ("Анча", 22.2806, -7.7833, 4.17),
    ("Канг", 14.2149, -10.2737, 4.18),
    ("Ксанж", 14.2731, +46.0883, 4.18),
    ("H Скорпиона", 16.6062, -35.2553, 4.18),
    ("ε Цефея", 22.2506, +57.0436, 4.18),
    ("ε Южной Рыбы", 22.6776, -27.0436, 4.18),
    ("g Центавра", 13.8241, -34.4508, 4.19),
    ("110 Геркулеса", 18.7610, +20.5463, 4.19),
    ("32 Ориона", 5.5131, +5.9481, 4.20),
    ("j Кормы", 7.9476, -22.8801, 4.20),
    ("β Малого Льва", 10.4647, +36.7072, 4.20),
    ("σ Геркулеса", 16.5684, +42.4370, 4.20),
    ("Суудалнуюм", 22.7782, +12.1729, 4.20),
    ("δ Южной Рыбы", 22.9325, -32.5396, 4.20),
    ("CS Жирафа", 3.4845, +59.9403, 4.21),
    ("κ Тельца", 4.4228, +22.2939, 4.21),
    ("Цирциторес", 16.7662, +82.0373, 4.21),
    ("Аль Кидр", 20.4930, +62.9941, 4.21),
    ("γ Павлина", 21.4407, -65.3662, 4.21),
    ("16 Персея", 2.8431, +38.3186, 4.22),
    ("τ6 Эридана", 3.7808, -23.2497, 4.22),
    ("J Кормы", 7.8884, -48.1029, 4.22),
    ("θ Волка", 16.1099, -36.8023, 4.22),
    ("χ Змееносца", 16.4504, -18.4563, 4.22),
    ("Альдхиба", 18.3460, +71.3378, 4.22),
    ("β Щита", 18.7862, -4.7479, 4.22),
    ("λ Павлина", 18.8703, -62.1876, 4.22),
    ("δ2 Лиры", 18.9084, +36.8986, 4.22),
    ("52 Лебедя", 20.7610, +30.7197, 4.22),
    ("σ Лебедя", 21.2903, +39.3947, 4.22),
    ("φ Водолея", 23.2387, -6.0490, 4.22),
    ("ζ Тукана", 0.3345, -64.8748, 4.23),
    ("σ Близнецов", 7.7219, +28.8835, 4.23),
    ("β Волос Вероники", 13.1979, +27.8782, 4.23),
    ("i Центавра", 13.7615, -33.0437, 4.23),
    ("τ Девы", 14.0274, +1.5445, 4.23),
    ("φ Геркулеса", 16.1462, +44.9349, 4.23),
    ("β Райской Птицы", 16.7180, -77.5174, 4.23),
    ("γ Южной Короны", 19.1070, -37.0634, 4.23),
    ("Гранатовая звезда", 21.7251, +58.7800, 4.23),
    ("π2 Лебедя", 21.7799, +49.3096, 4.23),
    ("2 Малой Медведицы", 1.1458, +86.2571, 4.24),
    ("κ Эридана", 2.4498, -47.7038, 4.24),
    ("π Кита", 2.7354, -13.8587, 4.24),
    ("β Хамелеона", 12.3058, -79.3122, 4.24),
    ("Чара", 12.5624, +41.3575, 4.24),
    ("N Скорпиона", 16.5230, -34.7044, 4.24),
    ("ο Змеи", 17.6902, -12.8753, 4.24),
    ("ψ1 Водолея", 23.2649, -9.0877, 4.24),
    ("κ Тукана", 1.2628, -68.8759, 4.25),
    ("λ Персея", 4.1097, +50.3513, 4.25),
    ("d Тельца", 4.5942, +10.1608, 4.25),
    ("e Персея", 4.6115, +41.2648, 4.25),
    ("λ Эридана", 5.1524, -8.7541, 4.25),
    ("Альсциаукат", 8.3806, +43.1881, 4.25),
    ("n Центавра", 12.8906, -40.1789, 4.25),
    ("5 Малой Медведицы", 14.4588, +75.6960, 4.25),
    ("Кастула", 21.7575, +61.1208, 4.25),
    ("φ Андромеды", 1.1584, +47.2418, 4.26),
    ("Торкулар", 1.7566, +9.1577, 4.26),
    ("e Эридана", 3.3321, -43.0698, 4.26),
    ("τ5 Эридана", 3.5631, -21.6329, 4.26),
    ("γ Золотой Рыбы", 4.2671, -51.4866, 4.26),
    ("α Жирафа", 4.9008, +66.3427, 4.26),
    ("Акубенс", 8.9748, +11.8577, 4.26),
    ("Q Скорпиона", 17.6091, -38.6353, 4.26),
    ("95 Геркулеса", 18.0251, +21.5958, 4.26),
    ("Курхах", 22.0632, +64.6280, 4.26),
    ("ε Рыб", 1.0491, +7.8901, 4.27),
    ("μ Кита", 2.7490, +10.1141, 4.27),
    ("μ Тельца", 4.2589, +8.8924, 4.27),
    ("c1 Тельца", 4.6360, +12.5108, 4.27),
    ("τ Тельца", 4.7041, +22.9569, 4.27),
    ("ξ2 Центавра", 13.1152, -49.9062, 4.27),
    ("μ Волка", 15.3089, -47.8753, 4.27),
    ("Аркаб Постериор", 19.3870, -44.7998, 4.27),
    ("Аль Салиб", 20.7776, +16.1243, 4.27),
    ("θ Рыб", 23.4661, +6.3790, 4.27),
    ("υ Тельца", 4.4385, +22.8136, 4.28),
    ("HIP 47193", 9.6181, +81.3264, 4.28),
    ("α Насоса", 10.4525, -31.0678, 4.28),
    ("d Змееносца", 17.4559, -29.8670, 4.28),
    ("33 Лебедя", 20.2233, +56.5677, 4.28),
    ("ι Козерога", 21.3708, -16.8345, 4.28),
    ("π Пегаса", 22.1665, +33.1782, 4.28),
    ("θ Журавля", 23.1146, -43.5204, 4.28),
    ("10 Тельца", 3.6146, +0.4017, 4.29),
    ("λ Зайца", 5.3263, -13.1768, 4.29),
    ("x Парусов", 10.6551, -55.6033, 4.29),
    ("β Гидры", 11.8818, -33.9081, 4.29),
    ("Акфа Фаркадайн", 15.7343, +77.7945, 4.29),
    ("φ Змееносца", 16.5190, -16.6127, 4.29),
    ("ι Водолея", 22.1073, -13.8697, 4.29),
    ("Фум аль Хуи", 22.5251, -32.3461, 4.29),
    ("ι Андромеды", 23.6356, +43.2681, 4.29),
    ("α Скульптора", 0.9768, -29.3574, 4.30),
    ("ξ2 Кита", 2.4693, +8.4601, 4.30),
    ("Тайгета", 3.7535, +24.4673, 4.30),
    ("f Эридана", 3.8100, -37.6202, 4.30),
    ("68 Тельца", 4.4248, +17.9279, 4.30),
    ("π Возничего", 5.9989, +45.9367, 4.30),
    ("η Гидры", 8.7204, +3.3987, 4.30),
    ("54 Льва", 10.9269, +24.7497, 4.30),
    ("υ Льва", 11.6158, -0.8237, 4.30),
    ("j Центавра", 11.8281, -63.7885, 4.30),
    ("η Ворона", 12.5345, -16.1960, 4.30),
    ("v Центавра", 14.3388, -56.3865, 4.30),
    ("Прима Гиеди", 20.2941, -12.5082, 4.30),
    ("d Киля", 8.6770, -59.7610, 4.31),
    ("δ Октанта", 14.4487, -83.6679, 4.31),
    ("Алькалуропс", 15.4082, +37.3772, 4.31),
    ("ω2 Скорпиона", 16.1234, -20.8688, 4.31),
    ("l Орла", 20.6390, -1.1051, 4.31),
    ("ψ Персея", 3.6082, +48.1926, 4.32),
    ("54 Эридана", 4.6740, -19.6715, 4.32),
    ("Рубиновая звезда", 5.5369, +18.5942, 4.32),
    ("κ Возничего", 6.2563, +29.4981, 4.32),
    ("D Гидры", 8.7729, -13.5477, 4.32),
    ("Альтерф", 9.5287, +22.9680, 4.32),
    ("θ1 Южного Креста", 12.0504, -63.3129, 4.32),
    ("Диадема", 13.1665, +17.5294, 4.32),
    ("k Центавра", 13.8638, -32.9941, 4.32),
    ("ο Волка", 14.8606, -43.5754, 4.32),
    ("ν Змеи", 17.3471, -12.8469, 4.32),
    ("γ Малого Пса", 7.4694, +8.9255, 4.33),
    ("e Центавра", 12.8853, -48.9433, 4.33),
    ("τ2 Волка", 14.4363, -45.3793, 4.33),
    ("Гэнибу", 17.2558, -26.6028, 4.33),
    ("π Павлина", 18.1430, -63.6686, 4.33),
    ("κ Лиры", 18.3310, +36.0645, 4.33),
    ("π Андромеды", 0.6147, +33.7193, 4.34),
    ("ε Андромеды", 0.6426, +29.3118, 4.34),
    ("Марфак", 1.1850, +55.1499, 4.34),
    ("δ Золотой Рыбы", 5.7462, -65.7355, 4.34),
    ("ξ1 Большого Пса", 6.5309, -23.4184, 4.34),
    ("θ Хамелеона", 8.3440, -77.4845, 4.34),
    ("g Киля", 9.2700, -57.5415, 4.34),
    ("M Парусов", 9.6138, -49.3550, 4.34),
    ("υ2 Центавра", 14.0287, -45.6034, 4.34),
    ("ω Волка", 15.6342, -42.5673, 4.34),
    ("σ Змееносца", 17.4419, +4.1404, 4.34),
    ("Наср Альваки", 18.7462, +37.6051, 4.34),
    ("111 Геркулеса", 18.7837, +18.1815, 4.34),
    ("9 Пегаса", 21.7419, +17.3500, 4.34),
    ("5 Ящерицы", 22.4922, +47.7069, 4.34),
    ("Ботейн", 3.1938, +19.7267, 4.35),
    ("Аль Тадж", 4.8435, +8.9002, 4.35),
    ("N Киля", 6.5829, -52.9756, 4.35),
    ("15 Рыси", 6.9546, +58.4228, 4.35),
    ("ε Летучей Рыбы", 8.1322, -68.6171, 4.35),
    ("ρ Гидры", 8.8072, +5.8378, 4.35),
    ("Аль Дафирах", 12.4490, +28.2684, 4.35),
    ("f Волка", 15.2972, -30.1487, 4.35),
    ("Йилдун", 17.5369, +86.5865, 4.35),
    ("ξ Павлина", 18.3871, -61.4939, 4.35),
    ("θ Лиры", 19.2728, +38.1337, 4.35),
    ("ι Южной Рыбы", 21.7491, -33.0258, 4.35),
    ("β1 Тукана", 0.5257, -62.9582, 4.36),
    ("η Феникса", 0.7226, -57.4631, 4.36),
    ("Аль Кафф аль Джидмах", 2.2167, +8.8467, 4.36),
    ("σ Персея", 3.5096, +47.9952, 4.36),
    ("A1 Тельца", 4.0783, +22.0819, 4.36),
    ("ω Эридана", 4.8816, -5.4527, 4.36),
    ("κ Зайца", 5.2205, -12.9413, 4.36),
    ("γ Голубя", 5.9589, -35.2833, 4.36),
    ("ι Большого Пса", 6.9356, -17.0542, 4.36),
    ("ζ Единорога", 8.1432, -2.9838, 4.36),
    ("χ Центавра", 14.1008, -41.1796, 4.36),
    ("Аль Талимайн Постериор", 19.6120, -1.2866, 4.36),
    ("30 Рыб", 0.0327, -6.0141, 4.37),
    ("κ Голубя", 6.2759, -35.1405, 4.37),
    ("τ Большого Пса", 7.3118, -24.9544, 4.37),
    ("i Парусов", 11.0026, -42.2259, 4.37),
    ("102 Геркулеса", 18.1460, +20.8146, 4.37),
    ("θ1 Стрельца", 19.9956, -35.2763, 4.37),
    ("θ Девы", 13.1658, -5.5390, 4.38),
    ("Аль Адхнам", 20.1482, +77.7114, 4.38),
    ("b2 Водолея", 23.4341, -20.6420, 4.38),
    ("β Скульптора", 23.5495, -37.8183, 4.38),
    ("ψ Феникса", 1.8941, -46.3027, 4.39),
    ("BE Жирафа", 3.8254, +65.5260, 4.39),
    ("Хека", 5.5803, +9.4896, 4.39),
    ("χ1 Ориона", 5.9064, +20.2762, 4.39),
    ("ε Единорога", 6.3961, +4.5929, 4.39),
    ("G Малого Пса", 8.0378, +2.3346, 4.39),
    ("A Льва", 10.1317, +9.9975, 4.39),
    ("110 Девы", 15.0483, +2.0913, 4.39),
    ("ι Змееносца", 16.9001, +10.1654, 4.39),
    ("Аггиа", 17.3501, -21.1129, 4.39),
    ("Шам", 19.6683, +18.0139, 4.39),
    ("β Стрелы", 19.6841, +17.4760, 4.39),
    ("θ Индейца", 21.3311, -53.4494, 4.39),
    ("η Андромеды", 0.9534, +23.4176, 4.40),
    ("ο Кормы", 7.8014, -25.9372, 4.40),
    ("16 Кормы", 8.1505, -19.2450, 4.40),
    ("κ Павлина", 18.9492, -67.2335, 4.40),
    ("δ Индейца", 21.9653, -54.9926, 4.40),
    ("A Киля", 6.8309, -53.6224, 4.41),
    ("τ Близнецов", 7.1857, +30.2452, 4.41),
    ("Гелиевая переменная звезда Бидельмана", 14.3840, -39.5118, 4.41),
    ("Маасым", 17.5123, +26.1106, 4.41),
    ("ν Геркулеса", 17.9750, +30.1893, 4.41),
    ("υ Лебедя", 21.2986, +34.8969, 4.41),
    ("π Цефея", 23.1316, +75.3875, 4.41),
    ("ψ2 Водолея", 23.2984, -9.1825, 4.41),
    ("γ Скульптора", 23.3137, -32.5320, 4.41),
    ("ν Ориона", 6.1262, +14.7685, 4.42),
    ("ν3 Большого Пса", 6.6315, -18.2375, 4.42),
    ("L2 Кормы", 7.2256, -44.6397, 4.42),
    ("27 Большого Пса", 7.2376, -26.3525, 4.42),
    ("h2 Кормы", 8.2341, -40.3479, 4.42),
    ("b Льва", 11.0388, +20.1798, 4.42),
    ("E Гидры", 14.8381, -27.9604, 4.42),
    ("λ Змеи", 15.7741, +7.3531, 4.42),
    ("68 Змееносца", 18.0292, +1.3051, 4.42),
    ("β Ящерицы", 22.3927, +52.2290, 4.42),
    ("Алькараб", 23.4230, +23.4041, 4.42),
    ("π Эридана", 3.7690, -12.1016, 4.43),
    ("Кейд", 4.2545, -7.6529, 4.43),
    ("7 Жирафа", 4.9548, +53.7521, 4.43),
    ("Аладфар", 19.2293, +39.1460, 4.43),
    ("c Стрельца", 20.0443, -27.7098, 4.43),
    ("39 Лебедя", 20.3977, +32.1902, 4.43),
    ("Аль Укуд", 20.7243, +15.0746, 4.43),
    ("k Водолея", 20.7956, -5.0277, 4.43),
    ("7 Кита", 0.2440, -18.9329, 4.44),
    ("Кутон", 0.8114, +7.5851, 4.44),
    ("ε Сетки", 4.2747, -59.3022, 4.44),
    ("α Резца", 4.6760, -41.8638, 4.44),
    ("2 Рыси", 6.3271, +59.0110, 4.44),
    ("HIP 36795", 7.5676, -22.2961, 4.44),
    ("h1 Кормы", 8.1893, -39.6185, 4.44),
    ("q Кормы", 8.3093, -36.6593, 4.44),
    ("σ Волка", 14.5436, -50.4572, 4.44),
    ("Ансер", 19.4784, +24.6649, 4.44),
    ("ν Рыб", 1.6905, +5.4876, 4.45),
    ("β Печи", 2.8182, -32.4059, 4.45),
    ("ι Зайца", 5.2050, -11.8692, 4.45),
    ("ξ Ориона", 6.1990, +14.2088, 4.45),
    ("Минчир", 8.6460, +3.3414, 4.45),
    ("w Парусов", 9.0015, -41.2536, 4.45),
    ("r Киля", 10.5931, -57.5576, 4.45),
    ("δ2 Хамелеона", 10.7631, -80.5402, 4.45),
    ("φ Льва", 11.2777, -3.6516, 4.45),
    ("ω Змееносца", 16.5356, -21.4664, 4.45),
    ("τ Дракона", 19.2592, +73.3555, 4.45),
    ("μ Орла", 19.5682, +7.3789, 4.45),
    ("ι Кассиопеи", 2.4844, +67.4025, 4.46),
    ("w Эридана", 3.9049, -2.9547, 4.46),
    ("ρ Ориона", 5.2215, +2.8613, 4.46),
    ("Альхауд", 9.1478, +51.6046, 4.46),
    ("Аль Щарасиф", 11.1943, -22.8258, 4.46),
    ("V0863 Центавра", 12.1348, -50.6613, 4.46),
    ("ε Наугольника", 16.4531, -47.5548, 4.46),
    ("γ Южной Рыбы", 22.8754, -32.8755, 4.46),
    ("τ1 Эридана", 2.7517, -18.5726, 4.47),
    ("HIP 15549", 3.3390, +29.0485, 4.47),
    ("π6 Ориона", 4.9758, +1.7140, 4.47),
    ("λ Большого Пса", 6.4695, -32.5801, 4.47),
    ("13 Единорога", 6.5484, +7.3330, 4.47),
    ("V Кормы", 7.9707, -49.2449, 4.47),
    ("G Киля", 9.0858, -72.6027, 4.47),
    ("Аль Минлеар аль Асад", 9.4109, +26.1823, 4.47),
    ("26 Большой Медведицы", 9.5804, +52.0515, 4.47),
    ("B Центавра", 11.8524, -45.1735, 4.47),
    ("σ Волопаса", 14.5780, +29.7451, 4.47),
    ("16 Весов", 14.9531, -4.3465, 4.47),
    ("δ Малого Коня", 21.2413, +10.0070, 4.47),
    ("λ Журавля", 22.1019, -39.5434, 4.47),
    ("ο Кассиопеи", 0.7454, +48.2844, 4.48),
    ("γ Сетки", 4.0149, -62.1593, 4.48),
    ("71 Тельца", 4.4391, +15.6183, 4.48),
    ("18 Единорога", 6.7977, +2.4122, 4.48),
    ("α Секстанта", 10.1323, -0.3716, 4.48),
    ("γ Циркуля", 15.3896, -59.3208, 4.48),
    ("ψ Змееносца", 16.4017, -20.0373, 4.48),
    ("Фумальсамаках", 23.0646, +3.8200, 4.48),
    ("c1 Водолея", 23.1113, -23.7431, 4.48),
    ("A Кассиопеи", 2.0326, +70.9070, 4.49),
    ("υ1 Эридана", 4.5585, -29.7665, 4.49),
    ("30 Близнецов", 6.7331, +13.2280, 4.49),
    ("I Кормы", 7.2093, -46.7593, 4.49),
    ("b Кормы", 7.8774, -38.8628, 4.49),
    ("21 Малого Льва", 10.1238, +35.2447, 4.49),
    ("π1 Волопаса", 14.6788, +16.4183, 4.49),
    ("θ Лебедя", 19.6074, +50.2211, 4.49),
    ("A Козерога", 21.1188, -25.0059, 4.49),
    ("μ1 Лебедя", 21.7357, +28.7426, 4.49),
    ("λ Рыб", 23.7008, +1.7800, 4.49),
    ("ω2 Водолея", 23.7120, -14.5449, 4.49),
    ("ε Тукана", 23.9986, -65.5771, 4.49),
    ("ω Ориона", 5.6531, +4.1215, 4.50),
    ("γ Живописца", 5.8305, -56.1667, 4.50),
    ("f Киля", 8.7785, -56.7698, 4.50),
    ("J Парусов", 10.3486, -56.0432, 4.50),
    ("93 Льва", 11.7998, +20.2189, 4.50),
    ("τ Волопаса", 13.7877, +17.4569, 4.50),
    ("23 Лисички", 20.2628, +27.8142, 4.50),
    ("Альбулаан", 21.1599, -11.3717, 4.50),
    ("b Козерога", 21.4787, -21.8072, 4.50),
    ("μ Южной Рыбы", 22.1397, -32.9885, 4.50),
    ("HIP 109754", 22.2313, +39.7149, 4.50),
    ("11 Ящерицы", 22.6752, +44.2763, 4.50),
    ("τ Рыб", 1.1943, +30.0896, 4.51),
    ("ε Насоса", 9.4874, -35.9513, 4.51),
    ("ι Змеи", 15.6925, +19.6704, 4.51),
    ("η Индейца", 20.7340, -51.9210, 4.51),
    ("δ Тукана", 22.4555, -64.9664, 4.51),
    ("Лилий Бореа", 2.7985, +29.2471, 4.52),
    ("Хамбалия", 14.3185, -13.3711, 4.52),
    ("Аулад Альнатхлат", 15.0741, +26.9476, 4.52),
    ("ε Телескопа", 18.1872, -45.9544, 4.52),
    ("υ Стрельца", 19.3621, -15.9550, 4.52),
    ("6 Ящерицы", 22.5081, +43.1234, 4.52),
    ("ν Андромеды", 0.8302, +41.0789, 4.53),
    ("Азеллус Терциус", 14.2247, +51.7900, 4.53),
    ("10 Малого Льва", 9.5704, +36.3976, 4.54),
    ("γ Резца", 5.0734, -35.4830, 4.55),
    ("HIP 33694", 7.0011, +76.9774, 4.55),
    ("φ Большой Медведицы", 9.8684, +54.0643, 4.55),
    ("2 Ящерицы", 22.3504, +46.5366, 4.55),
    ("4 Ящерицы", 22.4086, +49.4764, 4.55),
    ("δ Сетки", 3.9791, -61.4002, 4.56),
    ("Зубрах", 11.2534, +23.0955, 4.56),
    ("y Эридана", 3.6182, -40.2745, 4.57),
    ("Кужам", 16.4236, +14.0333, 4.57),
    ("ρ Змееносца", 16.4264, -23.4472, 4.57),
    ("Дзибан", 17.6990, +72.1488, 4.57),
    ("δ Южной Короны", 19.1392, -40.4967, 4.57),
    ("13 Лисички", 19.8910, +24.0796, 4.57),
    ("Мизан Батил", 5.5898, -4.8384, 4.58),
    ("Сальм", 23.3440, +23.7403, 4.58),
    ("γ Жирафа", 3.8393, +71.3323, 4.59),
    ("Музейда", 8.6702, +64.3279, 4.59),
    ("τ1 Гидры", 9.4858, -2.7690, 4.59),
    ("y Киля", 11.2100, -60.3176, 4.59),
    ("δ Северной Короны", 15.8266, +26.0684, 4.59),
    ("ε2 Лиры", 18.7397, +39.6127, 4.59),
    ("h2 Стрельца", 19.6118, -24.8836, 4.59),
    ("δ Скульптора", 23.8154, -28.1303, 4.59),
    ("ι Насоса", 10.9453, -37.1378, 4.60),
    ("χ Геркулеса", 15.8779, +42.4515, 4.60),
    ("Тайс", 19.3445, +65.7145, 4.60),
    ("ξ Рыб", 1.8926, +3.1875, 4.61),
    ("Горгонеа Кварта", 3.1882, +39.6116, 4.61),
    ("21 Рыси", 7.4452, +49.2115, 4.61),
    ("υ2 Кассиопеи", 0.9444, +59.1811, 4.62),
    ("υ Ориона", 5.5322, -7.3015, 4.62),
    ("z Киля", 11.1090, -62.4241, 4.62),
    ("θ Южной Короны", 18.5584, -42.3125, 4.62),
    ("Алия", 18.9370, +4.2036, 4.62),
    ("π1 Ориона", 4.9149, +10.1508, 4.64),
    ("χ2 Ориона", 6.0653, +20.1385, 4.64),
    ("11 Ориона", 5.0762, +15.4041, 4.65),
    ("36 Золотой Рыбы", 5.9017, -63.0896, 4.65),
    ("p Кормы", 7.5897, -28.3693, 4.65),
    ("η Наугольника", 16.0536, -49.2297, 4.65),
    ("χ Рыб", 1.1909, +21.0347, 4.66),
    ("15 Единорога", 6.6830, +9.8958, 4.66),
    ("Азеллус Бореалис", 8.7214, +21.4685, 4.66),
    ("ψ1 Волка", 15.6628, -34.4119, 4.66),
    ("15 Лисички", 20.0183, +27.7536, 4.66),
    ("φ Рыб", 1.2292, +24.5837, 4.67),
    ("θ Зайца", 6.1026, -14.9353, 4.67),
    ("Тегмин", 8.2035, +17.6478, 4.67),
    ("γ Щита", 18.4866, -14.5658, 4.67),
    ("Двойная двойная", 18.7390, +39.6701, 4.67),
    ("Альсафи", 19.5393, +69.6612, 4.67),
    ("γ Микроскопа", 21.0215, -32.2578, 4.67),
    ("η2 Южной Гидры", 1.9156, -67.6473, 4.68),
    ("ν Печи", 2.0748, -29.2968, 4.68),
    ("Горгонеа Секунда", 2.9794, +39.6627, 4.68),
    ("δ1 Райской Птицы", 16.3391, -78.6957, 4.68),
    ("Бунда", 21.6292, -7.8542, 4.68),
    ("Азельфафаге", 21.7016, +51.1896, 4.69),
    ("θ Чаши", 11.6114, -9.8022, 4.70),
    ("δ Щита", 18.7046, -9.0525, 4.70),
    ("Теребеллум", 19.9307, -26.2995, 4.70),
    ("γ Малого Коня", 21.1724, +10.1316, 4.70),
    ("λ Кита", 2.9953, +8.9074, 4.71),
    ("Аль Кумм", 4.8755, +14.2506, 4.71),
    ("ζ Золотой Рыбы", 5.0918, -57.4727, 4.71),
    ("ζ Чаши", 11.7460, -18.3507, 4.71),
    ("Либерас", 19.9041, +8.4615, 4.71),
    ("ε Микроскопа", 21.2990, -32.1725, 4.71),
    ("30 Малого Льва", 10.4319, +33.7961, 4.72),
    ("δ Наугольника", 16.1082, -45.1732, 4.73),
    ("Альбулан", 20.8776, -8.9833, 4.73),
    ("υ Рыб", 1.3244, +27.2641, 4.74),
    ("ζ Южной Короны", 19.0519, -42.0951, 4.74),
    ("Садалмулк", 22.0552, -2.1554, 4.74),
    ("Азеллус Секундус", 14.2694, +51.3672, 4.75),
    ("Ангетенар", 2.8506, -21.0040, 4.76),
    ("HIP 29997", 6.3141, +69.3198, 4.76),
    ("1 Лисички", 19.2703, +21.3904, 4.76),
    ("Альнитам", 0.7365, -10.6096, 4.77),
    ("Аль Дхих", 17.6159, +68.7580, 4.77),
    ("τ Змееносца", 18.0514, -8.1803, 4.77),
    ("Потусторонняя Лебедя", 20.2964, +38.0329, 4.77),
    ("Альшат", 20.3444, -12.7591, 4.77),
    ("ρ Козерога", 20.4810, -17.8137, 4.77),
    ("Ванант", 17.8364, -40.0904, 4.78),
    ("μ1 Журавля", 22.2603, -41.3467, 4.79),
    ("Зибаль", 3.2639, -8.8197, 4.80),
    ("Курси аль Джауза II", 5.0240, -7.1740, 4.80),
    ("θ1 Микроскопа", 21.3460, -40.8095, 4.80),
    ("Сит", 22.4213, +1.3774, 4.80),
    ("Садалматар", 22.6959, +29.3076, 4.80),
    ("15 Ориона", 5.1617, +15.5972, 4.81),
    ("ε Чаши", 11.4102, -10.8593, 4.81),
    ("Эльгафар", 14.4700, -2.2280, 4.81),
    ("μ Возничего", 5.2238, +38.4845, 4.82),
    ("Фафнир", 18.4331, +65.5635, 4.82),
    ("Азафи", 18.9066, +71.2972, 4.82),
    ("A2 Водолея", 23.6961, -17.8165, 4.82),
    ("ε Южной Короны", 18.9787, -37.1074, 4.83),
    ("μ Рыб", 1.5031, +6.1438, 4.84),
    ("Кума", 17.5378, +55.1730, 4.86),
    ("Аинальрами", 18.9028, -22.7448, 4.86),
    ("Аль Киладах", 19.2590, -25.2567, 4.86),
    ("Фум аль Фарас", 22.0947, +5.0585, 4.86),
    ("Адхил", 1.3723, +45.5288, 4.87),
    ("ν Кита", 2.5979, +5.5932, 4.87),
    ("Садр аль Кайтос", 2.4325, -12.2905, 4.88),
    ("ε Хамелеона", 11.9938, -78.2218, 4.88),
    ("d Стрельца", 19.2939, -18.9529, 4.88),
    ("Джишью", 7.6528, +34.5843, 4.89),
    ("ν1 Дракона", 17.5363, +55.1842, 4.89),
    ("α Микроскопа", 20.8328, -33.7797, 4.89),
    ("Зубен Элакриби", 15.0162, -8.5189, 4.91),
    ("Альракис", 17.0889, +54.4700, 4.91),
    ("Долонес", 6.4150, +49.2879, 4.92),
    ("Поларис Галактикус Бореалис", 12.8616, +27.5407, 4.93),
    ("Фелис", 9.9145, -19.0094, 4.94),
    ("Рухба", 20.5010, +48.9516, 4.94),
    ("Анва Фаркадайн", 16.2917, +75.7553, 4.95),
    ("κ Рыб", 23.4489, +1.2556, 4.95),
    ("19 Рыб", 23.7732, +3.4868, 4.95),
    ("Алькальбайн", 4.3392, +27.3508, 4.97),
    ("ψ Андромеды", 23.7672, +46.4203, 4.97),
    ("β Часов", 2.9799, -64.0713, 4.98),
    ("Трапециум", 5.5877, -5.3873, 4.98),
    ("ι Северной Короны", 16.0240, +29.8511, 4.98),
    ("Элькуруд", 6.1255, -37.2529, 5.00),
    ("Изис", 6.9352, -14.0434, 5.00),
    ("Марсик", 16.1346, +17.0470, 5.00),
    ("Феркад Минор", 15.2850, +71.8239, 5.02),
    ("χ1 Стрельца", 19.4212, -24.5086, 5.02),
    ("θ Южной Рыбы", 21.7956, -30.8983, 5.02),
    ("Тчалаван", 10.9911, +40.4303, 5.03),
    ("β Резца", 4.7010, -37.1443, 5.04),
    ("Ситула", 22.6293, -4.2281, 5.04),
    ("Плейона", 3.8198, +24.1367, 5.05),
    ("b Рыб", 23.3391, +5.3813, 5.05),
    ("δ Резца", 4.5139, -44.9537, 5.07),
    ("κ Гидры", 9.6718, -14.3323, 5.07),
    ("γ Секстанта", 9.8751, -8.1050, 5.07),
    ("ο1 Центавра", 11.5295, -59.4421, 5.07),
    ("Адфар Альдиб", 17.5327, +68.1350, 5.07),
    ("α Столовой Горы", 6.1707, -74.7530, 5.08),
    ("β Секстанта", 10.5049, -0.6370, 5.08),
    ("λ Чаши", 11.3894, -18.7800, 5.08),
    ("z2 Киля", 11.1428, -61.9472, 5.11),
    ("Аль Асфар", 18.4038, +39.5072, 5.11),
    ("ι Микроскопа", 20.8081, -43.9885, 5.11),
    ("μ Часов", 3.0602, -59.7378, 5.12),
    ("Сервантес", 17.7358, -51.8341, 5.12),
    ("Звезда Беклина", 5.5879, -5.3897, 5.13),
    ("α1 Весов", 14.8448, -15.9972, 5.15),
    ("γ1 Дельфина", 20.7775, +16.1241, 5.15),
    ("Нахн", 9.1560, +22.0454, 5.16),
    ("μ Кассиопеи", 1.1379, +54.9203, 5.17),
    ("η Чаши", 11.9336, -17.1508, 5.17),
    ("Маника", 4.9130, +11.4260, 5.18),
    ("γ Столовой Горы", 5.5314, -76.3410, 5.18),
    ("δ Секстанта", 10.4913, -2.7391, 5.19),
    ("Зубен Хакраби", 15.1104, -16.2568, 5.19),
    ("Ревати", 1.2289, +7.5754, 5.21),
    ("ζ Часов", 2.6777, -54.5499, 5.21),
    ("η Часов", 2.6234, -52.5431, 5.30),
    ("β Столовой Горы", 5.0453, -71.3143, 5.30),
    ("ι Часов", 2.7093, -50.8003, 5.40),
    ("δ1 Хамелеона", 10.7545, -80.4696, 5.46),
    ("η Столовой Горы", 4.9198, -74.9369, 5.47),
    ("η2 Южной Короны", 18.8264, -43.4341, 5.60),
    ("α1 Гончих Псов", 12.9335, +38.3149, 5.61),
    ("HIP 13949", 2.9944, +41.0329, 5.89),
]

STAR_IDX = {s[0]: s for s in STARS}
MAG_MAX  = max(s[3] for s in STARS)

# ── фигуры созвездий: (название, ((индексы звёзд ломаной), ...)) ──
CONSTELLATIONS: List[Tuple[str, Tuple[Tuple[int, ...], ...]]] = [
    ("Андромеда", (
        (61,55,225,54), (810,562,749,225,748,712,336), (712,611,414), (55,442,932,676,316),
        (611,1057),)),
    ("Насос", ((922,698,958),)),
    ("Райская Птица", ((422,990,655,446),)),
    ("Водолей", (
        (402,1005,158,164,448,343,542,375,822,351), (158,710), (164,618), (343,1024),
        (499,822,1032),)),
    ("Орёл", ((117,11,366,219,454,248,171,11,248,269),)),
    ("Жертвенник", ((234,326,393,196,557,142,141),)),
    ("Овен", ((327,49,104,456),)),
    ("Возничий", ((41,5,206,111,27,106,41,369,5,181,354),)),
    ("Волопас", ((914,109,2,312,183,282,274,81,2,401), (183,620,933,541,620),)),
    ("Резец", ((1072,846,1068,935),)),
    ("Жираф", ((837,533,681,950,798,632), (681,1011,936),)),
    ("Рак", ((682,488,977,534), (488,297),)),
    ("Гончие Псы", ((1103,663),)),
    ("Большой Пёс", ((47,0,179,37,280,22,178), (88,37), (0,783,580,566,783),)),
    ("Малый Пёс", ((7,153),)),
    ("Козерог", ((725,185,1018,598,593,395,145,357,701,570,725),)),
    ("Киль", ((202,1,28,229,120,232,253,66,39,273,32,44,66), (120,966,1080,953,482,400,232),)),
    ("Кассиопея", ((244,108,63,71,74),)),
    ("Центавр", ((466,99,470,64,75,95,276,259,53,79,198), (259,123), (20,75,10), (470,504,1075),)),
    ("Цефей", ((635,261,89,657,622,255,561,287,213,217,89), (217,287),)),
    ("Кит", ((275,1040,714,687,997,93,275,564), (376,279,51,306,272,321,376),)),
    ("Хамелеон", ((544,583,1100,662,1042,583),)),
    ("Циркуль", ((560,207,892),)),
    ("Голубь", ((435,194,105,444), (194,493),)),
    ("Волосы Вероники", ((738,651,769),)),
    ("Южная Корона", ((1033,656,586,578,946,1007,1102,967),)),
    ("Северная Корона", ((605,344,67,413,954,606,1060),)),
    ("Ворон", ((529,180,100,163,107,180),)),
    ("Чаша", ((993,1027,308,568,869,1079,553,1000,1090), (308,553),)),
    ("Южный Крест", ((18,129), (12,24),)),
    ("Лебедь", ((212,91,70,147,385,409), (19,70,464,184),)),
    ("Дельфин", ((537,338,394,1087,841,338),)),
    ("Золотая Рыба", ((680,231,381,751,972,381,999,231),)),
    ("Дракон", ((373,72,130,1035,373,188,642,204,119,524,230,346,437,417), (642,304), (188,432),)),
    ("Малый Конь", ((476,885,996),)),
    ("Эридан", (

        (126,520,480,539,165,835,290,367,460,661,873,565,358,679,638,411,500,301,617,942,678,151,579,660,307,353,8),)),
    ("Печь", ((406,854,988),)),
    ("Близнецы", ((233,148,186,816,23,16,552,286,521,43,246), (286,314),)),
    ("Журавль", ((587,284,58,594,30,58), (507,1020,886,176),)),
    ("Геркулес", (
        (377,127,133,278,629,473,654,959), (133,474), (278,201),
        (447,610,201,474,197,265,359,430), (128,127),)),
    ("Часы", ((433,1099,1097,1096,1083,1058),)),
    ("Гидра", ((250,768,719,857,603,250,190,462,465,48,582,329,420,191,298,707,169,221,830),)),
    ("Южная Гидра", ((134,224,588,563,987,146),)),
    ("Индеец", ((193,924,347,814,809,193),)),
    ("Ящерица", ((833,386,762,938,931,920,762,939,833), (931,919,608),)),
    ("Лев", ((21,277,50,96,62,242,21), (50,268,457,167),)),
    ("Малый Лев", ((901,1003,404,628,901,934),)),
    ("Заяц", ((981,362,302,98,228,209,132,318,382), (781,228,705),)),
    ("Весы", ((222,124,102,472,325,345), (124,472),)),
    ("Волк", ((505,978,313,214,110,78,260,692,249,131,264,640), (214,131),)),
    ("Рысь", ((847,766,963,672,494,416,199),)),
    ("Лира", ((759,955,4,759,645,223,293,759),)),
    ("Столовая Гора", ((1077,1092,1101,1098),)),
    ("Микроскоп", ((1046,1082,1023,1002,986,1046),)),
    ("Единорог", ((486,784,609,383,512), (609,890,801,877,976),)),
    ("Муха", ((337,554,113,182,330,429,113),)),
    ("Наугольник", ((1004,871,525,974,1004),)),
    ("Октант", ((727,599,374,727),)),
    ("Змееносец", (
        (239,380,125,59,210,418,118,215,94,86), (210,94,709,641,893,944), (125,86,226,699),)),
    ("Орион", (
        (824,800,970,856,590,9,26,969), (875,361,348,208,764,969,551,971,1026),
        (6,245,73,26,252,9,31,56), (31,29,73),)),
    ("Павлин", ((45,266,305,644,772,746,331,526,506,266,636),)),
    ("Пегас", ((702,161,87,54,137,92,630,262,295,82), (92,87,289,508,396,607),)),
    ("Персей", (
        (424,140,509,156,388,177,731,34,159,387,479,543,403,60,962,236,989,1104,60),
        (668,589,492,177), (543,575,519),)),
    ("Феникс", ((84,235,257,478,485,235,455,84),)),
    ("Живописец", ((218,910,434),)),
    ("Рыбы", (

        (980,921,1006,980,975,332,677,415,961,853,1034,1095,686,844,538,600,695,1071,360,1054,906,1055,600),
        (360,894),)),
    ("Южная Рыба", ((623,17,631,872,711,918,774,1066,918,623),)),
    ("Корма", ((202,115,973,407,243,627,138,65,32), (243,811,487,973),)),
    ("Компас", ((65,503,349,528),)),
    ("Сетка", ((241,845,940,423,241),)),
    ("Стрела", ((807,350,288), (808,350),)),
    ("Стрелец", (
        (189,35,116,136,431), (496,497,101,205,136),
        (592,792,995,956,1065,1037,52,205,116,168,35,101,240,52,384,152,1043,475,930),
        (384,294,1036,52),)),
    ("Скорпион", ((155,76,97), (76,157,15,135,77,175,335,238,40,170,83,25),)),
    ("Скульптор", ((713,957,823,796),)),
    ("Щит", ((441,643,994,983,441),)),
    ("Змея (голова)", ((341,923,573,439,341,408,103,364,118),)),
    ("Змея (хвост)", ((86,300,239,1015,216,968),)),
    ("Секстант", ((891,1074,1093,1078),)),
    ("Телец", ((166,13,256,339,389,296,27), (339,258,371,468), (371,328,704),)),
    ("Телескоп", ((929,283,577),)),
    ("Треугольник", ((263,172,532,263),)),
    ("Южный Треугольник", ((42,139,149,42),)),
    ("Тукан", ((150,515,775,649,908,925,150),)),
    ("Большая Медведица", (
        (237,36,80,85,237,33,69,38), (85,356,281,405), (356,173,187), (173,270),
        (36,340,247,399,80), (80,937,203,195), (311,203),)),
    ("Малая Медведица", ((708,1053,174,57,708,634,771,46),)),
    ("Паруса", ((44,90,292,112,436,324,68,32),)),
    ("Дева", ((540,319,463,121,793,14,558,452), (144,254,121), (793,251,653,372),)),
    ("Летучая Рыба", ((516,391,767,502,397,767,516),)),
    ("Лисичка", ((1012,852,947,979,915),)),
]

# индексы звёзд, участвующих в фигурах (рисуются независимо от предела величины)
CONS_STARS = frozenset(i for _, segs in CONSTELLATIONS for seg in segs for i in seg)


# ══════════════════════════════════════════════════════════════════════
#  ПРОКРУЧИВАЕМАЯ ОБЛАСТЬ (боковая панель «Небо», вкладка «Конфигурация»)
# ══════════════════════════════════════════════════════════════════════
def bind_wheel(widget, handler):
    """Колесо мыши на виджете и всех его потомках (Windows/macOS + X11)."""
    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(ev, handler, add="+")
    for ch in widget.winfo_children():
        bind_wheel(ch, handler)


def scrollable_area(parent, width=None, bg=C_BG):
    """Создаёт прокручиваемую область и возвращает (внутренний фрейм, финализатор).

    Финализатор надо вызвать после наполнения: он навешивает колесо мыши
    на все вложенные виджеты и подгоняет область прокрутки.
    """
    canv = Canvas(parent, bg=bg, highlightthickness=0, bd=0)
    if width:
        canv.configure(width=width)
    vsb = ttk.Scrollbar(parent, orient=VERTICAL, command=canv.yview)
    canv.configure(yscrollcommand=vsb.set)
    canv.pack(side=LEFT, fill=BOTH, expand=True)

    inner = ttk.Frame(canv)
    win = canv.create_window((0, 0), window=inner, anchor="nw")

    def fit(_=None):
        canv.configure(scrollregion=canv.bbox("all"))
        w = canv.winfo_width()
        if w > 1 and canv.itemcget(win, "width") != str(w):
            canv.itemconfigure(win, width=w)
        need = inner.winfo_reqheight() > canv.winfo_height() + 2
        if need and not vsb.winfo_ismapped():
            vsb.pack(side=RIGHT, fill=Y, before=canv)
        elif not need and vsb.winfo_ismapped():
            vsb.pack_forget()
            canv.yview_moveto(0.0)

    def wheel(e):
        if inner.winfo_reqheight() <= canv.winfo_height():
            return None
        num = getattr(e, "num", 0)
        if num == 4:
            step = -1
        elif num == 5:
            step = 1
        else:
            step = -1 if getattr(e, "delta", 0) > 0 else 1
        canv.yview_scroll(step * 2, "units")
        return "break"

    inner.bind("<Configure>", fit)
    canv.bind("<Configure>", fit)

    def finish():
        bind_wheel(canv, wheel)
        bind_wheel(inner, wheel)
        canv.after(60, fit)

    return inner, finish


# ══════════════════════════════════════════════════════════════════════
#  ВКЛАДКА «🌌 НЕБО»: интерактивная сфера / купол с горизонтом
# ══════════════════════════════════════════════════════════════════════
class SkyView:
    REFRESH_MS = 1000
    TRAIL_MAX  = 400

    C_SKY    = "#05060f"
    C_LIMB   = "#03040a"
    C_GRID   = "#1e3f5c"
    C_GRIDB  = "#12222f"
    C_HOR    = "#00c07a"
    C_GND    = "#0e2018"
    C_EQ     = "#8a5ccc"
    C_MER    = "#3a6ea5"
    C_STAR   = "#dde6ff"
    C_SNAME  = "#7f93b8"
    C_CONS   = "#263c60"
    C_CNAME  = "#3f5a86"
    C_CONSB  = "#182437"
    C_SCOPE  = "#ff4455"
    C_SCOPE2 = "#7a3040"
    C_TGT    = "#ffcc33"
    C_SUN    = "#ffcc33"
    C_MOON   = "#d8d8e8"

    def __init__(self, parent, app):
        self.app  = app
        self.root = app.root
        self._alive = True
        self._err_logged = False

        self.mode       = StringVar(value="dome")
        self.show_star  = BooleanVar(value=True)
        self.show_name  = BooleanVar(value=True)
        self.show_cons  = BooleanVar(value=True)
        self.show_cname = BooleanVar(value=True)
        self.maglim     = DoubleVar(value=4.0)
        self.invert_drag= BooleanVar(value=False)
        self.i_mag      = StringVar(value="")
        self.show_grid  = BooleanVar(value=True)
        self.show_sm    = BooleanVar(value=True)
        self.show_trail = BooleanVar(value=True)
        self.mirror     = BooleanVar(value=False)
        self.follow     = BooleanVar(value=False)
        self.lon_east   = BooleanVar(value=True)

        self.i_pos   = StringVar(value="—")
        self.i_rd    = StringVar(value="—")
        self.i_lst   = StringVar(value="—")
        self.i_site  = StringVar(value="—")
        self.i_sun   = StringVar(value="—")
        self.i_src   = StringVar(value="—")
        self.i_hover = StringVar(value="курсор вне сферы")
        self.i_pick  = StringVar(value="точка не выбрана")

        self.zoom = 1.0
        self.pan  = [0.0, 0.0]
        self.cam_az, self.cam_alt = 180.0, 35.0

        self._drag = None
        self._cam_basis = self._calc_basis()
        self._trail = collections.deque(maxlen=self.TRAIL_MAX)
        self._pick = None
        self._stars_xy = []
        self._ctx = {}
        self._fpc = None          # кэш параметров кадра (геометрия + режим)
        self._pos = {}            # индекс звезды → (x, y, alt, az, видима)
        self._nstars = 0
        self._maglast = 4.0

        self._build(parent)
        self.root.after(400, self._tick)

    # ─── интерфейс ───────────────────────────────────────────────────
    def _build(self, p):
        wrap = ttk.Frame(p); wrap.pack(fill=BOTH, expand=True)

        sidebox = ttk.Frame(wrap, width=284)
        sidebox.pack(side=RIGHT, fill=Y, padx=(0, 6), pady=6)
        sidebox.pack_propagate(False)
        side, side_done = scrollable_area(sidebox)
        left = ttk.Frame(wrap)
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=6, pady=6)

        self.canvas = Canvas(left, bg=self.C_SKY, highlightthickness=1,
                             highlightbackground=C_BG3, bd=0)
        self.canvas.pack(fill=BOTH, expand=True)
        self.canvas.bind("<Configure>",        lambda e: self._redraw())
        self.canvas.bind("<ButtonPress-1>",    self._on_press)
        self.canvas.bind("<B1-Motion>",        self._on_drag)
        self.canvas.bind("<ButtonRelease-1>",  self._on_release)
        self.canvas.bind("<Motion>",           self._on_move)
        self.canvas.bind("<Leave>",            lambda e: self.i_hover.set("курсор вне сферы"))
        self.canvas.bind("<MouseWheel>",       self._on_wheel)
        self.canvas.bind("<Button-4>",         lambda e: self._zoom_by(1.15))
        self.canvas.bind("<Button-5>",         lambda e: self._zoom_by(1 / 1.15))
        self.canvas.bind("<Double-Button-1>",  lambda e: self._reset_view())
        self.canvas.bind("<Visibility>",       lambda e: self._redraw())
        self.canvas.bind("<Map>",              lambda e: self._redraw())

        # ── режим ────────────────────────────────────────────────────
        mf = ttk.LabelFrame(side, text=" 👁  Режим "); mf.pack(fill=X)
        for txt, val in [("🗺  Купол (вид сверху)", "dome"), ("🌐  3D-сфера (вращение)", "sphere")]:
            ttk.Radiobutton(mf, text=txt, value=val, variable=self.mode,
                            command=self._reset_view).pack(anchor="w", padx=8)
        bf = ttk.Frame(mf); bf.pack(fill=X, padx=6, pady=(2, 4))
        ttk.Button(bf, text="⟳ Сброс", command=self._reset_view).pack(side=LEFT, padx=2)
        ttk.Button(bf, text="🔍+", width=4, command=lambda: self._zoom_by(1.25)).pack(side=LEFT, padx=2)
        ttk.Button(bf, text="🔍−", width=4, command=lambda: self._zoom_by(1 / 1.25)).pack(side=LEFT, padx=2)
        ttk.Checkbutton(mf, text="🎯 Следить за трубой (3D)",
                        variable=self.follow).pack(anchor="w", padx=8)
        ttk.Checkbutton(mf, text="🖱 Обратить вращение мышью",
                        variable=self.invert_drag).pack(anchor="w", padx=8, pady=(0, 4))

        # ── слои ─────────────────────────────────────────────────────
        lf = ttk.LabelFrame(side, text=" 🗂  Показывать "); lf.pack(fill=X, pady=(4, 0))
        for txt, var in [("Сетка высот/азимутов", self.show_grid),
                         ("Звёзды",               self.show_star),
                         ("Названия звёзд",       self.show_name),
                         ("Линии созвездий",      self.show_cons),
                         ("Названия созвездий",   self.show_cname),
                         ("Солнце и Луна",        self.show_sm),
                         ("След трубы",           self.show_trail),
                         ("Зеркально (вид с земли)", self.mirror)]:
            ttk.Checkbutton(lf, text=txt, variable=var,
                            command=self._redraw).pack(anchor="w", padx=8)

        mg = ttk.Frame(lf); mg.pack(fill=X, padx=8, pady=(4, 0))
        Label(mg, textvariable=self.i_mag, bg=C_BG, fg=C_DIM, font=("Segoe UI", 8),
              anchor="w", justify=LEFT, wraplength=240).pack(fill=X)
        ttk.Scale(lf, from_=2.0, to=4.5, variable=self.maglim,
                  command=self._on_maglim).pack(fill=X, padx=8, pady=(0, 2))

        ttk.Button(lf, text="🧹 Очистить след", command=self._clear_trail).pack(fill=X, padx=8, pady=(2, 4))

        # ── данные ───────────────────────────────────────────────────
        inf = ttk.LabelFrame(side, text=" 🔭  Куда смотрит труба "); inf.pack(fill=X, pady=(4, 0))
        for var, col in [(self.i_pos, C_GREEN), (self.i_rd, C_ACC)]:
            Label(inf, textvariable=var, bg=C_BG, fg=col, font=("Consolas", 9),
                  anchor="w", justify=LEFT).pack(fill=X, padx=8, pady=1)
        for var in (self.i_lst, self.i_site, self.i_sun, self.i_src):
            Label(inf, textvariable=var, bg=C_BG, fg=C_DIM, font=("Segoe UI", 8),
                  anchor="w", justify=LEFT, wraplength=240).pack(fill=X, padx=8, pady=1)
        ttk.Checkbutton(inf, text="Долгота: восток «+»", variable=self.lon_east,
                        command=self._redraw).pack(anchor="w", padx=8, pady=(2, 6))

        # ── выбор точки ──────────────────────────────────────────────
        pf = ttk.LabelFrame(side, text=" 🖱  Точка под курсором / выбор "); pf.pack(fill=X, pady=(4, 0))
        Label(pf, textvariable=self.i_hover, bg=C_BG, fg=C_YEL, font=("Consolas", 8),
              anchor="w", justify=LEFT, wraplength=240).pack(fill=X, padx=8, pady=2)
        Label(pf, textvariable=self.i_pick, bg=C_BG, fg=C_ORG, font=("Consolas", 8),
              anchor="w", justify=LEFT, wraplength=240).pack(fill=X, padx=8, pady=2)
        ttk.Button(pf, text="📌 В поля GoTo (без наведения)",
                   command=self._pick_to_fields).pack(fill=X, padx=8, pady=2)
        ttk.Button(pf, text="🎯 Навестись на точку", style="Accent.TButton",
                   command=self._pick_goto).pack(fill=X, padx=8, pady=(0, 6))

        Label(side, text="ЛКМ — выбрать точку/звезду · перетаскивание — вращение\n"
                         "(3D) или сдвиг (купол) · колесо — зум · 2×клик — сброс",
              bg=C_BG, fg=C_DIM, font=("Segoe UI", 8),
              justify=LEFT, anchor="w").pack(fill=X, pady=(6, 2))

        side_done()   # колесо мыши + область прокрутки для всей панели

    # ─── жизненный цикл ──────────────────────────────────────────────
    def stop(self):
        self._alive = False

    def _tick(self):
        if not self._alive:
            return
        try:
            # не тратим CPU, пока вкладка «Небо» скрыта
            if self.canvas.winfo_ismapped():
                self._redraw()
        except Exception as e:
            if not self._err_logged:
                self._err_logged = True
                try: self.app._log(f"⚠ Небо: ошибка отрисовки: {e}", "err")
                except Exception: pass
        self.root.after(self.REFRESH_MS, self._tick)

    # ─── исходные данные ─────────────────────────────────────────────
    def _context(self) -> dict:
        app = self.app
        lat = _sex(app.v_lat.get()); lat_src = "монтировка :Gt#"
        if lat is None:
            lat = _sex(app.new_lat.get()); lat_src = "поле «Сайт»"
        if lat is None:
            lat, lat_src = 55.75, "по умолчанию"
        lon = _sex(app.v_lon.get()); lon_src = "монтировка :Gg#"
        if lon is None:
            lon = _sex(app.new_lon.get()); lon_src = "поле «Сайт»"
        if lon is None:
            lon, lon_src = 37.62, "по умолчанию"
        if not self.lon_east.get():
            lon = -lon

        now = datetime.datetime.now(datetime.timezone.utc)
        lst = _sex(app.v_sid.get()); lst_src = "монтировка :GS#"
        if lst is None:
            lst = lst_hours(now, lon); lst_src = "расчёт по часам ПК"

        alt = _sex(app.v_alt.get()); az = _sex(app.v_az.get())
        ra  = _sex(app.v_ra.get());  dec = _sex(app.v_dec.get())
        pos_src = "монтировка :GA#/:GZ#"
        if alt is None or az is None:
            if ra is not None and dec is not None:
                alt, az = radec_to_altaz(ra, dec, lst, lat)
                pos_src = "расчёт из RA/Dec"
            else:
                pos_src = "нет данных"
        if (ra is None or dec is None) and alt is not None and az is not None:
            ra, dec = altaz_to_radec(alt, az, lst, lat)

        tra = _sex(app.t_ra.get()); tdec = _sex(app.t_dec.get())
        talt = taz = None
        if tra is not None and tdec is not None:
            talt, taz = radec_to_altaz(tra, tdec, lst, lat)

        return dict(lat=lat, lon=lon, lst=lst, now=now,
                    alt=alt, az=az, ra=ra, dec=dec,
                    tra=tra, tdec=tdec, talt=talt, taz=taz,
                    lat_src=lat_src, lon_src=lon_src, lst_src=lst_src, pos_src=pos_src)

    # ─── проекция ────────────────────────────────────────────────────
    def _calc_basis(self):
        c = _vec3(self.cam_alt, self.cam_az)
        f = (-c[0], -c[1], -c[2])
        r = _cross(f, (0.0, 0.0, 1.0))
        if _len3(r) < 1e-6:
            r = _cross(f, (0.0, 1.0, 0.0))
        r = _unit(r)
        u = _unit(_cross(r, f))
        return r, u, c

    def _fparams(self):
        """(сфера?, зеркало, cx, cy, R, базис) — считается один раз на кадр."""
        if self._fpc is None:
            w = max(self.canvas.winfo_width(), 20)
            h = max(self.canvas.winfo_height(), 20)
            rad = max(30.0, (min(w, h) / 2.0 - 34.0) * self.zoom)
            self._fpc = (self.mode.get() == "sphere",
                         -1.0 if self.mirror.get() else 1.0,
                         w / 2.0 + self.pan[0], h / 2.0 + self.pan[1], rad,
                         self._cam_basis)
        return self._fpc

    def _geom(self):
        p = self._fparams()
        return p[2], p[3], p[4]

    def _proj(self, alt, az):
        """(alt, az) → (x, y, видима_ли_точка)"""
        sphere, k, cx, cy, R, basis = self._fparams()
        if not sphere:
            rr = R * (90.0 - alt) / 90.0
            a = math.radians(az)
            return cx + k * rr * math.sin(a), cy - rr * math.cos(a), (alt >= 0.0)
        r, u, c = basis
        p = _vec3(alt, az)
        x = p[0]*r[0] + p[1]*r[1] + p[2]*r[2]
        y = p[0]*u[0] + p[1]*u[1] + p[2]*u[2]
        d = p[0]*c[0] + p[1]*c[1] + p[2]*c[2]
        return cx + R * x, cy - R * y, (d >= 0.0)

    def _unproj(self, sx, sy):
        cx, cy, R = self._geom()
        if self.mode.get() == "dome":
            k = -1.0 if self.mirror.get() else 1.0
            dx = (sx - cx) * k; dy = cy - sy
            rr = math.hypot(dx, dy)
            alt = 90.0 - 90.0 * rr / R
            if alt < -1.0:
                return None
            az = math.degrees(math.atan2(dx, dy)) % 360.0
            return alt, az
        r, u, c = self._cam_basis
        x = (sx - cx) / R; y = (cy - sy) / R
        s = x * x + y * y
        if s > 1.0:
            return None
        d = math.sqrt(max(0.0, 1.0 - s))
        p = (x*r[0] + y*u[0] + d*c[0],
             x*r[1] + y*u[1] + d*c[1],
             x*r[2] + y*u[2] + d*c[2])
        alt = math.degrees(math.asin(max(-1.0, min(1.0, p[2]))))
        az = math.degrees(math.atan2(p[0], p[1])) % 360.0
        return alt, az

    def _curve(self, samples, color, width=1, dash=None, back=None):
        """Ломаная по списку (alt, az) с учётом видимости."""
        sphere = (self.mode.get() == "sphere")
        run = []
        st = {"front": None}

        kw = {"width": width}
        if dash:
            kw["dash"] = dash

        def flush():
            if len(run) >= 4:
                col = color if (st["front"] or not sphere) else back
                if col:
                    self.canvas.create_line(*run, fill=col, **kw)
            del run[:]

        for alt, az in samples:
            if not sphere and alt < -0.3:
                flush(); st["front"] = None; continue
            x, y, front = self._proj(alt, az)
            if st["front"] is None:
                st["front"] = front
            elif front != st["front"]:
                run.extend([x, y]); flush(); st["front"] = front
            run.extend([x, y])
        flush()

    # ─── отрисовка ───────────────────────────────────────────────────
    def _redraw(self):
        if not self._alive:
            return
        c = self.canvas
        w = c.winfo_width(); h = c.winfo_height()
        if w < 40 or h < 40:
            return
        ctx = self._context()
        self._ctx = ctx
        sphere = (self.mode.get() == "sphere")

        if sphere and self.follow.get() and ctx["alt"] is not None:
            self.cam_az, self.cam_alt = ctx["az"], max(-89.0, min(89.0, ctx["alt"]))
        self._cam_basis = self._calc_basis()
        self._fpc = None                      # геометрия/режим кадра — заново

        c.delete("all")
        cx, cy, R = self._geom()
        self._calc_positions(ctx)

        # фон
        if sphere:
            c.create_oval(cx - R, cy - R, cx + R, cy + R,
                          fill=self.C_LIMB, outline=self.C_GRID, width=1)
            hor = [(0.0, a) for a in range(0, 361, 3)]
            pts = []
            for alt, az in hor:
                x, y, _ = self._proj(alt, az); pts.extend([x, y])
            if len(pts) >= 6:
                c.create_polygon(*pts, fill=self.C_GND, outline="", stipple="gray50")
        else:
            c.create_oval(cx - R, cy - R, cx + R, cy + R,
                          fill=self.C_LIMB, outline="", width=0)

        if self.show_grid.get():
            self._draw_grid(ctx)
        self._draw_equator(ctx)
        if self.show_cons.get():
            self._draw_constellations(ctx)
        if self.show_star.get():
            self._draw_stars(ctx)
        if self.show_sm.get():
            self._draw_sun_moon(ctx)

        # горизонт поверх всего
        self._curve([(0.0, a) for a in range(0, 361, 2)],
                    self.C_HOR, width=2, back="#0a5540")
        self._draw_cardinals(ctx)

        if self.show_trail.get():
            self._draw_trail()
        self._draw_target(ctx)
        self._draw_pick()
        self._draw_scope(ctx)
        self._draw_hud(ctx)
        self._update_info(ctx)

    def _draw_grid(self, ctx):
        # круги равных высот
        for alt in (15, 30, 45, 60, 75):
            col = self.C_GRID if alt in (30, 60) else self.C_GRIDB
            self._curve([(float(alt), a) for a in range(0, 361, 3)],
                        col, width=1, back=self.C_GRIDB)
        # радиальные линии азимутов
        for az in range(0, 360, 30):
            col = self.C_MER if az in (0, 180) else self.C_GRIDB
            wid = 1
            rng = range(-90, 91, 3) if self.mode.get() == "sphere" else range(0, 91, 3)
            self._curve([(float(a), float(az)) for a in rng], col, width=wid,
                        back=self.C_GRIDB)
        # зенит
        x, y, front = self._proj(90.0, 0.0)
        if front or self.mode.get() == "dome":
            self.canvas.create_line(x - 5, y, x + 5, y, fill=self.C_GRID)
            self.canvas.create_line(x, y - 5, x, y + 5, fill=self.C_GRID)
            self.canvas.create_text(x + 8, y - 7, text="зенит", anchor="w",
                                    fill=self.C_GRID, font=("Segoe UI", 7))

    def _draw_equator(self, ctx):
        lat, lst = ctx["lat"], ctx["lst"]
        # небесный экватор
        pts = []
        for hh in range(0, 361, 3):
            alt, az = radec_to_altaz(lst - hh / 15.0, 0.0, lst, lat)
            pts.append((alt, az))
        self._curve(pts, self.C_EQ, width=1, dash=(4, 4), back="#3a2a52")
        # полюс мира
        palt = abs(lat)
        paz = 0.0 if lat >= 0 else 180.0
        x, y, front = self._proj(palt, paz)
        if front or self.mode.get() == "dome":
            self.canvas.create_oval(x - 4, y - 4, x + 4, y + 4,
                                    outline=self.C_EQ, width=1)
            self.canvas.create_text(x + 7, y, text="полюс", anchor="w",
                                    fill=self.C_EQ, font=("Segoe UI", 7))

    def _mag_limit(self) -> float:
        """Предел зв. величины: заданный вручную + добавка от увеличения."""
        try:
            base = float(self.maglim.get())
        except Exception:
            base = 4.0
        bonus = max(0.0, min(1.6, 2.2 * math.log10(max(1.0, self.zoom))))
        return min(MAG_MAX, base + bonus)

    def _calc_positions(self, ctx):
        """alt/az и экранные координаты нужных звёзд — один раз на кадр."""
        self._pos = pos = {}
        if not (self.show_star.get() or self.show_cons.get()):
            self._nstars = 0
            return
        lat, lst = ctx["lat"], ctx["lst"]
        lim = self._mag_limit()
        cons = self.show_cons.get()
        stars = self.show_star.get()
        sphere, k, cx, cy, R, basis = self._fparams()
        (rv, uv, cv) = basis
        latr = math.radians(lat)
        sla, cla = math.sin(latr), math.cos(latr)
        rad, deg, sin, cos, asin, atan2 = (math.radians, math.degrees, math.sin,
                                           math.cos, math.asin, math.atan2)
        kdome = R / 90.0
        for i, (nm, ra, dec, mag) in enumerate(STARS):
            if not ((stars and mag <= lim) or (cons and i in CONS_STARS)):
                continue
            # экваториальные → горизонтальные
            H = rad((lst - ra) * 15.0)
            dr = rad(dec)
            sd, cd = sin(dr), cos(dr)
            sh, ch = sin(H), cos(H)
            salt = sd * sla + cd * cla * ch
            salt = 1.0 if salt > 1.0 else (-1.0 if salt < -1.0 else salt)
            alt = deg(asin(salt))
            if not sphere and alt < 0.0:
                continue
            az = deg(atan2(-cd * sh, sd * cla - cd * sla * ch)) % 360.0
            # проекция
            if sphere:
                ca = cos(rad(alt))
                px, py, pz = ca * sin(rad(az)), ca * cos(rad(az)), sin(rad(alt))
                d = px * cv[0] + py * cv[1] + pz * cv[2]
                if d < 0.0:
                    continue
                x = cx + R * (px * rv[0] + py * rv[1] + pz * rv[2])
                y = cy - R * (px * uv[0] + py * uv[1] + pz * uv[2])
            else:
                rr = kdome * (90.0 - alt)
                a = rad(az)
                x = cx + k * rr * sin(a)
                y = cy - rr * cos(a)
            pos[i] = (x, y, alt, az, mag <= lim)
        self._nstars = sum(1 for v in pos.values() if v[4])

    def _draw_constellations(self, ctx):
        line = self.canvas.create_line
        col, colb = self.C_CONS, self.C_CONSB
        pos = self._pos
        labels = self.show_cname.get()
        for name, segs in CONSTELLATIONS:
            xs = ys = 0.0; n = 0
            x0 = y0 = 1e9; x1 = y1 = -1e9
            for seg in segs:
                prev = None
                for i in seg:
                    p = pos.get(i)
                    if p is None:
                        prev = None; continue
                    if prev is not None:
                        c = col if (p[2] >= 0.0 or prev[2] >= 0.0) else colb
                        line(prev[0], prev[1], p[0], p[1], fill=c, width=1)
                    prev = p
                    xs += p[0]; ys += p[1]; n += 1
                    if p[0] < x0: x0 = p[0]
                    if p[0] > x1: x1 = p[0]
                    if p[1] < y0: y0 = p[1]
                    if p[1] > y1: y1 = p[1]
            if labels and n >= 3 and max(x1 - x0, y1 - y0) >= 45.0:
                self.canvas.create_text(xs / n, ys / n, text=name, anchor="center",
                                        fill=self.C_CNAME, font=("Segoe UI", 8, "italic"))

    def _draw_stars(self, ctx):
        c = self.canvas
        self._stars_xy = xy = []
        lim = self._mag_limit()
        namelim = min(4.2, 2.1 + max(0.0, 3.4 * math.log10(max(1.0, self.zoom))))
        names = self.show_name.get()
        bright, dim, sname = self.C_STAR, "#3d3d58", self.C_SNAME
        oval, text = c.create_oval, c.create_text
        for i, (x, y, alt, az, vis) in self._pos.items():
            if not vis:
                continue
            nm, ra, dec, mag = STARS[i]
            r = 3.6 - 0.62 * mag
            if r < 1.0:
                r = 1.0
            if alt >= 0.0:
                col = bright
            else:
                col = dim; r *= 0.7
            oval(x - r, y - r, x + r, y + r, fill=col, outline="")
            xy.append((x, y, nm, ra, dec, alt, az))
            if names and mag <= namelim and alt > 1.0:
                text(x + r + 3, y, text=nm, anchor="w", fill=sname,
                     font=("Segoe UI", 7))

    def _draw_sun_moon(self, ctx):
        lat, lst, now = ctx["lat"], ctx["lst"], ctx["now"]
        sphere = (self.mode.get() == "sphere")
        for ra, dec, col, sym, txt, rad in (
                sun_radec(now)  + (self.C_SUN,  "☉", "Солнце", 8),
                moon_radec(now) + (self.C_MOON, "☾", "Луна",   7)):
            alt, az = radec_to_altaz(ra, dec, lst, lat)
            if not sphere and alt < -2.0:
                continue
            x, y, front = self._proj(alt, az)
            if sphere and not front:
                continue
            fill = col if alt >= 0 else ""
            self.canvas.create_oval(x - rad, y - rad, x + rad, y + rad,
                                    fill=fill, outline=col, width=1)
            self.canvas.create_text(x, y + rad + 8, text=f"{sym} {txt}",
                                    fill=col, font=("Segoe UI", 7))

    def _draw_trail(self):
        if len(self._trail) < 2:
            return
        self._curve(list(self._trail), "#66303c", width=1, back="#3a1c22")

    def _draw_target(self, ctx):
        alt, az = ctx["talt"], ctx["taz"]
        if alt is None:
            return
        if self.mode.get() == "dome" and alt < 0:
            return
        x, y, front = self._proj(alt, az)
        if self.mode.get() == "sphere" and not front:
            return
        c = self.canvas
        c.create_oval(x - 8, y - 8, x + 8, y + 8, outline=self.C_TGT, width=1, dash=(3, 3))
        c.create_line(x - 12, y, x + 12, y, fill=self.C_TGT, dash=(2, 3))
        c.create_line(x, y - 12, x, y + 12, fill=self.C_TGT, dash=(2, 3))
        c.create_text(x + 13, y + 12, text=f"цель {fmt_h(ctx['tra'])}", anchor="w",
                      fill=self.C_TGT, font=("Segoe UI", 7))

    def _draw_scope(self, ctx):
        alt, az = ctx["alt"], ctx["az"]
        if alt is None or az is None:
            return
        # накопление следа
        if not self._trail or abs(self._trail[-1][0] - alt) > 0.03 or \
           abs(self._trail[-1][1] - az) > 0.03:
            self._trail.append((alt, az))

        below = alt < 0.0
        dome = (self.mode.get() == "dome")
        if dome and below:
            x, y, front = self._proj(0.0, az)
        else:
            x, y, front = self._proj(alt, az)
        col = self.C_SCOPE if not below else self.C_SCOPE2
        c = self.canvas
        if not dome:
            cx, cy, R = self._geom()
            c.create_line(cx, cy, x, y, fill=col, dash=(3, 4))
            if not front:
                col = self.C_SCOPE2
        c.create_oval(x - 11, y - 11, x + 11, y + 11, outline=col, width=2)
        for dx, dy in ((-19, 0), (19, 0), (0, -19), (0, 19)):
            c.create_line(x + dx * 0.42, y + dy * 0.42, x + dx, y + dy, fill=col, width=2)
        c.create_oval(x - 1.5, y - 1.5, x + 1.5, y + 1.5, fill=col, outline="")
        txt = f"🔭 {alt:+.1f}° / {az:.1f}°" + ("  ⚠ под горизонтом" if below else "")
        c.create_text(x + 14, y - 16, text=txt, anchor="w", fill=col,
                      font=("Segoe UI", 8, "bold"))

    def _draw_pick(self):
        if not self._pick:
            return
        alt, az = self._pick["alt"], self._pick["az"]
        if self.mode.get() == "dome" and alt < 0:
            return
        x, y, front = self._proj(alt, az)
        if self.mode.get() == "sphere" and not front:
            return
        self.canvas.create_oval(x - 13, y - 13, x + 13, y + 13,
                                outline="#ffffff", width=1, dash=(2, 3))
        self.canvas.create_text(x, y - 17, text=self._pick["name"],
                                fill="#ffffff", font=("Segoe UI", 7))

    def _draw_cardinals(self, ctx):
        cx, cy, R = self._geom()
        for az, name in ((0, "С"), (90, "В"), (180, "Ю"), (270, "З")):
            x, y, front = self._proj(0.0, float(az))
            if self.mode.get() == "dome":
                k = -1.0 if self.mirror.get() else 1.0
                a = math.radians(az)
                x = cx + k * (R + 14) * math.sin(a)
                y = cy - (R + 14) * math.cos(a)
            elif not front:
                continue
            self.canvas.create_text(x, y, text=name, fill=self.C_HOR,
                                    font=("Segoe UI", 10, "bold"))

    def _draw_hud(self, ctx):
        c = self.canvas
        loc = self.app.v_ltime.get()
        txt = (f"LST {fmt_h(ctx['lst'])}   местное {loc}   "
               f"φ {ctx['lat']:+.2f}°  λ {ctx['lon']:+.2f}°")
        t1 = c.create_text(10, 12, text=txt, anchor="w",
                           fill=C_DIM, font=("Consolas", 8))
        m = "3D-сфера" if self.mode.get() == "sphere" else "купол (вид сверху)"
        extra = f"   камера: az {self.cam_az:.0f}° alt {self.cam_alt:.0f}°" \
                if self.mode.get() == "sphere" else ""
        lim = self._mag_limit()
        t2 = c.create_text(10, 26,
                           text=f"режим: {m}   зум ×{self.zoom:.2f}   "
                                f"звёзд {self._nstars} до {lim:.1f}ᵐ{extra}",
                           anchor="w", fill=C_DIM, font=("Consolas", 8))
        # подложка, иначе на плотном небе текст сливается с подписями звёзд
        b1, b2 = c.bbox(t1), c.bbox(t2)
        if b1 and b2:
            bg = c.create_rectangle(min(b1[0], b2[0]) - 5, min(b1[1], b2[1]) - 3,
                                    max(b1[2], b2[2]) + 5, max(b1[3], b2[3]) + 3,
                                    fill=self.C_SKY, outline=self.C_GRIDB)
            c.tag_lower(bg, t1)
        base = float(self.maglim.get())
        rng = f"{base:.1f}→{lim:.1f}" if lim - base > 0.05 else f"{base:.1f}"
        self.i_mag.set(f"Предел {rng}ᵐ · видно звёзд: {self._nstars}")

    def _update_info(self, ctx):
        if ctx["alt"] is None:
            self.i_pos.set("Alt/Az: нет данных")
            self.i_rd.set("RA/Dec: нет данных")
        else:
            self.i_pos.set(f"Alt {ctx['alt']:+7.2f}°   Az {ctx['az']:7.2f}°")
            self.i_rd.set(f"RA  {fmt_h(ctx['ra'])}   Dec {fmt_d(ctx['dec'])}")
        self.i_lst.set(f"LST: {fmt_h(ctx['lst'])}  ({ctx['lst_src']})")
        self.i_site.set(f"Сайт: φ {ctx['lat']:+.4f}° ({ctx['lat_src']}), "
                        f"λ {ctx['lon']:+.4f}° ({ctx['lon_src']})")
        salt, _ = radec_to_altaz(*sun_radec(ctx["now"]), ctx["lst"], ctx["lat"])
        if salt > 0:      st = "🌞 день"
        elif salt > -6:   st = "🌇 гражданские сумерки"
        elif salt > -12:  st = "🌆 навигационные сумерки"
        elif salt > -18:  st = "🌃 астрономические сумерки"
        else:             st = "🌌 ночь"
        self.i_sun.set(f"Солнце: {salt:+.1f}° — {st}")
        self.i_src.set(f"Положение: {ctx['pos_src']}")

    # ─── мышь ────────────────────────────────────────────────────────
    def _on_press(self, e):
        self._drag = (e.x, e.y, self.cam_az, self.cam_alt,
                      self.pan[0], self.pan[1], 0.0)

    def _on_drag(self, e):
        if not self._drag:
            return
        x0, y0, az0, alt0, px0, py0, moved = self._drag
        dx, dy = e.x - x0, e.y - y0
        self._drag = (x0, y0, az0, alt0, px0, py0, max(moved, abs(dx) + abs(dy)))
        if self.mode.get() == "sphere":
            self.follow.set(False)
            # «схватить и потянуть»: небо едет за курсором в обе стороны
            k = -1.0 if self.invert_drag.get() else 1.0
            self.cam_az = (az0 + k * dx * 0.4) % 360.0
            self.cam_alt = max(-89.0, min(89.0, alt0 + k * dy * 0.4))
        else:
            self.pan[0] = px0 + dx
            self.pan[1] = py0 + dy
        self._redraw()

    def _on_release(self, e):
        if self._drag and self._drag[6] < 5:
            self._select(e.x, e.y)
        self._drag = None

    def _on_move(self, e):
        p = self._unproj(e.x, e.y)
        if p is None:
            self.i_hover.set("курсор вне сферы")
            return
        alt, az = p
        ctx = self._ctx or self._context()
        ra, dec = altaz_to_radec(alt, az, ctx["lst"], ctx["lat"])
        self.i_hover.set(f"Alt {alt:+6.2f}°  Az {az:6.2f}°\n"
                         f"RA {fmt_h(ra)}  Dec {fmt_d(dec)}")

    def _on_wheel(self, e):
        self._zoom_by(1.15 if e.delta > 0 else 1 / 1.15)

    def _on_maglim(self, _=None):
        try:
            v = round(float(self.maglim.get()) * 4.0) / 4.0
        except Exception:
            return
        if abs(v - self._maglast) < 0.01:
            return
        self._maglast = v
        self.maglim.set(v)
        self._redraw()

    def _zoom_by(self, k):
        self.zoom = max(0.4, min(6.0, self.zoom * k))
        self._redraw()

    def _reset_view(self):
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.cam_az, self.cam_alt = 180.0, 35.0
        self._redraw()

    def _clear_trail(self):
        self._trail.clear()
        self._redraw()

    def _select(self, sx, sy):
        # сначала пробуем «прилипнуть» к звезде
        best, bd = None, 15.0
        for x, y, nm, ra, dec, alt, az in self._stars_xy:
            d = math.hypot(x - sx, y - sy)
            if d < bd:
                best, bd = (nm, ra, dec, alt, az), d
        ctx = self._ctx or self._context()
        if best:
            nm, ra, dec, alt, az = best
            self._pick = dict(name=nm, ra=ra, dec=dec, alt=alt, az=az)
            self.i_pick.set(f"⭐ {nm}\nRA {fmt_h(ra)}  Dec {fmt_d(dec)}\n"
                            f"Alt {alt:+.2f}°  Az {az:.2f}°")
        else:
            p = self._unproj(sx, sy)
            if p is None:
                self.i_pick.set("точка не выбрана")
                self._pick = None
                self._redraw()
                return
            alt, az = p
            ra, dec = altaz_to_radec(alt, az, ctx["lst"], ctx["lat"])
            self._pick = dict(name="точка неба", ra=ra, dec=dec, alt=alt, az=az)
            self.i_pick.set(f"📍 точка неба\nRA {fmt_h(ra)}  Dec {fmt_d(dec)}\n"
                            f"Alt {alt:+.2f}°  Az {az:.2f}°")
        self._redraw()

    # ─── связь с GoTo ────────────────────────────────────────────────
    def _pick_fields(self) -> bool:
        if not self._pick:
            messagebox.showinfo("Точка не выбрана",
                                "Щёлкните по небу или по звезде на карте.")
            return False
        ra, dec = self._pick["ra"], self._pick["dec"]
        self.app.t_ra.set(fmt_h(ra))
        d = fmt_d(dec)
        self.app.t_dec.set(d.replace("°", ":").replace("'", ":").replace('"', ""))
        self.app.t_alt.set(fmt_d(self._pick["alt"]).replace("°", ":").replace("'", ":").replace('"', ""))
        self.app.t_az.set(fmt_d(self._pick["az"], width=3).replace("°", ":").replace("'", ":").replace('"', "").lstrip("+"))
        return True

    def _pick_to_fields(self):
        if self._pick_fields():
            self.app._log(f"📌 Цель из карты неба: {self._pick['name']} → "
                          f"{self.app.t_ra.get()} / {self.app.t_dec.get()}", "cfg")

    def _pick_goto(self):
        if not self._pick_fields():
            return
        if not self.app._running:
            messagebox.showwarning("Нет подключения", "Сначала подключитесь к контроллеру.")
            return
        if self._pick["alt"] < 0:
            messagebox.showwarning("Под горизонтом",
                                   "Выбранная точка ниже горизонта — наведение отменено.")
            return
        if messagebox.askyesno(
                "Подтверждение наведения",
                f"Навести телескоп на «{self._pick['name']}»?\n\n"
                f"RA  {self.app.t_ra.get()}\nDec {self.app.t_dec.get()}\n"
                f"Alt {self._pick['alt']:+.1f}°   Az {self._pick['az']:.1f}°",
                icon="warning"):
            self.app._goto_radec()


# ──────────────────────────────────────────────────────────────────────
#  ПРИЛОЖЕНИЕ
# ──────────────────────────────────────────────────────────────────────
class OnStepApp:
    BAUD_RATES = [115200, 57600, 38400, 9600]

    def __init__(self, root: Tk):
        self.root = root
        self.root.title("OnStep Controller v2.6.1  —  OnStep/OnStepX")
        self.root.protocol("WM_DELETE_WINDOW", self._on_closing)
        self.root.geometry("1140x840"); self.root.minsize(980, 680)
        self.root.configure(bg=C_BG)

        self._transport: Optional[Transport] = None
        self._transport_lock = threading.Lock()
        self._running  = False
        self._gui_q: queue.Queue = queue.Queue()

        self._acks: collections.deque = collections.deque()   # ждём ответ «1»/«0»
        self._cq: collections.deque = collections.deque()
        self._cq_active_tag: str   = ""
        self._cq_sent_at:   float  = 0.0
        self._cq_paused:    bool   = False
        self._cq_total:     int    = 0
        self._poll_count:   int    = 0
        self.sky: Optional[SkyView] = None

        self._apply_theme()
        self._init_vars()
        self._build_ui()
        self._refresh_ports()
        self.on_mode_change()
        self.root.after(50, self._drain_q)
        self.root.after(300, self._cq_watchdog)

    # ─── ТЕМА ────────────────────────────────────────────────────────
    def _apply_theme(self):
        s = ttk.Style()
        try: s.theme_use("clam")
        except: pass
        base = dict(background=C_BG, foreground=C_FG, fieldbackground=C_BG2,
                    troughcolor=C_BG3, selectbackground=C_BG3, selectforeground=C_FG,
                    bordercolor=C_BG3, darkcolor=C_BG, lightcolor=C_BG2)
        s.configure(".", **base)
        for n, ex in [
            ("TFrame",{}),("TLabel",{"font":("Segoe UI",9)}),
            ("Dim.TLabel",  {"foreground":C_DIM,"font":("Segoe UI",9)}),
            ("Head.TLabel", {"foreground":C_ACC,"font":("Segoe UI",10,"bold")}),
            ("Val.TLabel",  {"foreground":C_GREEN,"font":("Consolas",11,"bold")}),
            ("Stat.TLabel", {"foreground":C_YEL,"font":("Segoe UI",9,"bold")}),
            ("Warn.TLabel", {"foreground":C_ORG,"font":("Segoe UI",9,"bold")}),
        ]:
            s.configure(n, **{**base, **ex})
        s.configure("TButton", background=C_BG3, foreground=C_FG, relief="flat",
                    padding=(6,3), font=("Segoe UI",9))
        s.map("TButton", background=[("active",C_ACC),("pressed",C_BG2)],
              foreground=[("active","#fff")])
        for n,bg,fg in [("Accent.TButton","#005588","#fff"),
                         ("Danger.TButton","#550011",C_RED),
                         ("Green.TButton","#003322",C_GREEN),
                         ("Orange.TButton","#553300",C_ORG)]:
            s.configure(n, background=bg, foreground=fg, font=("Segoe UI",9,"bold"))
        s.map("Accent.TButton", background=[("active",C_ACC)])
        s.map("Danger.TButton", background=[("active",C_RED)], foreground=[("active","#fff")])
        s.map("Green.TButton",  background=[("active","#005533")])
        s.map("Orange.TButton", background=[("active",C_ORG)], foreground=[("active","#fff")])
        s.configure("TLabelframe", background=C_BG, relief="solid", borderwidth=1, bordercolor=C_BG3)
        s.configure("TLabelframe.Label", background=C_BG, foreground=C_ACC, font=("Segoe UI",9,"bold"))
        s.configure("TNotebook", background=C_BG, tabmargins=0)
        s.configure("TNotebook.Tab", background=C_BG2, foreground=C_DIM, padding=[10,4], font=("Segoe UI",9))
        s.map("TNotebook.Tab", background=[("selected",C_BG3)], foreground=[("selected",C_FG)])
        for w in ("TCombobox","TEntry","TSpinbox"):
            s.configure(w, fieldbackground=C_BG2, foreground=C_FG, insertcolor=C_FG, arrowcolor=C_FG)
        s.configure("TCheckbutton", background=C_BG, foreground=C_FG)
        s.map("TCheckbutton",
              background=[("active", C_BG), ("!active", C_BG),
                          ("selected", C_BG), ("disabled", C_BG)],
              foreground=[("active", C_FG), ("!active", C_FG),
                          ("selected", C_FG), ("disabled", C_DIM)],
              indicatorcolor=[("selected", C_ACC), ("!selected", C_BG3)])
        s.configure("TRadiobutton", background=C_BG, foreground=C_FG)
        s.map("TRadiobutton",
              background=[("active", C_BG), ("!active", C_BG),
                          ("selected", C_BG), ("disabled", C_BG)],
              foreground=[("active", C_FG), ("!active", C_FG),
                          ("selected", C_FG), ("disabled", C_DIM)],
              indicatorcolor=[("selected", C_ACC), ("!selected", C_BG3)])
        s.configure("TScrollbar",   background=C_BG3, troughcolor=C_BG2, arrowcolor=C_FG)

    # ─── ПЕРЕМЕННЫЕ ──────────────────────────────────────────────────
    def _init_vars(self):
        self.conn_mode = StringVar(value="Serial")
        self.v_ra=StringVar(value="--:--:--"); self.v_dec=StringVar(value="±--°--'")
        self.v_alt=StringVar(value="---°--'"); self.v_az=StringVar(value="---°--'")
        self.v_sid=StringVar(value="--:--:--"); self.v_ltime=StringVar(value="--:--:--")
        self.v_date=StringVar(value="--/--/--"); self.v_lat=StringVar(value="---")
        self.v_lon=StringVar(value="---"); self.v_utc=StringVar(value="---")
        self.v_conn=StringVar(value="⊘ ОТКЛЮЧЕНО")
        self.v_tracking=StringVar(value="---"); self.v_parked=StringVar(value="---")
        self.v_slewing=StringVar(value="---"); self.v_pier=StringVar(value="---")
        self.v_fw=StringVar(value="---"); self.v_fwver=StringVar(value="---")
        self.v_fwdate=StringVar(value="---")
        self.t_ra=StringVar(value="12:00:00"); self.t_dec=StringVar(value="+45:00:00")
        self.t_alt=StringVar(value="+45:00:00"); self.t_az=StringVar(value="090:00:00")
        self.guide_rate=StringVar(value="5"); self.auto_upd=BooleanVar(value=True)
        self.pg_ms=StringVar(value="500")
        self.foc_num=IntVar(value=1)
        self.foc_pos=[StringVar(value="------") for _ in range(6)]
        self.foc_temp=[StringVar(value="--.-") for _ in range(6)]
        self.foc_tgt=StringVar(value="0")
        self._foc_pos_lbl=None; self._foc_temp_lbl=None
        self.rot_pos=StringVar(value="---.-°"); self.rot_tgt=StringVar(value="0.0")
        self.pec_status=StringVar(value="---")
        self.site_names=[StringVar(value=f"Сайт {i+1}") for i in range(4)]
        self.new_lat=StringVar(value="+55:45:00"); self.new_lon=StringVar(value="+037:37:00")
        self.new_utc=StringVar(value="+3")
        self.out_on=[BooleanVar(value=False) for _ in range(8)]
        self.out_pwm=[IntVar(value=0) for _ in range(8)]
        self.bl_ax1=StringVar(value="0"); self.bl_ax2=StringVar(value="0")
        self.lim_min=StringVar(value="-10"); self.lim_max=StringVar(value="87")
        self.manual_cmd=StringVar()
        self.cfg_adv_en = BooleanVar(value=False)
        self.cfg_mount_type = StringVar(value="GEM")
        self.cfg_mount_raw  = StringVar(value="---")
        self.ax1 = self._new_axis_vars(); self.ax1_worm = StringVar(value="0")
        self.ax1_driver_lbl = StringVar(value="---")
        self.ax2 = self._new_axis_vars(); self.ax2_driver_lbl = StringVar(value="---")
        self.cfg_status = StringVar(value="Нажмите «📥 Считать» для загрузки данных")
        self.calc_fs = StringVar(value="200")
        self.calc_us = StringVar(value="16")
        self.calc_gr1 = StringVar(value="1")
        self.calc_gr2 = StringVar(value="360")
        self.calc_spd = StringVar(value="—")
        self.calc_spr = StringVar(value="—")
        self.fw_file   = StringVar(value="FYSETC_E4.BIN")
        self.fw_port   = StringVar(value="")
        self.fw_status = StringVar(value="Готов к работе")
        self.dep_status = StringVar(value="Нажмите «🔍 Проверить»")
        self._deps_busy = False
        self._fw_busy  = False
        self._fw_loader: Optional[ESP32Flasher] = None

    def _new_axis_vars(self) -> dict:
        SV = StringVar; BV = BooleanVar
        return {
            "spm":        SV(value=""),
            "ustep":      SV(value="OFF"),
            "ustep_goto": SV(value="OFF"),
            "ihold":      SV(value="OFF"),
            "irun":       SV(value="OFF"),
            "igoto":      SV(value="OFF"),
            "reverse":    BV(value=False),
            "min":        SV(value="0"),
            "max":        SV(value="0"),
            "p":          SV(value="0"),
            "i":          SV(value="0"),
            "d":          SV(value="0"),
            "pgoto":      SV(value="0"),
            "igoto_pid":  SV(value="0"),
            "dgoto":      SV(value="0"),
        }

    # ─── GUI-ОЧЕРЕДЬ ─────────────────────────────────────────────────
    def _drain_q(self):
        try:
            while True: self._gui_q.get_nowait()()
        except queue.Empty: pass
        self.root.after(50, self._drain_q)
    def _gui(self, fn, *a): self._gui_q.put(lambda: fn(*a))

    # ──────────────────────────────────────────────────────────────────
    #  ЕДИНАЯ ОЧЕРЕДЬ КОМАНД
    # ──────────────────────────────────────────────────────────────────
    def _enqueue(self, tag: str, cmd: str = None):
        if cmd is None:
            cmd = TAG_CMD.get(tag, f":GX{tag.replace('GX_','')}#")
        self._cq.append((tag, cmd))
        self._cq_pump()

    def _cq_pump(self):
        if self._cq_active_tag:
            return
        if not self._cq:
            return
        tag, cmd = self._cq.popleft()
        self._cq_active_tag = tag
        self._cq_sent_at    = time.time()
        self._send_raw(cmd)

    def _cq_watchdog(self):
        if self._cq_active_tag and (time.time() - self._cq_sent_at > 3.0):
            self._log(f"⚠ Таймаут ответа на тег «{self._cq_active_tag}»", "err")
            self._cq_active_tag = ""
            if self._cq_paused:
                self._cq_total = max(0, self._cq_total - 1)
                if self._cq_total == 0:
                    self._cq_paused = False
                    self.cfg_status.set("⚠ Считывание завершено с ошибками (таймаут)")
            self._cq_pump()
        self.root.after(300, self._cq_watchdog)

    def _cq_consume(self, val: str) -> bool:
        tag = self._cq_active_tag
        if not _valid(tag, val):
            return False
        self._cq_active_tag = ""
        if self._cq_paused:
            self._cq_total = max(0, self._cq_total - 1)
        self._log(f"[Q] {tag} ← «{val}»", "cfg")
        self._apply_tag(tag, val)
        if self._cq_paused and self._cq_total == 0:
            self._cq_paused = False
            self.cfg_status.set(f"✅ Считывание завершено ({datetime.datetime.now().strftime('%H:%M:%S')})")
        self._cq_pump()
        return True

    def _apply_tag(self, tag: str, raw: str):
        v = raw.strip()
        def deg(s): return s.replace("*","°")

        if   tag == "RA":       self.v_ra.set(v)
        elif tag == "DEC":      self.v_dec.set(deg(v))
        elif tag == "ALT":      self.v_alt.set(deg(v))
        elif tag == "AZ":       self.v_az.set(deg(v))
        elif tag == "LST":      self.v_sid.set(v)
        elif tag == "LTIME":    self.v_ltime.set(v)
        elif tag == "DATE":     self.v_date.set(v)
        elif tag == "STATUS":   self._decode_gw(v)
        elif tag == "PIER":     self._decode_pier(v)
        elif tag == "FW_PROD":  self.v_fw.set(v)
        elif tag == "FW_VER":   self.v_fwver.set(v)
        elif tag == "FW_DATE":  self.v_fwdate.set(v)
        elif tag == "LAT_SITE":
            f = _sex(v)
            self.v_lat.set(fmt_d(f) if f is not None else deg(v))
        elif tag == "LON_SITE":
            # OnStep отдаёт долготу по LX200: восток отрицательный.
            # Внутри программы держим человеческий знак (восток «+»).
            e = _sex(v)
            if e is None:
                self.v_lon.set(deg(v))
            else:
                self.v_lon.set(fmt_d(-e, 3))
                self._log(f"  ℹ λ монтировки «{v}» (LX200) → "
                          f"{fmt_d(abs(e), 3)} {'в.д.' if -e >= 0 else 'з.д.'}", "cfg")
        elif tag == "UTC_SITE": self._apply_utc(v)
        elif tag == "SITE0":    self.site_names[0].set(v)
        elif tag == "SITE1":    self.site_names[1].set(v)
        elif tag == "SITE2":    self.site_names[2].set(v)
        elif tag == "SITE3":    self.site_names[3].set(v)
        elif tag == "GX_EM":
            self.cfg_mount_raw.set(v)
            self.cfg_mount_type.set(MT_NAMES.get(v, f"Код {v}"))
            self._log(f"  ✅ Тип монтировки: {MT_NAMES.get(v,v)}", "cfg")
        elif tag == "GX_E7":
            self.ax1_worm.set(v)
            self._log(f"  ✅ Шагов/обор. = {v}", "cfg")
        elif tag in ("GX_A1","GX_A2"):
            a = decode_axis_settings(raw)
            ax  = self.ax1 if tag=="GX_A1" else self.ax2
            lbl = self.ax1_driver_lbl if tag=="GX_A1" else self.ax2_driver_lbl
            n   = tag[-1]
            if a:
                ax["spm"].set(a.spm); ax["ustep"].set(a.ustep)
                ax["ustep_goto"].set(a.ustep_goto); ax["ihold"].set(a.ihold)
                ax["irun"].set(a.irun); ax["igoto"].set(a.igoto)
                ax["reverse"].set(a.reverse)
                ax["min"].set(a.min_lim); ax["max"].set(a.max_lim)
                ax["p"].set(a.p); ax["i"].set(a.i); ax["d"].set(a.d)
                ax["pgoto"].set(a.pgoto); ax["dgoto"].set(a.dgoto)
                lbl.set(DRIVER_NAMES.get(a.driver, f"#{a.driver}"))
                self._log(
                    f"  ✅ Ось {n}: spm={a.spm} ustep={a.ustep}/{a.ustep_goto} "
                    f"I={a.ihold}/{a.irun}/{a.igoto}мА "
                    f"rev={'ON' if a.reverse else 'OFF'} "
                    f"min={a.min_lim}° max={a.max_lim}°", "cfg")
            else:
                self._log(f"  ⚠ Не разобрать GX{n}: «{raw}»","err")

    def _apply_utc(self, v: str):
        """Ответ :GG# → показать часовой пояс в привычном виде.

        OnStep возвращает «часы, добавляемые к местному времени до UTC»,
        то есть с обратным знаком: для MSK (UTC+3) там лежит −3.
        """
        raw = v.strip()
        off = _parse_tz(raw)
        if off is None:
            self.v_utc.set(f"UTC({raw})")
            self._log(f"  ⚠ Неверный формат ответа :GG#: «{raw}»", "err")
            return
        tz = -off                       # человеческий часовой пояс
        a = abs(tz)
        h = int(a)
        mins = int(round((a - h) * 60))
        if mins == 60:
            h += 1; mins = 0
        if h == 0 and mins == 0:
            display = "UTC±0"
        else:
            display = f"UTC{'+' if tz >= 0 else '-'}{h}" + (f":{mins:02d}" if mins else "")
        self.v_utc.set(display)
        self._log(f"  ℹ :GG# = «{raw}» (LX200, обратный знак) → пояс {display}", "cfg")

    # ─── ДЕКОДИРОВАНИЕ :GW# ──────────────────────────────────────────
    def _decode_gw(self, s: str):
        """
        OnStep 10.x возвращает строку из 3 символов: "GT0"
          s[0] — тип монтировки: G=GEM / K=Fork / k=ForkAlt / A=AltAzm / E=EQPlatform
          s[1] — слежение:       T=вкл / t=выкл
          s[2] — состояние:      0/p=норма(не запаркована) / P=запаркована /
                                 I=парковка / F=ошибка /
                                 S=движется / s=стоит / G/A=GoTo / N/n=норма

        OnStepX возвращает более длинную строку (9+ символов):
          s[0] — тип монтировки
          s[1] — слежение
          s[2] — не используется
          s[3] — парковка
          s[4] — сторона трубы (меридиан)
          s[8] — движение/GoTo
        """
        if not s: return

        MOUNTS = set("GKkAE")

        TRK = {
            "T": "✅ Включено  (T=ведение активно)",
            "t": "⊘ Выключено  (t=ведение стоит)",
            "N": "⊘ Выключено  (N=нет ведения)",
            "n": "⊘ Выключено  (n=нет ведения)",
        }

        # Короткий формат OnStep 10.x: ровно 3 символа вида "GT0"
        if len(s) == 3 and s[0] in MOUNTS:
            self.v_tracking.set(TRK.get(s[1], f"«{s[1]}» (неизв.)"))

            # Третий символ кодирует одновременно парковку и движение
            STATE = {
                "0": ("⊘ Нет  (0=норма)",             "⊘ Стоит  (0=нет движения)"),
                "p": ("⊘ Нет  (p=не запаркована)",    "⊘ Стоит  (p=нет движения)"),
                "P": ("✅ Запаркована  (P)",            "⊘ Стоит  (P=запаркована)"),
                "H": ("🏠 Дома  (H=домашняя позиция)", "⊘ Стоит  (H=дома)"),
                "h": ("🏠 Дома  (h=домашняя позиция)", "⊘ Стоит  (h=дома)"),
                "I": ("⏳ Парковка…  (I=в процессе)",  "⏳ Парковка…  (I=в процессе)"),
                "F": ("❌ Ошибка  (F=сбой парковки)",  "❌ Ошибка  (F=сбой)"),
                "S": ("⊘ Нет  (S=движение)",           "🔄 Движется  (S=ручное)"),
                "s": ("⊘ Нет  (s=стоит)",              "⊘ Стоит  (s=нет движения)"),
                "G": ("⊘ Нет  (G=GoTo)",               "🎯 GoTo  (G=наведение идёт)"),
                "A": ("⊘ Нет  (A=GoTo)",               "🎯 GoTo  (A=наведение идёт)"),
                "N": ("⊘ Нет  (N=норма)",              "⊘ Стоит  (N=нет движения)"),
                "n": ("⊘ Нет  (n=норма)",              "⊘ Стоит  (n=нет движения)"),
            }
            prk, slw = STATE.get(s[2], (f"«{s[2]}» (неизв.)", f"«{s[2]}» (неизв.)"))
            self.v_parked.set(prk)
            self.v_slewing.set(slw)
            # Меридиан в этом формате не передаётся — обновляется через :Gm#
            return

        # Длинный формат OnStepX (9+ символов)
        if len(s) >= 4 and s[0] in MOUNTS:
            PRK = {
                "P": "✅ Запаркована  (P=припаркована)",
                "p": "⊘ Нет  (p=не припаркована)",
                "I": "⏳ Парковка…  (I=в процессе)",
                "F": "❌ Ошибка  (F=сбой парковки)",
            }
            SLW = {
                "A": "🎯 GoTo  (A=наведение идёт)",
                "a": "⊘ Стоит  (a=нет движения)",
                "S": "🔄 Движется  (S=ручное движение)",
                "s": "⊘ Стоит  (s=нет движения)",
                "G": "🎯 GoTo  (G=наведение идёт)",
                "N": "⊘ Стоит  (N=нет движения)",
                "n": "⊘ Стоит  (n=нет движения)",
            }
            self.v_tracking.set(TRK.get(s[1], f"«{s[1]}» (неизв.)"))
            self.v_parked.set(PRK.get(s[3], f"«{s[3]}» (неизв.)"))
            if len(s) > 4:
                self._decode_pier(s[4])
            if len(s) > 8:
                self.v_slewing.set(SLW.get(s[8], f"«{s[8]}» (неизв.)"))
            return

        # Совсем короткий / нестандартный формат
        self.v_tracking.set(TRK.get(s[0], f"«{s[0]}» (неизв.)"))

    def _decode_pier(self, v: str):
        """Декодирует ответ команды :Gm# (сторона трубы / меридиан)."""
        PIR = {
            "E": "🔵 Восток  (E=труба смотрит на восток)",
            "W": "🔴 Запад   (W=труба смотрит на запад)",
            "N": "— Нет данных  (N)",
            "n": "— Нет данных  (n)",
        }
        self.v_pier.set(PIR.get(v, f"«{v}» (неизв.)"))

    # ─── ПОСТРОЕНИЕ UI ───────────────────────────────────────────────
    def _build_ui(self):
        self._build_conn_bar()
        nb = ttk.Notebook(self.root)
        for title, builder in [
            ("🌐 Статус",      self._tab_status),
            ("🌌 Небо",        self._tab_sky),
            ("🔭 Управление",  self._tab_control),
            ("🔬 Фокусер",     self._tab_focuser),
            ("🔄 Ротатор",     self._tab_rotator),
            ("📡 PEC/Align",   self._tab_pec_align),
            ("🗺 Сайт",        self._tab_site),
            ("⚡ Питание",     self._tab_outputs),
            ("⚙ Конфигурация",self._tab_config),
            ("📥 Прошивка",    self._tab_firmware),
            ("🔧 Сервис",      self._tab_service),
        ]:
            fr = ttk.Frame(nb); nb.add(fr, text=title); builder(fr)
        # журнал упаковывается первым и снизу: иначе в невысоком окне
        # ему не достаётся места и он пропадает
        self._build_log_bar()
        nb.pack(fill=BOTH, expand=True, padx=6, pady=(0, 3))
        self._install_tooltips()

    def _build_conn_bar(self):
        bar = Frame(self.root, bg=C_BG2, height=48); bar.pack(fill=X); bar.pack_propagate(False)
        inn = Frame(bar, bg=C_BG2); inn.pack(fill=BOTH, expand=True, padx=8, pady=4)
        Label(inn,text="Тип:",bg=C_BG2,fg=C_FG,font=("Segoe UI",9)).grid(row=0,column=0,padx=(0,3))
        cb = ttk.Combobox(inn, textvariable=self.conn_mode,
                          values=["Serial","WiFi/TCP"], width=8, state="readonly")
        cb.grid(row=0,column=1,padx=(0,10)); cb.bind("<<ComboboxSelected>>", self.on_mode_change)
        self._lp1 = Label(inn,text="Порт:",bg=C_BG2,fg=C_FG,font=("Segoe UI",9))
        self.combo_port = ttk.Combobox(inn, width=41)
        self.entry_ip   = ttk.Entry(inn, width=15); self.entry_ip.insert(0,"192.168.0.1")
        self._lp2 = Label(inn,text="Baud:",bg=C_BG2,fg=C_FG,font=("Segoe UI",9))
        self.combo_baud = ttk.Combobox(inn, values=["AUTO"]+[str(b) for b in self.BAUD_RATES], width=8)
        self.combo_baud.set("AUTO")
        self.entry_tcp = ttk.Entry(inn, width=6); self.entry_tcp.insert(0,"9999")
        ttk.Button(inn,text="▶ ПОДКЛЮЧИТЬ",style="Accent.TButton",command=self.connect).grid(row=0,column=8,padx=3)
        ttk.Button(inn,text="■ ОТКЛ.",command=self.disconnect).grid(row=0,column=9,padx=3)
        ttk.Button(inn,text="⟳",width=3,command=self._refresh_ports).grid(row=0,column=10,padx=3)
        Frame(inn,bg=C_BG2,width=12).grid(row=0,column=11)
        Label(inn,text="Статус:",bg=C_BG2,fg=C_DIM,font=("Segoe UI",9)).grid(row=0,column=12)
        Label(inn,textvariable=self.v_conn,bg=C_BG2,fg=C_YEL,
              font=("Segoe UI",10,"bold"),width=20,anchor="w").grid(row=0,column=13,padx=4)

    # ── Вкладка «Статус» ────────────────────────────────────────────
    def _tab_status(self, p):
        lf=ttk.Frame(p); lf.pack(side=LEFT,fill=BOTH,expand=True,padx=6,pady=6)
        rf=ttk.Frame(p); rf.pack(side=RIGHT,fill=BOTH,expand=True,padx=6,pady=6)
        cf=ttk.LabelFrame(lf,text=" 📍 Текущие координаты "); cf.pack(fill=X,pady=(0,6))
        for r,(lbl,var,col) in enumerate([
            ("RA  (прямое восхождение)",self.v_ra,C_GREEN),
            ("Dec (склонение)",self.v_dec,C_GREEN),
            ("Alt (высота)",self.v_alt,C_ACC),
            ("Az  (азимут)",self.v_az,C_ACC),
            ("Звёздное время (LST)",self.v_sid,C_DIM),
            ("Местное время",self.v_ltime,C_DIM),
            ("Дата",self.v_date,C_DIM),
        ]):
            Label(cf,text=lbl+":",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=26,anchor="w").grid(row=r,column=0,padx=(8,2),pady=2,sticky="w")
            Label(cf,textvariable=var,bg=C_BG,fg=col,font=("Consolas",11,"bold"),width=18,anchor="w").grid(row=r,column=1,padx=4,sticky="w")
        sf=ttk.LabelFrame(lf,text=" ⚙ Состояние монтировки "); sf.pack(fill=X,pady=(0,6))
        for lbl,var,r,c in [("Слежение",self.v_tracking,0,0),("Парковка",self.v_parked,0,2),
                              ("Движение",self.v_slewing,1,0),("Меридиан",self.v_pier,1,2)]:
            Label(sf,text=lbl+":",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=r,column=c,padx=(8,2),pady=4,sticky="w")
            Label(sf,textvariable=var,bg=C_BG,fg=C_YEL,font=("Segoe UI",9,"bold"),width=36,anchor="w").grid(row=r,column=c+1,padx=(0,10),sticky="w")
        fwf=ttk.LabelFrame(rf,text=" 📋 Прошивка "); fwf.pack(fill=X,pady=(0,6))
        for i,(lbl,var) in enumerate([("Продукт:",self.v_fw),("Версия:",self.v_fwver),("Дата ПО:",self.v_fwdate)]):
            Label(fwf,text=lbl,bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=10,anchor="w").grid(row=i,column=0,padx=8,pady=3,sticky="w")
            Label(fwf,textvariable=var,bg=C_BG,fg=C_ACC,font=("Consolas",9),width=22,anchor="w").grid(row=i,column=1,sticky="w")
        locf=ttk.LabelFrame(rf,text=" 🌍 Местоположение "); locf.pack(fill=X,pady=(0,6))
        for i,(lbl,var) in enumerate([("Широта:",self.v_lat),("Долгота:",self.v_lon),("UTC смещ.:",self.v_utc)]):
            Label(locf,text=lbl,bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=14,anchor="w").grid(row=i,column=0,padx=8,pady=3,sticky="w")
            Label(locf,textvariable=var,bg=C_BG,fg=C_GREEN,font=("Consolas",10),anchor="w").grid(row=i,column=1,sticky="w",padx=4)
        ctlf=ttk.LabelFrame(rf,text=" 🔁 Авто-опрос "); ctlf.pack(fill=X)
        # Пояснение о частоте опроса
        info_txt = (
            "  Каждые  3 с: статус, меридиан, время, координаты\n"
            "  Каждые 15 с: звёздное время, дата\n"
            "  Каждые 30 с: сайт (широта/долгота/UTC), версия ПО"
        )
        Label(ctlf,text=info_txt,bg=C_BG,fg=C_DIM,font=("Segoe UI",8),
              justify=LEFT,anchor="w").pack(padx=8,pady=(4,2),anchor="w")
        ttk.Checkbutton(ctlf,text="Авто-обновление координат каждые 3 с",variable=self.auto_upd).pack(padx=8,pady=2,anchor="w")
        ttk.Button(ctlf,text="🔄  Полный опрос прямо сейчас",style="Accent.TButton",command=self._poll_full).pack(padx=8,pady=(0,6),fill=X)

    # ── Вкладка «Небо» ──────────────────────────────────────────────
    def _tab_sky(self, p):
        self.sky = SkyView(p, self)

    # ── Управление ──────────────────────────────────────────────────
    def _tab_control(self, p):
        lf=ttk.Frame(p); lf.pack(side=LEFT,fill=BOTH,expand=True,padx=6,pady=6)
        rf=ttk.Frame(p); rf.pack(side=RIGHT,fill=BOTH,expand=True,padx=6,pady=6)
        jf=ttk.LabelFrame(lf,text=" 🕹  Джойстик "); jf.pack(fill=X,pady=(0,6)); self._build_joystick(jf)
        tf=ttk.LabelFrame(lf,text=" ▶  Режим слежения "); tf.pack(fill=X,pady=(0,6)); tf.columnconfigure((0,1,2),weight=1)
        for r,c,txt,cmd in [(0,0,"▶ Вкл.",":Te#"),(0,1,"■ Выкл.",":Td#"),(0,2,"⭐ Sidereal",":TS#"),
                              (1,0,"☽ Lunar",":TL#"),(1,1,"☀ Solar",":TG#"),(1,2,"♦ King",":TK#"),
                              (2,0,"➕ Freq+",":T+#"),(2,1,"➖ Freq-",":T-#"),(2,2,"🔄 Reset",":TR#")]:
            ttk.Button(tf,text=txt,command=lambda cc=cmd:self._send_raw(cc)).grid(row=r,column=c,padx=3,pady=3,sticky="ew")
        pkf=ttk.LabelFrame(lf,text=" 🅿  Парковка и Дом "); pkf.pack(fill=X,pady=(0,6))
        pkf.columnconfigure((0,1),weight=1)

        # пояснение, что делают команды :h*#
        Label(pkf,
              text=("  Парковка (Park) — сохранённая вами точка хранения.\n"
                    "  Home — фиксированная «нулевая» позиция (полюс/противовес вниз).\n"
                    "  После выключения в произвольном месте монтировка считает,\n"
                    "  что стоит в Home — сначала сделайте Alignment, потом Find Home."),
              bg=C_BG, fg=C_DIM, font=("Segoe UI", 8),
              justify=LEFT, anchor="w").grid(row=0, column=0, columnspan=2,
                                             padx=8, pady=(4, 6), sticky="w")

        # (текст кнопки, LX200-команда, стиль, подтверждение?, пояснение-подсказка)
        park_btns = [
            ("⬆  Распарковать",              ":hR#", "Accent.TButton", False,
             "Unpark: снять флаг парковки, монтировка снова готова к наведению"),
            ("⬇  Парковать",                 ":hP#", "Danger.TButton", False,
             "Park: уехать в сохранённую точку парковки (если не задавали — это Home)"),
            ("📌  Задать парковку",          ":hQ#", "Orange.TButton", True,
             "Set Park: запомнить ТЕКУЩЕЕ положение как парковочное (перезаписывает!)"),
            ("🏠  Задать Home",              ":hC#", "Orange.TButton", True,
             "Set Home: запомнить ТЕКУЩЕЕ положение как нулевую позицию (перезаписывает!)"),
            ("🔍  Найти Home",               ":hF#", "TButton",        False,
             "Find Home: поехать в нулевую позицию (полюс/противовес вниз)"),
            ("↺  Home Reset",                ":hZ#", "TButton",        False,
             "Home Reset: сбросить счётчики/энкодеры в ноль. Это НЕ движение к полюсу!"),
            ("⏹  СТОП",                      ":Q#",  "Danger.TButton", False,
             "Stop: немедленно остановить все движения"),
        ]
        for i, (txt, cmd, st, confirm, tip) in enumerate(park_btns):
            r, c = divmod(i, 2)
            btn = ttk.Button(
                pkf, text=txt, style=st,
                command=(lambda cc=cmd: self._confirm_send(cc)) if confirm
                        else (lambda cc=cmd: self._send_raw(cc)))
            btn.grid(row=1 + r, column=c, padx=3, pady=3, sticky="ew")
            # всплывающая подсказка с пояснением
            self._attach_tip(btn, f"{cmd}\n\n{tip}")
        for parent,title,items in [(rf," 🎯  GoTo: RA / Dec ",[("RA  (ЧЧ:ММ:СС)",self.t_ra),("Dec (±ДД:ММ:СС)",self.t_dec)]),
                                    (rf," 🎯  GoTo: Alt / Az ",[("Alt (±ДД:ММ:СС)",self.t_alt),("Az  (ДДД:ММ:СС)",self.t_az)])]:
            f2=ttk.LabelFrame(parent,text=title); f2.pack(fill=X,pady=(0,6)); f2.columnconfigure(1,weight=1)
            for r2,(lbl,var) in enumerate(items):
                Label(f2,text=lbl+":",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=18,anchor="w").grid(row=r2,column=0,padx=8,pady=3)
                ttk.Entry(f2,textvariable=var,width=14,font=("Consolas",10)).grid(row=r2,column=1,padx=4,sticky="ew")
            go = self._goto_radec if "RA" in title else self._goto_altaz
            ttk.Button(f2,text=("🎯  Навестись RA/Dec" if "RA" in title else "🎯  Навестись Alt/Az"),
                       style="Accent.TButton",command=go).grid(row=2,column=0,columnspan=2,padx=8,pady=5,sticky="ew")
        sy=ttk.LabelFrame(rf,text=" 🔗  Синхронизация "); sy.pack(fill=X,pady=(0,6))
        for txt,fn in [("⏱  Синхр. Время+Дату с ПК",self._sync_datetime),("⭐  Sync позиции (:CM#)",lambda:self._send_raw(":CM#"))]:
            ttk.Button(sy,text=txt,command=fn).pack(fill=X,padx=8,pady=2)
        lm=ttk.LabelFrame(rf,text=" 🚧  Лимиты высоты "); lm.pack(fill=X)
        fr=ttk.Frame(lm); fr.pack(padx=8,pady=5)
        Label(fr,text="Мин°:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        ttk.Entry(fr,textvariable=self.lim_min,width=5).pack(side=LEFT,padx=3)
        Label(fr,text="  Макс°:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        ttk.Entry(fr,textvariable=self.lim_max,width=5).pack(side=LEFT,padx=3)
        ttk.Button(fr,text="Применить",command=self._set_limits).pack(side=LEFT,padx=6)
        fa=ttk.Frame(lm); fa.pack(padx=8,pady=(0,7),anchor="w")
        Label(fa,text="Текущая высота (Alt):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        Label(fa,textvariable=self.v_alt,bg=C_BG,fg=C_ACC,
              font=("Consolas",11,"bold"),width=12,anchor="w").pack(side=LEFT,padx=6)
        ttk.Button(fa,text="🔄",width=3,
                   command=lambda:self._enqueue("ALT",":GA#")).pack(side=LEFT)

    def _build_joystick(self, parent):
        spd=ttk.Frame(parent); spd.pack(fill=X,padx=6,pady=(4,2))
        Label(spd,text="Скорость R:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT,padx=(0,4))
        for i in range(10): ttk.Radiobutton(spd,text=str(i),value=str(i),variable=self.guide_rate).pack(side=LEFT)
        mm={"nw":[":Mn#",":Mw#"],"n":[":Mn#"],"ne":[":Mn#",":Me#"],"w":[":Mw#"],"e":[":Me#"],
            "sw":[":Ms#",":Mw#"],"s":[":Ms#"],"se":[":Ms#",":Me#"]}
        gf=Frame(parent,bg=C_BG); gf.pack(padx=6,pady=4)
        for i in range(3): gf.columnconfigure(i,weight=1,minsize=68)
        for txt,d,r,c in [("↖","nw",0,0),("↑ С","n",0,1),("↗","ne",0,2),
                           ("← З","w",1,0),("■\nСТОП","stop",1,1),("В →","e",1,2),
                           ("↙","sw",2,0),("↓ Ю","s",2,1),("↘","se",2,2)]:
            bg=C_RED if d=="stop" else C_BG3
            btn=Button(gf,text=txt,bg=bg,fg=C_FG,relief="flat",width=7,height=2,
                       font=("Segoe UI",9,"bold"),cursor="hand2",
                       activebackground=C_ACC,activeforeground="#fff")
            if d=="stop": btn.config(command=self._stop_all)
            else:
                btn.bind("<ButtonPress-1>",   lambda e,cmds=mm[d]: self._move_start(cmds))
                btn.bind("<ButtonRelease-1>", lambda e: self._stop_all())
            btn.grid(row=r,column=c,padx=2,pady=2,sticky="ew")
        pg=ttk.LabelFrame(parent,text=" Импульсное наведение "); pg.pack(fill=X,padx=6,pady=(2,4))
        fr=ttk.Frame(pg); fr.pack(padx=6,pady=4)
        Label(fr,text="Длит.(мс):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        ttk.Entry(fr,textvariable=self.pg_ms,width=6,font=("Consolas",10)).pack(side=LEFT,padx=4)
        for d,sym in [("n","↑"),("s","↓"),("e","→"),("w","←")]:
            ttk.Button(fr,text=sym,width=3,command=lambda dd=d:self._pulse_guide(dd)).pack(side=LEFT,padx=2)

    def _tab_focuser(self, p):
        top=ttk.Frame(p); top.pack(fill=X,padx=6,pady=6)
        sf=ttk.LabelFrame(top,text=" Выбор "); sf.pack(side=LEFT,fill=Y,padx=(0,6))
        for i in range(1,7): ttk.Radiobutton(sf,text=f"Фокусер {i}",value=i,variable=self.foc_num,command=self._foc_select).pack(anchor="w",padx=8,pady=3)
        inf=ttk.LabelFrame(top,text=" Активный фокусер "); inf.pack(side=LEFT,fill=BOTH,expand=True); inf.columnconfigure(1,weight=1)
        Label(inf,text="Позиция:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=0,column=0,padx=8,pady=6,sticky="w")
        self._foc_pos_lbl=Label(inf,text="------",bg=C_BG,fg=C_GREEN,font=("Consolas",16,"bold"),width=10,anchor="w")
        self._foc_pos_lbl.grid(row=0,column=1,padx=8,sticky="w")
        Label(inf,text="Температура:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=1,column=0,padx=8,pady=6,sticky="w")
        self._foc_temp_lbl=Label(inf,text="--.- °C",bg=C_BG,fg=C_ACC,font=("Consolas",14,"bold"),width=10,anchor="w")
        self._foc_temp_lbl.grid(row=1,column=1,padx=8,sticky="w")
        br=ttk.Frame(inf); br.grid(row=2,column=0,columnspan=2,padx=8,pady=(0,8),sticky="w")
        ttk.Button(br,text="🔄 Позиция",command=lambda:self._send_raw(":FP#")).pack(side=LEFT,padx=2)
        ttk.Button(br,text="🌡 Темп.",command=lambda:self._send_raw(":Ft#")).pack(side=LEFT,padx=2)
        tgt=ttk.LabelFrame(p,text=" GoTo "); tgt.pack(fill=X,padx=6,pady=(0,6))
        fr=ttk.Frame(tgt); fr.pack(padx=8,pady=6)
        Label(fr,text="Позиция (шаги):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        ttk.Entry(fr,textvariable=self.foc_tgt,width=10,font=("Consolas",10)).pack(side=LEFT,padx=6)
        ttk.Button(fr,text="▶  Перейти",style="Accent.TButton",command=self._foc_goto).pack(side=LEFT)
        ctrl=ttk.LabelFrame(p,text=" Движение "); ctrl.pack(fill=X,padx=6,pady=(0,6)); ctrl.columnconfigure((0,1,2,3,4,5),weight=1)
        for i,(txt,cmd) in enumerate([("⬆ Внутрь",":F-#"),("⬇ Наружу",":F+#"),("■ Стоп",":FQ#"),("🐇 Быстро",":FF#"),("🐢 Медленно",":FS#"),("↺ Обнулить",":FZ#")]):
            ttk.Button(ctrl,text=txt,command=lambda c=cmd:self._send_raw(c)).grid(row=0,column=i,padx=3,pady=6,sticky="ew")
        tbl=ttk.LabelFrame(p,text=" Сводка "); tbl.pack(fill=X,padx=6)
        for i in range(6):
            fr2=ttk.Frame(tbl); fr2.pack(fill=X,padx=8,pady=1)
            Label(fr2,text=f"Ф{i+1}:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=4,anchor="w").pack(side=LEFT)
            Label(fr2,textvariable=self.foc_pos[i],bg=C_BG,fg=C_GREEN,font=("Consolas",9),width=10,anchor="w").pack(side=LEFT,padx=2)
            Label(fr2,text="°C:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
            Label(fr2,textvariable=self.foc_temp[i],bg=C_BG,fg=C_ACC,font=("Consolas",9),width=8).pack(side=LEFT)

    def _tab_rotator(self, p):
        f=ttk.Frame(p,padding=12); f.pack(fill=BOTH)
        inf=ttk.LabelFrame(f,text=" Текущая позиция "); inf.pack(fill=X,pady=(0,10))
        Label(inf,text="Позиция (°):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=0,column=0,padx=8,pady=8,sticky="w")
        Label(inf,textvariable=self.rot_pos,bg=C_BG,fg=C_GREEN,font=("Consolas",16,"bold"),width=10,anchor="w").grid(row=0,column=1,padx=8)
        ttk.Button(inf,text="🔄",command=lambda:self._send_raw(":rP#")).grid(row=0,column=2,padx=8)
        ctrl=ttk.LabelFrame(f,text=" Управление "); ctrl.pack(fill=X,pady=(0,10)); ctrl.columnconfigure((0,1,2,3),weight=1)
        for i,(txt,cmd) in enumerate([("◀ По часовой",":r>#"),("▶ Против часовой",":r<#"),("■ Стоп (ротатор)",":rQ#"),("↺ В ноль",":rZ#")]):
            ttk.Button(ctrl,text=txt,command=lambda c=cmd:self._send_raw(c)).grid(row=0,column=i,padx=4,pady=8,sticky="ew")
        gf=ttk.LabelFrame(f,text=" Позиционирование "); gf.pack(fill=X,pady=(0,10))
        fr=ttk.Frame(gf); fr.pack(padx=8,pady=6)
        Label(fr,text="Угол (°):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        ttk.Entry(fr,textvariable=self.rot_tgt,width=8,font=("Consolas",10)).pack(side=LEFT,padx=6)
        ttk.Button(fr,text="▶  Перейти",style="Accent.TButton",command=self._rot_goto).pack(side=LEFT)
        de=ttk.LabelFrame(f,text=" Де-ротация (Alt/Az) "); de.pack(fill=X)
        fr2=ttk.Frame(de); fr2.pack(padx=8,pady=6)
        ttk.Button(fr2,text="▶ ВКЛ (:r+#)",style="Green.TButton",command=lambda:self._send_raw(":r+#")).pack(side=LEFT,padx=4)
        ttk.Button(fr2,text="■ ВЫКЛ (:r-#)",command=lambda:self._send_raw(":r-#")).pack(side=LEFT,padx=4)

    def _tab_pec_align(self, p):
        lf=ttk.Frame(p); lf.pack(side=LEFT,fill=BOTH,expand=True,padx=6,pady=6)
        rf=ttk.Frame(p); rf.pack(side=RIGHT,fill=BOTH,expand=True,padx=6,pady=6)
        pf=ttk.LabelFrame(lf,text=" 📡  PEC "); pf.pack(fill=X,pady=(0,8))
        sr=ttk.Frame(pf); sr.pack(fill=X,padx=8,pady=(6,4))
        Label(sr,text="Статус:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT)
        Label(sr,textvariable=self.pec_status,bg=C_BG,fg=C_YEL,font=("Segoe UI",10,"bold"),width=20,anchor="w").pack(side=LEFT,padx=4)
        ttk.Button(sr,text="🔄",command=lambda:self._send_raw(":$QZ?#")).pack(side=LEFT)
        for txt,cmd,st in [("▶ Включить PEC",":$QZ+#","Green.TButton"),("■ Выключить PEC",":$QZ-#","TButton"),
                            ("⏺ Начать запись",":$QZ/#","Accent.TButton"),("💾 Сохранить в EEPROM",":$QZ!#","TButton"),
                            ("🗑 Очистить буфер",":$QZC#","Danger.TButton")]:
            ttk.Button(pf,text=txt,style=st,command=lambda c=cmd:self._send_raw(c)).pack(fill=X,padx=8,pady=2)
        bl=ttk.LabelFrame(lf,text=" ⚙  Люфт осей "); bl.pack(fill=X,pady=(0,8)); bl.columnconfigure(1,weight=1)
        for row,(ax,var) in enumerate([("Ось 1 (RA/Az):",self.bl_ax1),("Ось 2 (Dec/Alt):",self.bl_ax2)]):
            Label(bl,text=ax,bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=row,column=0,padx=8,pady=4,sticky="w")
            ttk.Entry(bl,textvariable=var,width=8,font=("Consolas",10)).grid(row=row,column=1,padx=4,sticky="w")
        ttk.Button(bl,text="💾  Применить люфт",command=self._set_backlash).grid(row=2,column=0,columnspan=2,padx=8,pady=5,sticky="ew")
        al=ttk.LabelFrame(rf,text=" ⭐  Выравнивание "); al.pack(fill=X,pady=(0,8))
        rn=ttk.Frame(al); rn.pack(fill=X,padx=8,pady=4)
        for n in range(1,10): ttk.Button(rn,text=str(n),width=3,command=lambda nn=n:self._send_raw(f":A{nn}#")).pack(side=LEFT,padx=2)
        for txt,cmd in [("➕ Добавить (:A+#)",":A+#"),("✅ Принять (:A:#)",":A:#"),("🗑 Сбросить (:AR#)",":AR#")]:
            ttk.Button(al,text=txt,command=lambda c=cmd:self._send_raw(c)).pack(fill=X,padx=8,pady=2)
        pol=ttk.LabelFrame(rf,text=" 🧭  Полярная юстировка "); pol.pack(fill=X)
        for s in ["1. GoTo яркая звезда 50–80° от полюса.","2. Центрируйте в окуляре.","3. Нажмите «Начать».","4. Доведите винтами Alt/Az."]:
            Label(pol,text=s,bg=C_BG,fg=C_DIM,font=("Segoe UI",8)).pack(anchor="w",padx=8)
        ttk.Button(pol,text="🧭  Начать (:AP#)",style="Accent.TButton",command=lambda:self._send_raw(":AP#")).pack(fill=X,padx=8,pady=8)

    def _tab_site(self, p):
        lf=ttk.Frame(p); lf.pack(side=LEFT,fill=BOTH,expand=True,padx=6,pady=6)
        rf=ttk.Frame(p); rf.pack(side=RIGHT,fill=BOTH,expand=True,padx=6,pady=6)
        cur=ttk.LabelFrame(lf,text=" 📍  Текущее "); cur.pack(fill=X,pady=(0,8))
        for lbl,var in [("Широта:",self.v_lat),("Долгота:",self.v_lon),("UTC смещ.:",self.v_utc)]:
            fr=ttk.Frame(cur); fr.pack(fill=X,padx=8,pady=2)
            Label(fr,text=lbl,bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=12,anchor="w").pack(side=LEFT)
            Label(fr,textvariable=var,bg=C_BG,fg=C_GREEN,font=("Consolas",10),width=18,anchor="w").pack(side=LEFT)
        br=ttk.Frame(cur); br.pack(fill=X,padx=8,pady=(0,6))
        ttk.Button(br,text="🔄 Широта",command=lambda:self._enqueue("LAT_SITE")).pack(side=LEFT,padx=2)
        ttk.Button(br,text="🔄 Долгота",command=lambda:self._enqueue("LON_SITE")).pack(side=LEFT,padx=2)
        ttk.Button(br,text="🔄 UTC",command=lambda:self._enqueue("UTC_SITE")).pack(side=LEFT,padx=2)
        nf=ttk.LabelFrame(lf,text=" ✏  Задать "); nf.pack(fill=X,pady=(0,8)); nf.columnconfigure(1,weight=1)
        for r,(lbl,var,hint) in enumerate([("Широта (+сев/–юж):",self.new_lat,"±ДД:ММ:СС"),
                                            ("Долгота (+вост/–зап):",self.new_lon,"±ДДД:ММ[:СС]"),
                                            ("Часовой пояс (MSK = +3):",self.new_utc,"±ЧЧ или ±ЧЧ:30 / :45")]):
            Label(nf,text=lbl,bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).grid(row=r,column=0,padx=8,pady=4,sticky="w")
            ttk.Entry(nf,textvariable=var,width=14,font=("Consolas",10)).grid(row=r,column=1,padx=4)
            Label(nf,text=hint,bg=C_BG,fg=C_DIM,font=("Segoe UI",8)).grid(row=r,column=2,padx=4)
        ttk.Button(nf,text="💾  Сохранить",style="Accent.TButton",command=self._save_site).grid(row=3,column=0,columnspan=3,padx=8,pady=6,sticky="ew")
        Label(nf,text="Знаки здесь привычные: восток «+», Москва = UTC+3.\n"
                      "OnStep хранит долготу и пояс по соглашению LX200,\n"
                      "с обратным знаком — программа переворачивает их сама\n"
                      "при записи и при чтении. После «Сохранить» значения\n"
                      "перечитываются из монтировки для проверки.",
              bg=C_BG,fg=C_DIM,font=("Segoe UI",8),justify=LEFT,anchor="w"
              ).grid(row=4,column=0,columnspan=3,padx=8,pady=(0,6),sticky="w")
        sl=ttk.LabelFrame(rf,text=" 🗄  Слоты сайтов "); sl.pack(fill=X,pady=(0,8))
        for i in range(4):
            fr=ttk.Frame(sl); fr.pack(fill=X,padx=8,pady=3)
            Label(fr,text=f"Сайт {i+1}:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=7,anchor="w").pack(side=LEFT)
            ttk.Entry(fr,textvariable=self.site_names[i],width=14,font=("Consolas",9)).pack(side=LEFT,padx=4)
            ttk.Button(fr,text="Актив.",width=7,command=lambda n=i+1:self._send_raw(f":W{n}#")).pack(side=LEFT,padx=2)
            ttk.Button(fr,text="💾",width=3,command=lambda n=i:self._save_site_name(n)).pack(side=LEFT)

    def _tab_outputs(self, p):
        f=ttk.Frame(p,padding=10); f.pack(fill=BOTH,expand=True)
        Label(f,text="Управление аксессуарами — нагреватели / реле / PWM",bg=C_BG,fg=C_ACC,font=("Segoe UI",11,"bold")).pack(pady=(0,8))
        names=["Нагреватель 1","Нагреватель 2","Нагреватель 3","Нагреватель 4","Реле 5","Реле 6","PWM 7","PWM 8"]
        gf=Frame(f,bg=C_BG); gf.pack(fill=BOTH,expand=True)
        for i in range(8):
            r,c=divmod(i,4)
            bx=LabelFrame(gf,text=f"  {names[i]}  ",bg=C_BG,fg=C_ACC,font=("Segoe UI",8,"bold"),bd=1,relief="solid")
            bx.grid(row=r,column=c,padx=5,pady=5,sticky="nsew"); gf.columnconfigure(c,weight=1)
            vl=Label(bx,text="0",bg=C_BG,fg=C_GREEN,font=("Consolas",10,"bold"))
            Checkbutton(bx,text="ВКЛ",variable=self.out_on[i],bg=C_BG,fg=C_FG,selectcolor=C_BG3,
                        activebackground=C_BG,activeforeground=C_FG,font=("Segoe UI",9),
                        command=lambda n=i:self._toggle_output(n)).pack(pady=(4,0))
            vl.pack()
            Scale(bx,from_=0,to=255,orient=HORIZONTAL,length=100,variable=self.out_pwm[i],
                  bg=C_BG,fg=C_FG,troughcolor=C_BG3,highlightbackground=C_BG,sliderrelief="flat",showvalue=False,
                  command=lambda v,n=i,l=vl:self._set_pwm(n,v,l)).pack(padx=4,pady=(0,6))

    # ══════════════════════════════════════════════════════════════════
    #  ВКЛАДКА ⚙ КОНФИГУРАЦИЯ
    # ══════════════════════════════════════════════════════════════════
    def _tab_config(self, p):
        outer, cfg_done = scrollable_area(p)
        self._cfg_scroll_done = cfg_done

        hdr=Frame(outer,bg=C_BG); hdr.pack(fill=X,padx=10,pady=(8,2))
        Label(hdr,text="⚙  Конфигурация монтировки OnStep/OnStepX",bg=C_BG,fg=C_ACC,font=("Segoe UI",13,"bold")).pack(side=LEFT)
        ttk.Button(hdr,text="📥  Считать всё",style="Accent.TButton",command=self._cfg_read_all).pack(side=RIGHT,padx=4)
        ttk.Button(hdr,text="🔓 Advanced ON",style="Orange.TButton",command=self._cfg_enable_advanced).pack(side=RIGHT,padx=4)
        Label(outer,textvariable=self.cfg_status,bg=C_BG2,fg=C_YEL,font=("Segoe UI",8),anchor="w").pack(fill=X,padx=10,pady=(0,4))
        Label(outer,text="  ⚠  Запись параметров → NV/EEPROM. Некорректные значения нарушат работу монтировки!",
              bg="#221100",fg=C_ORG,font=("Segoe UI",8),wraplength=700,justify=LEFT).pack(fill=X,padx=10,pady=(0,8))

        mf=ttk.LabelFrame(outer,text=" 🔭  Тип монтировки  (:GXEM# / :SXEM,n#) ")
        mf.pack(fill=X,padx=10,pady=4)
        fr=ttk.Frame(mf); fr.pack(fill=X,padx=10,pady=8)
        Label(fr,text="Тип:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=14,anchor="w").pack(side=LEFT)
        ttk.Combobox(fr,textvariable=self.cfg_mount_type,values=list(MT_CODES.keys()),
                     width=18,state="readonly",font=("Segoe UI",10)).pack(side=LEFT,padx=6)
        Label(fr,text="(ответ :GXEM#):",bg=C_BG,fg=C_DIM,font=("Segoe UI",9)).pack(side=LEFT,padx=(12,2))
        Label(fr,textvariable=self.cfg_mount_raw,bg=C_BG,fg=C_GREEN,font=("Consolas",10),width=6,anchor="w").pack(side=LEFT)
        ttk.Button(fr,text="📥 Считать",command=lambda:self._enqueue("GX_EM",":GXEM#")).pack(side=LEFT,padx=4)
        ttk.Button(fr,text="💾 Записать",style="Accent.TButton",command=self._cfg_write_mount).pack(side=LEFT,padx=4)
        Label(mf,text="  GEM=1 · Fork=2 · AltAzm=3  |  вступает в силу после перезагрузки!",
              bg=C_BG,fg=C_DIM,font=("Segoe UI",8)).pack(anchor="w",padx=10,pady=(0,6))

        for n, ax_vars, ax_drv_lbl, gx_tag, worm_var in [
            (1, self.ax1, self.ax1_driver_lbl, "GX_A1", self.ax1_worm),
            (2, self.ax2, self.ax2_driver_lbl, "GX_A2", None),
        ]:
            gx_cmd = f":GXA{n}#"
            sx_cmd = f"A{n}"
            lbl_t = "1  (RA / Azimuth)" if n==1 else "2  (Dec / Altitude)"
            af=ttk.LabelFrame(outer, text=f" 🔩  Ось {lbl_t}  (:GXA{n}# / :SXA{n},…#) ")
            af.pack(fill=X,padx=10,pady=4)
            hf=Frame(af,bg=C_BG); hf.pack(fill=X,padx=10,pady=(6,2))
            ttk.Button(hf,text=f"📥 Считать ось {n}",
                       command=lambda t=gx_tag,c=gx_cmd:self._cfg_read_axis_btn(t,c)).pack(side=LEFT,padx=3)
            ttk.Button(hf,text=f"💾 Записать ось {n}",style="Accent.TButton",
                       command=lambda nn=n,sc=sx_cmd,av=ax_vars:self._cfg_write_axis(nn,sc,av)).pack(side=LEFT,padx=3)
            ttk.Button(hf,text="↩ Вернуть (Revert)",
                       command=lambda sc=sx_cmd:self._confirm_send(f":SX{sc},R#")).pack(side=LEFT,padx=3)
            df=Frame(af,bg=C_BG); df.pack(fill=X,padx=10,pady=2)
            Label(df,text="Тип драйвера:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=26,anchor="w").pack(side=LEFT)
            Label(df,textvariable=ax_drv_lbl,bg=C_BG,fg=C_ACC,font=("Segoe UI",9,"bold"),anchor="w").pack(side=LEFT,padx=4)
            for lbl2,var,w,tip in [
                ("Шагов / градус (stepsPerMeasure)",ax_vars["spm"],   12,"= шаги_мотора × микрошаги × редукция / 360"),
                ("Микрошаги — tracking",             ax_vars["ustep"], 6, "1/2/4/8/16/32/64/128/256"),
                ("Микрошаги — goto/slew",             ax_vars["ustep_goto"],6,"OFF = как tracking"),
                ("IHOLD (мА) — стояние",             ax_vars["ihold"], 7, "0–3000 мА; OFF = IRUN÷2"),
                ("IRUN  (мА) — слежение",            ax_vars["irun"],  7, "0–3000 мА"),
                ("IGOTO (мА) — слюирование",         ax_vars["igoto"], 7, "0–3000 мА; OFF = IRUN"),
                ("Лимит MIN (°)",                     ax_vars["min"],   7, "Ось 1: −90..−360 / Ось 2: −90..0"),
                ("Лимит MAX (°)",                     ax_vars["max"],   7, "Ось 1: 90..360 / Ось 2: 0..90"),
            ]:
                rf2=Frame(af,bg=C_BG); rf2.pack(fill=X,padx=10,pady=2)
                Label(rf2,text=lbl2+":",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=30,anchor="w").pack(side=LEFT)
                ttk.Entry(rf2,textvariable=var,width=w,font=("Consolas",10)).pack(side=LEFT,padx=4)
                Label(rf2,text=tip,bg=C_BG,fg=C_DIM,font=("Segoe UI",8)).pack(side=LEFT,padx=6)
            rvf=Frame(af,bg=C_BG); rvf.pack(fill=X,padx=10,pady=(2,4))
            ttk.Checkbutton(rvf,text="🔃  Реверс направления",variable=ax_vars["reverse"]).pack(side=LEFT)
            pid_f=ttk.LabelFrame(af,text=" Параметры сервопривода (PID) ")
            pid_f.pack(fill=X,padx=10,pady=(0,4))
            for ((l3,v3),(l4,v4)) in [(("P (tracking)",ax_vars["p"]),("P (goto)",ax_vars["pgoto"])),
                                       (("I (tracking)",ax_vars["i"]),("I (goto)",ax_vars["igoto_pid"])),
                                       (("D (tracking)",ax_vars["d"]),("D (goto)",ax_vars["dgoto"]))]:
                rf3=Frame(pid_f,bg=C_BG); rf3.pack(fill=X,padx=8,pady=1)
                for ll,vv in [(l3,v3),(l4,v4)]:
                    Label(rf3,text=ll+":",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=14,anchor="w").pack(side=LEFT)
                    ttk.Entry(rf3,textvariable=vv,width=8,font=("Consolas",9)).pack(side=LEFT,padx=4)
            if worm_var is not None:
                wf=Frame(af,bg=C_BG); wf.pack(fill=X,padx=10,pady=(0,8))
                Label(wf,text="Шагов / оборот червяка (PEC)  :GXE7#:",bg=C_BG,fg=C_DIM,font=("Segoe UI",9),width=38,anchor="w").pack(side=LEFT)
                ttk.Entry(wf,textvariable=worm_var,width=10,font=("Consolas",10)).pack(side=LEFT,padx=4)
                Label(wf,text="= (шагов/° × 360) / ред.червяка",bg=C_BG,fg=C_DIM,font=("Segoe UI",8)).pack(side=LEFT,padx=6)
                ttk.Button(wf,text="📥",width=3,command=lambda:self._enqueue("GX_E7",":GXE7#")).pack(side=LEFT,padx=2)
                ttk.Button(wf,text="💾",width=3,style="Accent.TButton",
                           command=lambda wv=worm_var:self._send_raw(f":SXE7,{wv.get()}#")).pack(side=LEFT,padx=2)

        cf = ttk.LabelFrame(outer, text=" 🧮  Калькулятор шагов")
        cf.pack(fill=X, padx=10, pady=4)
        Label(cf, text="  Шагов/° = (шаги_мотора × микрошаги × GR1 × GR2) ÷ 360\n  Шагов/оборот_червяка = Шагов/° × 360 ÷ GR2",
              bg=C_BG, fg=C_DIM, font=("Segoe UI", 8), justify=LEFT).pack(anchor="w", padx=10, pady=(4, 2))
        inp = Frame(cf, bg=C_BG); inp.pack(fill=X, padx=10, pady=4)
        row1 = Frame(inp, bg=C_BG); row1.pack(fill=X, pady=1)
        Label(row1, text="Шаги/об мотора:", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9), width=14, anchor="w").pack(side=LEFT)
        ttk.Entry(row1, textvariable=self.calc_fs, width=8, font=("Consolas", 10)).pack(side=LEFT, padx=(0, 20))
        Label(row1, text="Микрошаги:", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9), width=10, anchor="w").pack(side=LEFT)
        ttk.Entry(row1, textvariable=self.calc_us, width=6, font=("Consolas", 10)).pack(side=LEFT)
        row2 = Frame(inp, bg=C_BG); row2.pack(fill=X, pady=1)
        Label(row2, text="GR1 (редуктор):", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9), width=14, anchor="w").pack(side=LEFT)
        ttk.Entry(row2, textvariable=self.calc_gr1, width=8, font=("Consolas", 10)).pack(side=LEFT, padx=(0, 20))
        Label(row2, text="GR2 (червяк):", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9), width=10, anchor="w").pack(side=LEFT)
        ttk.Entry(row2, textvariable=self.calc_gr2, width=8, font=("Consolas", 10)).pack(side=LEFT)
        res = Frame(cf, bg=C_BG); res.pack(fill=X, padx=10, pady=(0, 4))
        Label(res, text="Шагов/°:", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9)).pack(side=LEFT)
        Label(res, textvariable=self.calc_spd, bg=C_BG, fg=C_GREEN, font=("Consolas", 13, "bold"), width=14, anchor="w").pack(side=LEFT, padx=6)
        Label(res, text="Шагов/об.червяка:", bg=C_BG, fg=C_DIM, font=("Segoe UI", 9)).pack(side=LEFT)
        Label(res, textvariable=self.calc_spr, bg=C_BG, fg=C_GREEN, font=("Consolas", 13, "bold"), width=12, anchor="w").pack(side=LEFT, padx=6)
        br2 = Frame(cf, bg=C_BG); br2.pack(fill=X, padx=10, pady=(0, 8))
        ttk.Button(br2, text="▶  Рассчитать", style="Accent.TButton", command=self._calc_steps).pack(side=LEFT, padx=3)
        ttk.Button(br2, text="→ Применить к Оси 1", command=lambda: self._calc_apply(1)).pack(side=LEFT, padx=3)
        ttk.Button(br2, text="→ Применить к Оси 2", command=lambda: self._calc_apply(2)).pack(side=LEFT, padx=3)

        cfg_done()   # колесо мыши по всей вкладке

    def _tab_service(self, p):
        f=ttk.Frame(p,padding=10); f.pack(fill=BOTH,expand=True)
        inf=ttk.LabelFrame(f,text=" 📋  Информационные запросы "); inf.pack(fill=X,pady=(0,8)); inf.columnconfigure((0,1,2),weight=1)
        for i,(txt,tag,cmd) in enumerate([
            ("Продукт :GVP#","FW_PROD",":GVP#"),("Версия :GVN#","FW_VER",":GVN#"),("Дата ПО :GVD#","FW_DATE",":GVD#"),
            ("Статус :GW#","STATUS",":GW#"),("Тип монт. :GXEM#","GX_EM",":GXEM#"),("Ось1 :GXA1#","GX_A1",":GXA1#"),
            ("Ось2 :GXA2#","GX_A2",":GXA2#"),("Шагов/чер. :GXE7#","GX_E7",":GXE7#"),("Lat :Gt#","LAT_SITE",":Gt#"),
            ("Меридиан :Gm#","PIER",":Gm#"),
        ]):
            r,c=divmod(i,3)
            ttk.Button(inf,text=txt,command=lambda t=tag,cc=cmd:self._enqueue(t,cc)).grid(row=r,column=c,padx=3,pady=2,sticky="ew")
        tf=ttk.LabelFrame(f,text=" ⏱  Время / Дата "); tf.pack(fill=X,pady=(0,8))
        tr=ttk.Frame(tf); tr.pack(fill=X,padx=8,pady=6)
        ttk.Button(tr,text="⏱ Синхр. с ПК",style="Accent.TButton",command=self._sync_datetime).pack(side=LEFT,padx=4)
        ttk.Button(tr,text="🔄 Время",command=lambda:self._enqueue("LTIME",":GL#")).pack(side=LEFT,padx=4)
        ttk.Button(tr,text="🔄 Дата",command=lambda:self._enqueue("DATE",":GC#")).pack(side=LEFT,padx=4)

        # ── зависимости Python ──────────────────────────────────────
        dp=ttk.LabelFrame(f,text=" 📦  Зависимости Python "); dp.pack(fill=X,pady=(0,8))
        Label(dp,textvariable=self.dep_status,bg=C_BG,fg=C_YEL,font=("Consolas",9),
              anchor="w",justify=LEFT,wraplength=820).pack(fill=X,padx=8,pady=(6,2))
        dr=ttk.Frame(dp); dr.pack(fill=X,padx=8,pady=(0,6))
        ttk.Button(dr,text="🔍 Проверить",command=self._deps_check).pack(side=LEFT,padx=3)
        ttk.Button(dr,text="⬇ Установить недостающие",style="Accent.TButton",
                   command=self._deps_install).pack(side=LEFT,padx=3)
        Label(dr,text="журнал установки — внизу окна",bg=C_BG,fg=C_DIM,
              font=("Segoe UI",8)).pack(side=LEFT,padx=8)

        sf2=ttk.LabelFrame(f,text=" ⚠  Системные операции "); sf2.pack(fill=X,pady=(0,8))
        for txt,cmd,st in [("🔄  Перезагрузить (:ERESET#)",":ERESET#","Danger.TButton"),
                            ("🗑  Сброс EEPROM (:ENVRESET#)",":ENVRESET#","Danger.TButton"),
                            ("🔔  Пищалка ВКЛ",":SXX9:1#","TButton"),("🔇  Пищалка ВЫКЛ",":SXX9:0#","TButton")]:
            ttk.Button(sf2,text=txt,style=st,command=lambda c=cmd:self._confirm_send(c)).pack(fill=X,padx=8,pady=2)
        man=ttk.LabelFrame(f,text=" ⌨  Ручная LX200 команда "); man.pack(fill=X)
        fr=ttk.Frame(man); fr.pack(fill=X,padx=8,pady=6)
        Label(fr,text=":",bg=C_BG,fg=C_ACC,font=("Consolas",12,"bold")).pack(side=LEFT)
        e=ttk.Entry(fr,textvariable=self.manual_cmd,font=("Consolas",10))
        e.pack(side=LEFT,fill=X,expand=True,padx=2); e.bind("<Return>",lambda _:self._send_manual())
        ttk.Button(fr,text="▶ ОТПРАВИТЬ",style="Accent.TButton",command=self._send_manual).pack(side=LEFT,padx=6)
        self.root.after(600, self._deps_check)

    # ─── ЗАВИСИМОСТИ ────────────────────────────────────────────────
    def _deps_check(self):
        rows = []
        for mod, pkg, req, why in REQUIREMENTS:
            if _module_present(mod):
                rows.append(f"✅ {pkg:<10} v{module_version(mod):<10} — {why}")
            else:
                mark = "❌" if req else "⚠"
                rows.append(f"{mark} {pkg:<10} {'НЕ УСТАНОВЛЕН':<11} — {why}")
        rows.append(f"🐍 Python {sys.version.split()[0]}"
                    f"  ({'venv' if _in_venv() else 'системное окружение'})")
        self.dep_status.set("\n".join(rows))

    def _deps_install(self):
        if self._deps_busy:
            return
        miss = missing_requirements()
        if not miss:
            messagebox.showinfo("Зависимости", "Все библиотеки уже установлены.")
            return
        names = ", ".join(m[1] for m in miss)
        if not messagebox.askyesno("Установка", f"Установить пакеты: {names}?"):
            return
        self._deps_busy = True
        self.dep_status.set(f"⏳ Устанавливаю: {names}…")
        threading.Thread(target=self._deps_worker, args=(miss,), daemon=True).start()

    def _deps_worker(self, miss):
        log = lambda m: self._gui(self._log, m, "cfg")
        for mod, pkg, req, why in miss:
            log(f"📦 Установка {pkg}…")
            pip_install(pkg, log)
        _refresh_import_paths()
        self._gui(self._deps_check)
        self._gui(self._log, "📦 Установка зависимостей завершена", "ok")
        self._deps_busy = False

    def _build_log_bar(self):
        bar=ttk.Frame(self.root); self.log_bar=bar
        bar.pack(side=BOTTOM,fill=X,padx=6,pady=(0,4))
        hdr=Frame(bar,bg=C_BG); hdr.pack(fill=X)
        Label(hdr,text=" Журнал команд ",bg=C_BG,fg=C_ACC,font=("Segoe UI",9,"bold")).pack(side=LEFT)
        Button(hdr,text="Очистить",bg=C_BG3,fg=C_FG,relief="flat",font=("Segoe UI",8),command=self._clear_log).pack(side=RIGHT)
        fr2=Frame(bar,bg=C_BG); fr2.pack(fill=X)
        self.log_w=Text(fr2,height=5,font=("Consolas",8),bg=C_LOG,fg=C_GREEN,
                        insertbackground=C_FG,relief="flat",bd=1,
                        highlightthickness=1,highlightbackground=C_BG3,state="disabled")
        sb=ttk.Scrollbar(fr2,command=self.log_w.yview); self.log_w.configure(yscrollcommand=sb.set)
        sb.pack(side=RIGHT,fill=Y); self.log_w.pack(fill=X,side=LEFT,expand=True)
        for tag,col in [("send",C_ACC),("recv",C_GREEN),("err",C_RED),
                         ("info",C_YEL),("ok","#88ff88"),("dim",C_DIM),("cfg",C_ORG)]:
            self.log_w.tag_configure(tag,foreground=col)

    # ═══════════════════════════════════════════════════════════════
    #  ПОДКЛЮЧЕНИЕ
    # ═══════════════════════════════════════════════════════════════
    @staticmethod
    def _port_label(p) -> str:
        desc = (getattr(p, "description", "") or "").strip()
        if not desc or desc.lower() in ("n/a", "unknown"):
            return p.device
        return f"{p.device}  —  {desc}"

    @staticmethod
    def _port_id(label: str) -> str:
        if not label:
            return ""
        return label.split("  —  ", 1)[0].strip()

    def _refresh_ports(self):
        labels = [self._port_label(p) for p in serial.tools.list_ports.comports()]
        self.combo_port["values"] = labels
        cur_id = self._port_id(self.combo_port.get())
        match = next((l for l in labels if self._port_id(l) == cur_id), None)
        self.combo_port.set(match or (labels[0] if labels else "Нет портов"))

    def on_mode_change(self, _=None):
        for w in [self._lp1,self.combo_port,self.entry_ip,self._lp2,self.combo_baud,self.entry_tcp]:
            w.grid_remove()
        if self.conn_mode.get()=="Serial":
            self._refresh_ports()
            self._lp1.config(text="Порт:"); self._lp2.config(text="Baud:")
            self._lp1.grid(row=0,column=2,padx=(0,3)); self.combo_port.grid(row=0,column=3,padx=(0,10))
            self._lp2.grid(row=0,column=4,padx=(0,3)); self.combo_baud.grid(row=0,column=5,padx=(0,10))
        else:
            self._lp1.config(text="IP-адрес:"); self._lp2.config(text="TCP-порт:")
            self._lp1.grid(row=0,column=2,padx=(0,3)); self.entry_ip.grid(row=0,column=3,padx=(0,10))
            self._lp2.grid(row=0,column=4,padx=(0,3)); self.entry_tcp.grid(row=0,column=5,padx=(0,10))

    def connect(self):
        self.disconnect(); threading.Thread(target=self._connect_worker, daemon=True).start()

    def _connect_worker(self):
        mode=self.conn_mode.get(); bs=self.combo_baud.get()
        rates=self.BAUD_RATES if bs=="AUTO" else [int(bs)]
        for rate in rates:
            self._gui(self._log,f"Попытка {mode} @ {rate}…","info")
            try:
                port_dev = self._port_id(self.combo_port.get())
                t = SerialTransport(port_dev, rate) if mode=="Serial" \
                    else SocketTransport(self.entry_ip.get(),int(self.entry_tcp.get()))
                t.open()
            except Exception as e:
                self._gui(self._log,f"  ✗ {e}","err"); continue
            try:
                t.write(b":GVP#"); time.sleep(0.6); resp=t.read_available()
            except Exception as e:
                self._gui(self._log,f"  ✗ пинг: {e}","err"); t.close(); continue
            if not resp and bs=="AUTO":
                self._gui(self._log,f"  Нет ответа @ {rate}","dim"); t.close(); continue
            try: t.read_available()
            except: pass
            with self._transport_lock:
                self._transport=t
            self._running=True
            lbl=f"{rate}" if mode=="Serial" else "WiFi"
            self._gui(self.v_conn.set,f"✅ Подключено ({lbl})")
            self._gui(self._log,f"✅ Подключено: {t}","ok")
            threading.Thread(target=self._reader_loop,daemon=True).start()
            self._gui(self._schedule_poll)
            self._gui(self._initial_query)
            return
        self._gui(self._log,"❌ Не удалось подключиться","err")
        self._gui(self.v_conn.set,"❌ ОШИБКА")

    def disconnect(self):
        self._running=False
        with self._transport_lock:
            if self._transport:
                self._transport.close()
                self._transport=None
        self.v_conn.set("⊘ ОТКЛЮЧЕНО")
        self._cq.clear(); self._cq_active_tag = ""; self._acks.clear()

    # ═══════════════════════════════════════════════════════════════
    #  ЧТЕНИЕ
    # ═══════════════════════════════════════════════════════════════
    def _reader_loop(self):
        buf=""
        while self._running:
            with self._transport_lock:
                t = self._transport
            if t is None or not t.is_open():
                break
            try:
                raw = t.read_available()
            except Exception as e:
                self._gui(self._log,f"Ошибка чтения: {e}","err"); break
            if raw:
                buf += raw.decode(errors="ignore")
                # ответы «1»/«0» на команды записи идут без «#» — снимаем их
                # первыми, пока ожидание не устарело
                while self._acks and (time.time() - self._acks[0][2]) > 2.5:
                    lb, cm, _ = self._acks.popleft()
                    self._gui(self._log, f"  ⚠ {lb}: монтировка не подтвердила «{cm}»", "err")
                while self._acks and buf and buf[0] in "01":
                    lb, cm, _ = self._acks.popleft()
                    ch, buf = buf[0], buf[1:]
                    self._gui(self._ack_result, lb, cm, ch)
                while "#" in buf:
                    msg,buf=buf.split("#",1)
                    self._gui(self._parse_msg, msg+"#")
            time.sleep(0.02)
        self._gui(self._log,"— поток чтения завершён —","dim")

    def _parse_msg(self, msg: str):
        self._log(f"◄ {msg}","recv")
        c = msg.rstrip("#").strip()
        if not c: return

        if self._cq_active_tag:
            if self._cq_consume(c):
                return
            self._log(
                f"  ⚠ Тег «{self._cq_active_tag}»: "
                f"ответ «{c}» не прошёл валидацию — пропускаем",
                "err"
            )

        if c.startswith("FT") and c[2:].lstrip("-").isdigit():
            n=self.foc_num.get()-1; self.foc_pos[n].set(c[2:])
            if self._foc_pos_lbl: self._foc_pos_lbl.config(text=c[2:])
            return
        if c.startswith("Ft") and re.match(r"^[+\-]?\d+(\.\d+)?$", c[2:]):
            n=self.foc_num.get()-1; self.foc_temp[n].set(c[2:])
            if self._foc_temp_lbl: self._foc_temp_lbl.config(text=c[2:]+" °C")
            return

        pec = {"pA":"Активен (воспр.)","p/":"Запись…","p+":"Включён","p-":"Выключен"}
        if c in pec: self.pec_status.set(pec[c]); return

    # ═══════════════════════════════════════════════════════════════
    #  ОПРОС  —  разбит по частоте, чтобы не перегружать поток
    # ═══════════════════════════════════════════════════════════════
    def _schedule_poll(self): self._poll()

    def _poll(self):
        if not self._running: return
        if self._cq_paused:
            self.root.after(3000, self._poll)
            return

        self._poll_count += 1
        n = self._poll_count

        # ── каждые 3 с: статус, меридиан, время, координаты ─────────
        self._enqueue("STATUS")
        self._enqueue("PIER",   ":Gm#")
        self._enqueue("LTIME",  ":GL#")
        if self.auto_upd.get():
            self._enqueue("RA");  self._enqueue("DEC")
            self._enqueue("ALT"); self._enqueue("AZ")

        # ── каждые 15 с (каждый 5-й тик): звёздное время + дата ─────
        if n % 5 == 0:
            self._enqueue("LST",  ":GS#")
            self._enqueue("DATE", ":GC#")

        # ── каждые 30 с (каждый 10-й тик): сайт + версия прошивки ───
        if n % 10 == 0:
            self._enqueue("LAT_SITE", ":Gt#")
            self._enqueue("LON_SITE", ":Gg#")
            self._enqueue("UTC_SITE", ":GG#")
            self._enqueue("FW_PROD",  ":GVP#")
            self._enqueue("FW_VER",   ":GVN#")
            self._enqueue("FW_DATE",  ":GVD#")

        self.root.after(3000, self._poll)

    def _initial_query(self):
        """Полный опрос сразу при подключении."""
        for tag, cmd in [
            ("FW_PROD",  ":GVP#"),
            ("FW_VER",   ":GVN#"),
            ("FW_DATE",  ":GVD#"),
            ("STATUS",   ":GW#"),
            ("PIER",     ":Gm#"),
            ("RA",       ":GR#"),
            ("DEC",      ":GD#"),
            ("ALT",      ":GA#"),
            ("AZ",       ":GZ#"),
            ("LTIME",    ":GL#"),
            ("DATE",     ":GC#"),
            ("LST",      ":GS#"),
            ("LAT_SITE", ":Gt#"),
            ("LON_SITE", ":Gg#"),
            ("UTC_SITE", ":GG#"),
        ]:
            self._enqueue(tag, cmd)

    def _poll_full(self):
        """Принудительный полный опрос по кнопке."""
        for tag, cmd in [
            ("FW_PROD",  ":GVP#"), ("FW_VER",   ":GVN#"), ("FW_DATE",  ":GVD#"),
            ("STATUS",   ":GW#"),  ("PIER",     ":Gm#"),
            ("RA",       ":GR#"),  ("DEC",      ":GD#"),
            ("ALT",      ":GA#"),  ("AZ",       ":GZ#"),
            ("LST",      ":GS#"),  ("LTIME",    ":GL#"),  ("DATE",     ":GC#"),
            ("LAT_SITE", ":Gt#"),  ("LON_SITE", ":Gg#"),  ("UTC_SITE", ":GG#"),
        ]:
            self._enqueue(tag, cmd)

    # ═══════════════════════════════════════════════════════════════
    #  КОНФИГУРАЦИЯ
    # ═══════════════════════════════════════════════════════════════
    def _cfg_read_all(self):
        if not self._running:
            messagebox.showwarning("Нет подключения","Сначала подключитесь к контроллеру."); return
        self._cq.clear()
        self._cq_active_tag = ""
        self._cq_paused = True
        self._cfg_enable_advanced()
        items = [("GX_EM",":GXEM#"),("GX_A1",":GXA1#"),("GX_A2",":GXA2#"),("GX_E7",":GXE7#")]
        self._cq_total = len(items)
        self.cfg_status.set("⏳ Считывание конфигурации…")
        for tag, cmd in items:
            self._enqueue(tag, cmd)

    def _cfg_read_axis_btn(self, tag: str, cmd: str):
        if not self._running: return
        self._cq.clear()
        self._cq_active_tag = ""
        self._cq_paused = True
        n_extra = 1 if tag == "GX_A1" else 0
        self._cq_total = 1 + n_extra
        self.cfg_status.set(f"⏳ Читаем ось {tag[-1]}…")
        self._enqueue(tag, cmd)
        if n_extra: self._enqueue("GX_E7", ":GXE7#")

    def _cfg_enable_advanced(self):
        self._send_raw(":SXAC,0#")
        self.cfg_adv_en.set(True)
        self._log("🔓 Advanced Configuration ВКЛЮЧЕНА (:SXAC,0#)","cfg")
        self.cfg_status.set("🔓 Advanced Configuration включена")

    def _cfg_write_mount(self):
        code = MT_CODES.get(self.cfg_mount_type.get(),"1")
        self._send_raw(f":SXEM,{code}#")
        self._log(f"💾 Тип монтировки → {self.cfg_mount_type.get()} (код {code})","cfg")

    def _cfg_write_axis(self, n: int, sx: str, av: dict):
        spm = av["spm"].get().strip()
        rev = "-2" if av["reverse"].get() else "-1"
        mn  = av["min"].get().strip(); mx = av["max"].get().strip()
        def nv(x): return "-1" if x.upper()=="OFF" else x
        ustep = nv(av["ustep"].get()); ustepG = nv(av["ustep_goto"].get())
        ih = nv(av["ihold"].get()); ir = nv(av["irun"].get()); ig = nv(av["igoto"].get())
        v = f"{spm},{rev},{mn},{mx},{ustep},{ustepG},{ih},{ir},{ig},-1"
        full_cmd = f":SX{sx},{v}#"
        if not messagebox.askyesno("Подтверждение",f"Записать ось {n}?\n\n{full_cmd}\n\nЗначения корректны?",icon="warning"):
            return
        self._send_raw(full_cmd)
        if n==1:
            worm=self.ax1_worm.get().strip()
            self.root.after(200, lambda: self._send_raw(f":SXE7,{worm}#"))

    def _calc_steps(self):
        try:
            fs = float(self.calc_fs.get())
            us = float(self.calc_us.get())
            gr1 = float(self.calc_gr1.get())
            gr2 = float(self.calc_gr2.get())
            spd = (fs * us * gr1 * gr2) / 360.0
            spr = (spd * 360.0) / gr2
            self.calc_spd.set(f"{spd:.2f}")
            self.calc_spr.set(f"{int(round(spr))}")
            self._log(f"📐 Расчёт: {fs}×{us}×{gr1}×{gr2}/360 = {spd:.2f} шаг/°, оборот червяка = {int(round(spr))} шаг", "cfg")
        except ValueError:
            messagebox.showerror("Ошибка", "Проверьте числа во всех полях!")
            self._log("❌ Ошибка расчёта: неверные числа", "err")

    def _calc_apply(self, axis: int):
        if self.calc_spd.get() == "—":
            messagebox.showinfo("Сначала рассчитайте", "Нажмите «Рассчитать».")
            return
        ax = self.ax1 if axis == 1 else self.ax2
        ax["spm"].set(str(round(float(self.calc_spd.get()), 2)))
        if axis == 1:
            self.ax1_worm.set(self.calc_spr.get())
        self._log(f"📝 Применено к оси {axis}: stepsPerMeasure = {self.calc_spd.get()}", "ok")

    # ═══════════════════════════════════════════════════════════════
    #  ОТПРАВКА
    # ═══════════════════════════════════════════════════════════════
    def _send_ack(self, cmd: str, label: str):
        """Отправить команду, ответ которой — «1» (успех) или «0» (отказ).

        Такие ответы приходят без «#», поэтому читающий поток забирает их
        отдельно (см. _reader_loop) — иначе они склеиваются со следующим
        ответом и портят его разбор.
        """
        self._acks.append((label, cmd, time.time()))
        self._send_raw(cmd)

    def _ack_result(self, label: str, cmd: str, ch: str):
        if ch == "1":
            self._log(f"  ✅ {label}: принято монтировкой", "ok")
        else:
            self._log(f"  ❌ {label}: монтировка отклонила «{cmd}» (ответ 0)", "err")

    def _send_raw(self, cmd: str):
        with self._transport_lock:
            t = self._transport
        if not self._running or t is None:
            return
        try:
            t.write(cmd.encode())
            self._log(f"► {cmd}","send")
        except Exception as e:
            self._log(f"Ошибка отправки: {e}","err")

    def _send_manual(self):
        cmd=self.manual_cmd.get().strip()
        if not cmd: return
        if not cmd.startswith(":"): cmd=":"+cmd
        if not cmd.endswith("#"):   cmd+="#"
        self._send_raw(cmd); self.manual_cmd.set("")
    # ═══════════════════════════════════════════════════════════════
    #  ПОДСКАЗКИ (tooltips)
    # ═══════════════════════════════════════════════════════════════
    def _attach_tip(self, widget, text: str):
        """Всплывающая подсказка для любого виджета Tk/ttk."""
        if getattr(widget, "_has_tip", False):
            return
        widget._has_tip = True
        tip = {"win": None}

        def show(_=None):
            if tip["win"] is not None:
                return
            try:
                x = widget.winfo_rootx() + 12
                y = widget.winfo_rooty() + widget.winfo_height() + 6
                win = Toplevel(widget)
                win.wm_overrideredirect(True)
                win.wm_geometry(f"+{x}+{y}")
                Label(win, text=text, bg="#1a1a2e", fg=C_FG,
                      font=("Segoe UI", 8), justify=LEFT,
                      relief="solid", bd=1, padx=6, pady=4).pack()
                tip["win"] = win
            except Exception:
                tip["win"] = None

        def hide(_=None):
            if tip["win"] is not None:
                try:
                    tip["win"].destroy()
                except Exception:
                    pass
                tip["win"] = None

        widget.bind("<Enter>",       show, add="+")
        widget.bind("<Leave>",       hide, add="+")
        widget.bind("<ButtonPress>", hide, add="+")

    def _install_tooltips(self):
        """Обойти всё дерево виджетов и навесить подсказки по тексту."""
        def text_of(w):
            try:
                if isinstance(w, (ttk.Button, Button, ttk.Checkbutton,
                                   ttk.Radiobutton, ttk.Label, Label)):
                    t = w.cget("text")
                    if t:
                        return str(t)
            except Exception:
                pass
            return ""

        def walk(w):
            t = text_of(w).strip()
            if t and t in TOOLTIPS:
                self._attach_tip(w, f"{t}\n\n{TOOLTIPS[t]}")
            for ch in w.winfo_children():
                walk(ch)

        try:
            walk(self.root)
        except Exception as e:
            self._log(f"⚠ Подсказки: {e}", "err")

    def _confirm_send(self, cmd: str):
        if messagebox.askyesno("Подтверждение",f"Выполнить:\n\n{cmd}",icon="warning"):
            self._send_raw(cmd)

    def _goto_radec(self):
        ra  = _hms_cmd(_sex(self.t_ra.get()))
        dec = _dms_cmd(_sex(self.t_dec.get()), 2)
        if ra is None or dec is None:
            self._log("⚠ GoTo: RA ждёт «ЧЧ:ММ:СС», Dec — «±ДД:ММ:СС»", "err"); return
        self._send_ack(f":Sr{ra}#", "цель RA")
        self.root.after(120, lambda: self._send_ack(f":Sd{dec}#", "цель Dec"))
        self.root.after(250, lambda: self._send_raw(":MS#"))

    def _goto_altaz(self):
        alt = _dms_cmd(_sex(self.t_alt.get()), 2)
        az_v = _sex(self.t_az.get())
        az  = _dms_cmd(az_v % 360.0 if az_v is not None else None, 3, signed=False)
        if alt is None or az is None:
            self._log("⚠ GoTo: Alt ждёт «±ДД:ММ:СС», Az — «ДДД:ММ:СС»", "err"); return
        self._send_ack(f":Sa{alt}#", "цель Alt")
        self.root.after(120, lambda: self._send_ack(f":Sz{az}#", "цель Az"))
        self.root.after(250, lambda: self._send_raw(":MA#"))

    def _sync_datetime(self):
        now=datetime.datetime.now()
        self._send_raw(now.strftime(":SC%m/%d/%y#"))
        self.root.after(120,lambda:self._send_raw(now.strftime(":SL%H:%M:%S#")))

    def _set_limits(self):
        self._send_raw(f":Sh{self.lim_min.get()}#")
        self.root.after(80,lambda:self._send_raw(f":So{self.lim_max.get()}#"))

    def _set_backlash(self):
        self._send_raw(f":$BX{self.bl_ax1.get()}#")
        self.root.after(80,lambda:self._send_raw(f":$BY{self.bl_ax2.get()}#"))

    def _move_start(self, cmds):
        self._send_raw(f":R{self.guide_rate.get()}#")
        for c in cmds: self._send_raw(c)

    def _stop_all(self): self._send_raw(":Q#")
    def _pulse_guide(self, d): self._send_raw(f":Mg{d}{self.pg_ms.get().strip().zfill(4)}#")
    def _foc_select(self): self._send_raw(f":F{'abcdef'[self.foc_num.get()-1]}#")
    def _foc_goto(self): self._send_raw(f":FG{self.foc_tgt.get()}#")
    def _rot_goto(self): self._send_raw(f":rS{self.rot_tgt.get()}#")

    def _save_site(self):
        """Записать место в монтировку.

        Внимание на знаки: OnStep, следуя LX200, хранит долготу с обратным
        знаком (восток отрицательный — см. комментарий к :Sg# в Command.ino:
        «east longitudes can be negative or > 180 degrees») и смещение UTC
        тоже обратное часовому поясу.  В интерфейсе значения человеческие
        (восток «+», MSK = UTC+3), переворачиваем их здесь.
        """
        lat = _sex(self.new_lat.get())
        lon = _sex(self.new_lon.get())
        tz  = _parse_tz(self.new_utc.get())
        if lat is None or not -90.0 <= lat <= 90.0:
            self._log("⚠ Широта: нужен формат ±ДД:ММ:СС в пределах ±90°", "err"); return
        if lon is None or not -180.0 <= lon <= 180.0:
            self._log("⚠ Долгота: нужен формат ±ДДД:ММ[:СС] в пределах ±180°", "err"); return
        if tz is None or not -18.0 <= tz <= 18.0:
            self._log("⚠ Часовой пояс: нужно ±ЧЧ либо ±ЧЧ:30 / ±ЧЧ:45", "err"); return

        p_lat = _dms_cmd(lat, 2)
        p_lon = _dms_cmd(-lon, 3)          # знак переворачиваем: восток → «−»
        p_tz, tz_eff = _utc_lx200(tz)
        if p_lat is None or p_lon is None:
            self._log("⚠ Не удалось собрать команду записи места", "err"); return

        self._log(f"📍 Место: φ {fmt_d(lat)}, λ {fmt_d(abs(lon), 3)} "
                  f"{'в.д.' if lon >= 0 else 'з.д.'}, пояс UTC{tz:+g}", "info")
        self._log(f"   → в монтировку по соглашению LX200: :St{p_lat}# "
                  f":Sg{p_lon}# :SG{p_tz}# (долгота и UTC с обратным знаком)", "dim")
        if abs(tz_eff - tz) > 0.01:
            self._log(f"  ⚠ OnStep принимает только целые часы и :30/:45 — "
                      f"пояс округлён до UTC{tz_eff:+g}", "err")

        self._send_ack(f":St{p_lat}#", "широта")
        self.root.after(120, lambda: self._send_ack(f":Sg{p_lon}#", "долгота"))
        self.root.after(240, lambda: self._send_ack(f":SG{p_tz}#", "пояс UTC"))
        self.root.after(700, self._site_verify)

    def _site_verify(self):
        """Перечитать место из монтировки — проверка, что запись прошла."""
        for tag in ("LAT_SITE", "LON_SITE", "UTC_SITE"):
            self._enqueue(tag)

    def _save_site_name(self, n):
        self._send_raw(f":{'SM SN SO SP'.split()[n]}{self.site_names[n].get()}#")
    def _toggle_output(self, n):
        self._send_raw(f":SXX{n}:{'1' if self.out_on[n].get() else '0'}#")
    def _set_pwm(self, n, v, lbl):
        val=int(float(v)); lbl.config(text=str(val)); self._send_raw(f":SXX{n}:{val}#")

    # ═══════════════════════════════════════════════════════════════
    #  ВКЛАДКА «ПРОШИВКА» (ESP32 — через esptool)
    # ═══════════════════════════════════════════════════════════════
    FW_CHIP       = "esp32"
    FW_BAUD       = 921600
    FW_FLASH_MODE = "qio"
    FW_FLASH_FREQ = "80m"
    FW_FLASH_SIZE = "detect"
    FW_ADDR       = 0x10000

    def _tab_firmware(self, p):
        f = ttk.Frame(p, padding=10); f.pack(fill=BOTH, expand=True)
        inst = ttk.LabelFrame(f, text=" 📘 Прошивка ESP32-платы FYSETC E4 ")
        inst.pack(fill=X, pady=(0, 8))
        txt = (
            "  1.   Выберите BIN-файл прошивки.\n"
            "  2.   Выберите COM-порт платы.\n"
            "  3.   Нажмите «🔍 Проверить плату» — должно появиться имя чипа.\n"
            "  4.   Нажмите «🚀 ПРОШИТЬ».\n\n"
            "  Никаких кнопок BOOT/RESET жать не нужно — ESP32 входит\n"
            "  в режим прошивки сама через USB."
        )
        Label(inst, text=txt, bg=C_BG, fg=C_FG, font=("Segoe UI", 9),
              justify=LEFT, anchor="w").pack(padx=10, pady=6, anchor="w")
        sf = ttk.LabelFrame(f, text=" 📁 Файл прошивки ")
        sf.pack(fill=X, pady=(0, 8))
        fr = ttk.Frame(sf); fr.pack(fill=X, padx=10, pady=8)
        ttk.Entry(fr, textvariable=self.fw_file,
                  font=("Consolas", 10)).pack(side=LEFT, fill=X, expand=True, padx=(0, 6))
        ttk.Button(fr, text="📂 Обзор…", command=self._fw_browse).pack(side=LEFT)
        pf = ttk.LabelFrame(f, text=" 🔌 COM-порт ")
        pf.pack(fill=X, pady=(0, 8))
        fr2 = ttk.Frame(pf); fr2.pack(fill=X, padx=10, pady=8)
        self.fw_port_cb = ttk.Combobox(fr2, textvariable=self.fw_port,
                                       width=18, state="readonly", font=("Consolas", 10))
        self.fw_port_cb.pack(side=LEFT, padx=(0, 6))
        ttk.Button(fr2, text="⟳ Обновить", command=self._fw_refresh_ports).pack(side=LEFT)
        Label(fr2, text="порт должен быть свободен (отключитесь от OnStep кнопкой «■ ОТКЛ.»)",
              bg=C_BG, fg=C_DIM, font=("Segoe UI", 8)).pack(side=LEFT, padx=10)
        abf = ttk.LabelFrame(f, text=" 🚀 Действия ")
        abf.pack(fill=X, pady=(0, 8))
        bf = ttk.Frame(abf); bf.pack(fill=X, padx=10, pady=8)
        self.fw_check_btn = ttk.Button(bf, text="🔍  Проверить плату", command=self._fw_check)
        self.fw_check_btn.pack(side=LEFT, padx=(0, 6), ipadx=8, ipady=4)
        self.fw_flash_btn = ttk.Button(bf, text="🚀  ПРОШИТЬ",
                                       style="Accent.TButton", command=self._fw_flash)
        self.fw_flash_btn.pack(side=LEFT, padx=(0, 6), ipadx=20, ipady=4)
        self.fw_cancel_btn = ttk.Button(bf, text="✖  Отмена", style="Danger.TButton",
                                        command=self._fw_cancel, state="disabled")
        self.fw_cancel_btn.pack(side=LEFT, padx=(0, 6), ipadx=4, ipady=4)
        ttk.Button(bf, text="🧹 Журнал", command=self._fw_clear_log).pack(side=RIGHT)
        self.fw_progress = ttk.Progressbar(abf, mode="determinate", maximum=100)
        self.fw_progress.pack(fill=X, padx=10, pady=(2, 3))
        Label(abf, textvariable=self.fw_status, bg=C_BG, fg=C_YEL,
              font=("Segoe UI", 10, "bold")).pack(padx=10, pady=(0, 8), anchor="w")
        lf = ttk.LabelFrame(f, text=" 📋 Журнал ")
        lf.pack(fill=BOTH, expand=True)
        fr3 = ttk.Frame(lf); fr3.pack(fill=BOTH, expand=True, padx=4, pady=4)
        self.fw_log_w = Text(fr3, height=10, font=("Consolas", 9),
                             bg=C_LOG, fg=C_GREEN, insertbackground=C_FG,
                             relief="flat", bd=1,
                             highlightthickness=1, highlightbackground=C_BG3,
                             state="disabled")
        sb = ttk.Scrollbar(fr3, command=self.fw_log_w.yview)
        self.fw_log_w.configure(yscrollcommand=sb.set)
        sb.pack(side=RIGHT, fill=Y)
        self.fw_log_w.pack(fill=BOTH, expand=True, side=LEFT)
        for tag, col in [("info", C_ACC), ("ok", C_GREEN), ("err", C_RED),
                         ("warn", C_YEL), ("dim", C_DIM)]:
            self.fw_log_w.tag_configure(tag, foreground=col)
        self._fw_refresh_ports()

    def _fw_browse(self):
        fn = filedialog.askopenfilename(
            title="Выберите файл прошивки (.bin)",
            filetypes=[("BIN files", "*.bin *.BIN"), ("All files", "*.*")])
        if fn: self.fw_file.set(fn)

    def _fw_refresh_ports(self):
        labels = [OnStepApp._port_label(p) for p in serial.tools.list_ports.comports()]
        self.fw_port_cb["values"] = labels
        cur_id = OnStepApp._port_id(self.fw_port.get())
        match = next((l for l in labels if OnStepApp._port_id(l) == cur_id), None)
        if match:
            self.fw_port.set(match)
        elif labels:
            main_id = (OnStepApp._port_id(self.combo_port.get())
                       if hasattr(self, "combo_port") else "")
            same = next((l for l in labels if OnStepApp._port_id(l) == main_id), None)
            self.fw_port.set(same or labels[0])
        else:
            self.fw_port.set("")

    def _fw_log(self, msg: str, tag: str = "dim"):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.fw_log_w.config(state="normal")
        self.fw_log_w.insert(END, f"[{ts}] {msg}\n", tag)
        lines = int(self.fw_log_w.index("end-1c").split(".")[0])
        if lines > 1000:
            self.fw_log_w.delete("1.0", f"{lines - 800}.0")
        self.fw_log_w.see(END)
        self.fw_log_w.config(state="disabled")

    def _fw_clear_log(self):
        self.fw_log_w.config(state="normal")
        self.fw_log_w.delete("1.0", END)
        self.fw_log_w.config(state="disabled")

    def _fw_set_busy(self, busy: bool):
        self._fw_busy = busy
        try:
            self.fw_flash_btn.config(state="disabled" if busy else "normal")
            self.fw_check_btn.config(state="disabled" if busy else "normal")
            self.fw_cancel_btn.config(state="normal" if busy else "disabled")
        except Exception:
            pass

    def _fw_log_auto(self, line: str):
        low = line.lower()
        if any(w in low for w in ("error", "fatal", "failed", "could not")):
            tag = "err"
        elif any(w in low for w in ("warning", "deprecated")):
            tag = "warn"
        elif any(w in low for w in ("hash of data verified", "leaving",
                                     "hard resetting", "wrote ", "stub running",
                                     "chip is ", "mac:")):
            tag = "ok"
        elif "writing at" in low or "compressed" in low:
            tag = "dim"
        else:
            tag = "info"
        self._fw_log(line, tag)

    def _fw_precheck(self) -> Optional[tuple]:
        if self._fw_busy:
            return None
        if not _module_present("esptool"):
            if messagebox.askyesno(
                    "esptool не установлен",
                    "Для прошивки нужен пакет esptool.\nУстановить сейчас?"):
                self._deps_install()
            return None
        if self._running:
            if not messagebox.askyesno(
                "OnStep подключён",
                "Для работы с прошивкой нужно отключиться от OnStep.\n"
                "Отключиться сейчас?", icon="warning"):
                return None
            self.disconnect()
            time.sleep(0.4)
        port = OnStepApp._port_id(self.fw_port.get())
        if not port:
            messagebox.showerror("Ошибка", "Выберите COM-порт")
            return None
        return (port,)

    def _fw_check(self):
        pc = self._fw_precheck()
        if not pc: return
        port = pc[0]
        self._fw_set_busy(True)
        self.fw_status.set("⏳ Проверяем плату…")
        self._fw_log("─" * 50, "info")
        self._fw_log(f"🔍 Проверка платы на {port}", "info")
        threading.Thread(target=self._fw_check_worker, args=(port,), daemon=True).start()

    def _fw_check_worker(self, port: str):
        ver = ESP32Flasher.check_esptool()
        if not ver:
            self._gui(self._fw_log, "❌ esptool не установлен!", "err")
            self._gui(self._fw_log, "Установите на вкладке «🔧 Сервис» → «📦 Зависимости»", "warn")
            self._gui(self.fw_status.set, "❌ Нет esptool")
            self._gui(self._fw_set_busy, False)
            return
        self._gui(self._fw_log, f"✓ esptool v{ver}", "ok")
        loader = ESP32Flasher(port, baud=self.FW_BAUD,
                              log_cb=lambda m: self._gui(self._fw_log_auto, m))
        try:
            chip = loader.detect_chip()
            if chip:
                self._gui(self._fw_log, f"✅ Плата отвечает: {chip}", "ok")
                self._gui(self.fw_status.set, f"✅ {chip} — можно прошивать")
            else:
                self._gui(self._fw_log, "⚠ Чип не определён — проверьте порт и USB-кабель", "warn")
                self._gui(self.fw_status.set, "⚠ Плата не отвечает")
        except Exception as e:
            self._gui(self._fw_log, f"❌ {e}", "err")
            self._gui(self.fw_status.set, "❌ Ошибка")
        finally:
            self._gui(self._fw_set_busy, False)

    def _fw_flash(self):
        pc = self._fw_precheck()
        if not pc: return
        port = pc[0]
        fp = self.fw_file.get().strip()
        if not fp:
            messagebox.showerror("Ошибка", "Выберите BIN-файл прошивки"); return
        if not os.path.isfile(fp):
            messagebox.showerror("Ошибка", f"Файл не найден:\n{fp}"); return
        size = os.path.getsize(fp)
        est_sec = max(15, int(size / 50000))
        if not messagebox.askyesno(
                "Подтверждение прошивки",
                f"Прошить плату?\n\n"
                f"   📁  {os.path.basename(fp)}\n"
                f"   📏  {size/1024:.1f} КБ\n"
                f"   🔌  {port}\n\n"
                f"   ⏱   Ориентировочно {est_sec} сек\n\nНачать?", icon="warning"):
            return
        self._fw_set_busy(True)
        self.fw_progress["value"] = 0
        self.fw_status.set("⏳ Прошивка идёт…")
        self._fw_log("═" * 50, "info")
        self._fw_log(f"📁 {os.path.basename(fp)}  ({size/1024:.1f} КБ)", "info")
        self._fw_log(f"🔌 {port} @ {self.FW_BAUD}", "info")
        self._fw_log(f"🎯 0x{self.FW_ADDR:X}  ({self.FW_FLASH_MODE}/{self.FW_FLASH_FREQ}/{self.FW_FLASH_SIZE})", "info")
        self._fw_log("═" * 50, "info")
        threading.Thread(target=self._fw_flash_worker, args=(fp, port), daemon=True).start()

    def _fw_flash_worker(self, filepath: str, port: str):
        ver = ESP32Flasher.check_esptool()
        if not ver:
            self._gui(self._fw_log, "❌ esptool не установлен!", "err")
            self._gui(self._fw_log, "Установите на вкладке «🔧 Сервис» → «📦 Зависимости»", "warn")
            self._gui(self.fw_status.set, "❌ Нет esptool")
            self._gui(self._fw_set_busy, False)
            return
        self._gui(self._fw_log, f"✓ esptool v{ver}", "ok")
        loader = ESP32Flasher(
            port, baud=self.FW_BAUD, chip=self.FW_CHIP,
            flash_mode=self.FW_FLASH_MODE, flash_freq=self.FW_FLASH_FREQ,
            flash_size=self.FW_FLASH_SIZE,
            log_cb=lambda m: self._gui(self._fw_log_auto, m),
            progress_cb=lambda pct: self._gui(self._fw_set_progress_simple, pct),
        )
        self._fw_loader = loader
        t0 = time.time()
        try:
            loader.flash_file(filepath, start_addr=self.FW_ADDR, erase_all=False)
            elapsed = time.time() - t0
            self._gui(self._fw_log, "═" * 50, "ok")
            self._gui(self._fw_log, f"✅ ПРОШИВКА ЗАВЕРШЕНА за {elapsed:.1f} сек", "ok")
            self._gui(self._fw_log, "👉 Плата должна перезапуститься сама", "ok")
            self._gui(self._fw_log, "═" * 50, "ok")
            self._gui(self.fw_status.set, "✅ Готово! Плата перезапускается…")
            self._gui(self.fw_progress.configure, {"value": 100})
        except Exception as e:
            self._gui(self._fw_log, "═" * 50, "err")
            self._gui(self._fw_log, f"❌ ОШИБКА: {e}", "err")
            self._gui(self._fw_log, "═" * 50, "err")
            self._gui(self.fw_status.set, f"❌ {e}")
        finally:
            self._fw_loader = None
            self._gui(self._fw_set_busy, False)

    def _fw_cancel(self):
        if self._fw_loader:
            self._fw_log("⚠ Отмена…", "warn")
            self._fw_loader.cancel()

    def _fw_set_progress_simple(self, pct: int):
        self.fw_progress.configure(value=pct)
        self.fw_status.set(f"⏳ Прошивка: {pct}%")

    def _log(self, msg: str, tag: str="dim"):
        ts=datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        self.log_w.config(state="normal")
        self.log_w.insert(END,f"[{ts}] {msg}\n",tag)
        lines=int(self.log_w.index("end-1c").split(".")[0])
        if lines > 600:
            self.log_w.delete("1.0", f"{lines - 500}.0")
        self.log_w.see(END); self.log_w.config(state="disabled")

    def _clear_log(self):
        self.log_w.config(state="normal"); self.log_w.delete("1.0",END); self.log_w.config(state="disabled")

    def _on_closing(self):
        try:
            if self.sky: self.sky.stop()
        except Exception:
            pass
        self.disconnect(); self.root.destroy()


if __name__ == "__main__":
    root = Tk()
    OnStepApp(root)
    root.mainloop()