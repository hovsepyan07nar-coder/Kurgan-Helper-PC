# -*- coding: utf-8 -*-
"""
Kurgan RP QuickPanel — быстрое меню отыгровок, эфиров и команд поверх игры (Windows).

* Горячая клавиша (по умолчанию F6) показывает компактное меню ПОВЕРХ игры и НЕ забирает у игры
  фокус (окно с флагом WS_EX_NOACTIVATE) — игра не сворачивается.
* Клик по пункту -> текст уходит в чат игры (с авто-Enter или без), меню прячется.
* Настройки, горячая клавиша и все записи лежат в %APPDATA%\\KurganQuickPanel\\data.json
  и не сбрасываются после перезапуска/перезахода.
"""
import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
from tkinter import font as tkfont

try:
    import keyboard
except Exception:
    keyboard = None

IS_WIN = os.name == "nt"
APP_NAME = "KurganQuickPanel"
VERSION = "1.0.0"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
DATA_FILE = os.path.join(DATA_DIR, "data.json")
LOG_FILE = os.path.join(DATA_DIR, "error.log")
TASK_NAME = "KurganQuickPanel"

DEFAULTS = {
    "hotkey": "f6", "stop_hotkey": "f7", "chat_key": "t",
    "open_chat": True, "open_delay": 0.15, "method": "paste",
    "paste_delay": 0.10, "line_pause": 1.6,
    "auto_enter": True, "hide_after": True, "suppress": True,
    "on_top": True, "center": True, "restore_cursor": False,
    "accent": "#6a4bf0", "scale": 1.0, "opacity": 0.92, "x": None, "y": None,
}

# ───────────────────────── Windows API ─────────────────────────
if IS_WIN:
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _gl = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    _sl = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    _gl.argtypes = [wintypes.HWND, ctypes.c_int]
    _gl.restype = ctypes.c_ssize_t
    _sl.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _sl.restype = ctypes.c_ssize_t
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80, 0x08000000
SWP_FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0020  # NOSIZE|NOMOVE|NOACTIVATE|FRAMECHANGED


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def foreground():
    return user32.GetForegroundWindow() if IS_WIN else None


def is_ours(hwnd):
    if not IS_WIN or not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def focus_window(hwnd):
    """Вернуть фокус окну игры."""
    if not IS_WIN or not hwnd:
        return
    try:
        cur = kernel32.GetCurrentThreadId()
        fg = user32.GetForegroundWindow()
        fg_t = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(fg_t and fg_t != cur and user32.AttachThreadInput(cur, fg_t, True))
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        if attached:
            user32.AttachThreadInput(cur, fg_t, False)
    except Exception:
        pass


def set_noactivate(win, on=True):
    """on=True: клики по окну НЕ забирают фокус у игры."""
    if not IS_WIN:
        return
    try:
        win.update_idletasks()
        hwnd = user32.GetAncestor(win.winfo_id(), 2)  # GA_ROOT
        ex = _gl(hwnd, -20)
        ex = (ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW) if on else ((ex & ~WS_EX_NOACTIVATE) | WS_EX_TOOLWINDOW)
        _sl(hwnd, -20, ex)
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, SWP_FLAGS)  # HWND_TOPMOST
    except Exception:
        pass


def win_hwnd(win):
    return user32.GetAncestor(win.winfo_id(), 2) if IS_WIN else None


def set_clipboard(text):
    if not IS_WIN:
        return False
    data = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(15):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x0002, len(data))
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        user32.SetClipboardData(13, h)  # CF_UNICODETEXT
    finally:
        user32.CloseClipboard()
    return True


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


_mutex = None


def single_instance():
    global _mutex
    if not IS_WIN:
        return True
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    _mutex = k.CreateMutexW(None, False, "Global\\KurganQuickPanelMutex")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def _run_hidden(args):
    flags = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
    return subprocess.run(args, capture_output=True, creationflags=flags)


def autostart_enabled():
    if not IS_WIN:
        return False
    try:
        return _run_hidden(["schtasks", "/query", "/tn", TASK_NAME]).returncode == 0
    except Exception:
        return False


def set_autostart(on):
    """Автозапуск через Планировщик задач (с повышенными правами, без окна UAC при входе)."""
    if on:
        if getattr(sys, "frozen", False):
            cmd = '"%s" --hidden' % sys.executable
        else:
            cmd = '"%s" "%s" --hidden' % (sys.executable, os.path.abspath(__file__))
        r = _run_hidden(["schtasks", "/create", "/tn", TASK_NAME, "/tr", cmd,
                         "/sc", "onlogon", "/rl", "highest", "/f"])
    else:
        r = _run_hidden(["schtasks", "/delete", "/tn", TASK_NAME, "/f"])
    return r.returncode == 0




def center_of(hwnd):
    """Центр окна игры (или None)."""
    if not IS_WIN or not hwnd:
        return None
    try:
        r = wintypes.RECT()
        if user32.GetWindowRect(hwnd, ctypes.byref(r)) and r.right - r.left > 200 and r.right > 0:
            return (r.left + r.right) // 2, (r.top + r.bottom) // 2
    except Exception:
        pass
    return None


def cursor_pos():
    if not IS_WIN:
        return None
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def set_cursor_pos(x, y):
    if IS_WIN:
        user32.SetCursorPos(int(x), int(y))


def dark_titlebar(win):
    """Тёмная рамка окна в Windows 10/11."""
    if not IS_WIN:
        return
    try:
        win.update_idletasks()
        hwnd = user32.GetAncestor(win.winfo_id(), 2)
        dwm = ctypes.windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        v = ctypes.c_int(1)
        for attr in (20, 19):
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        pass


# ───────────────────────── Тема ─────────────────────────
def mix(a, b, t):
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(int(ca[i] + (cb[i] - ca[i]) * t) for i in range(3))


T = {}


def set_theme(acc):
    T.update(bg="#0e0c15", side="#12101b", card="#1a1726", card2="#252136", line="#2b2740",
             txt="#eeeaf6", sub="#8d88a2", acc=acc, acc_hi=mix(acc, "#ffffff", 0.25),
             acc_lo=mix(acc, "#0e0c15", 0.72), navon=mix(acc, "#0e0c15", 0.5),
             warn="#e5484d", ok="#3ddc84")


set_theme(DEFAULTS["accent"])
ACCENTS = ["#6a4bf0", "#9b5cf6", "#d9467e", "#e5484d", "#f0a53a", "#2fb872"]

NEEDS_ARGS = {
    "/pay", "/sms", "/id", "/invite", "/uninvite", "/offuninvite", "/rang", "/fwarn", "/funwarn",
    "/key", "/trade", "/lock", "/findhouse", "/findbiz", "/changeskin", "/sellsim", "/changesim",
    "/report", "/ask", "/ad", "/me", "/do", "/todo", "/try", "/s", "/w", "/ame", "/ab", "/pame",
    "/v", "/fj", "/fjb", "/lr", "/limit", "/pour",
}

SEED_COMMANDS = """
## Транспорт
/cars - управление личным транспортом
/boot - инвентарь транспорта
/park - припарковать
/unplate - снять номерной знак с транспорта
/en - двигатель (на ПК: CTRL - завести, RAlt - заглушить)
/light | /l - фары (на ПК - клавиша J)
/carpass - показать паспорт транспорта
/sellmycar - продать транспорт
/findcar - личный транспорт на карте
/afindcar - арендованный транспорт на карте
/key - выдать временный ключ от транспорта
/lock [1/2/3] - открыть/закрыть авто (на ПК - клавиша L)
/fixcar - бесплатно заспавнить автомобиль рядом с собой
/carmenu - управление транспортом
/sellcar - продать ближайший личный транспорт государству
/changecar - обмен транспортом
/limit - задать безопасную скорость
/fuel - заправиться на заправке
/repaircar | /rcar - починить Т/С
/pour - заправиться с канистры
/trade - обмен и продажа номерных знаков между игроками
/unrent - отказаться от аренды транспортного средства
/ipremium - установить Premium
/cars - весь личный транспорт
## Фракция
/vacancy - собеседования во фракции: время, место, метка
/leaders - список лидеров
/zams - список заместителей
## Лидер и Зам
/lmenu - меню лидера
/fraction - меню управлении фракции
/rang - изменить ранг
/invite - принять игрока в фракцию
/uninvite - выгнать игрока из фракции
/offuninvite - выгнать игрока из фракции в оффлайн
/fwarn | /funwarn - выдать/снять предупреждение игроку
/blacklist - управление черным списком
/fcars - управление транспортом
/setvacancy - открыть/закрыть собеседование
/changeskin - сменить скин игроку
/storage - открыть/закрыть склад
/lr - чат лидеров фракций (только лидер)
## RP-команды
/me | /do | /todo | /try | /s | /w | /ame | /ab | /blind | /unblind - рп отыгровка
/pame | /pameoff - установить (убрать) описание персонажа
/mypame - выводит в чат описание персонажа
/hi - приветствие с другим игроком
## Документы
/pass - показать паспорт
/medcard - показать мед. карту
/wbook - трудовая книжка
/license | /lic - список лицензий
## Телефон
/phone - меню телефона
/changephone - открыть личный телефон
/sms - отправить смс
/number - узнать номер телефона
/sellsim | /changesim - предложить продажу (обмен) сим карты
## Работа
/start - начать и/или завершить рабочий день на личном транспортном средстве
/leavejob - уйти с работы
/fj | /fjb - рабочий чат
/freelance - меню биржи труда
## Общие
/mm | /menu - общее меню сервера
/gps - навигатор
/pay - передать деньги
/mask - надеть маску
/ad - подать объявление
/healme - использовать аптечку
/anim - анимации
/animlist - анимации по категориям (большой выбор)
/clist - цвет ника
/id - узнать ID игрока по нику
/referals - узнать своих рефералов
/sellmyskin - продать свою одежду
/dir - справочник
/myskill | /skills - навыки, также кнопка «Навыки» в статистике
/inv - инвентарь
/acc - аксессуары
/costume - костюмы
/trade ID - предложить обмен
/translimit | /mylimit | /limitmoney - свой суточный лимит переводов, оборот и остаток
/v - общение в вип чате
## Помощь и админы
/help - помощь по игре
/ask - вопрос по игре
/report - обращение к администрации
## Прочее
/bp - Battle Pass
/music - музыкальный проигрыватель
/play - наушники
/statsradio - статистика радио
/radiostation - Включить/выключить радиостанцию
/findhouse (2 500 ₽) - найти дом по ID
/findbiz (5 000 ₽) - найти бизнес по ID
/mission - задания и достижения
/questline - сюжетная линия
/bonus - ежедневная рулетка
/items - отложенные награды и предметы
/auction - ставки у контейнера
/coop - кооперативное ограбление
"""


CAT_ORDER = ["Эфиры", "РП", "Больница", "Чат", "Лидер и Зам", "Фракция", "Транспорт", "Документы",
             "Телефон", "Работа", "Общие", "RP-команды", "Помощь и админы", "Прочее"]
ICONS = {"Эфиры": "◉", "РП": "✎", "Больница": "✚", "Чат": "✉", "Лидер и Зам": "♛", "Фракция": "⚑",
         "Транспорт": "➤", "Документы": "▤", "Телефон": "✆", "Работа": "⚒", "Общие": "◆",
         "RP-команды": "✎", "Помощь и админы": "?", "Прочее": "•"}
ENTER_VALUES = ["Enter: по умолчанию", "Всегда с Enter", "Без Enter"]


def icon_of(item):
    return ICONS.get(item.get("cat"), "▶")


def subtitle(item):
    if item.get("desc"):
        return item["desc"]
    for l in item["text"].split("\n"):
        if l.strip():
            return l.strip().lstrip("~")
    return ""


def derive(name):
    first = name.strip().split(" ")[0]
    first = re.sub(r"\(.*?\)", "", first)
    return re.sub(r"\[.*?\]", "", first)


def mk(title, lines, cat, pin=False, enter=None, desc=""):
    return {"title": title, "text": "\n".join(lines), "cat": cat, "desc": desc, "enter": enter, "pin": pin}


def parse_commands(text, default="Прочее"):
    """«## Категория», затем «/cmd | /alias - описание»  ->  список записей"""
    out, cat = [], default
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            cat = line[3:].strip() or default
            continue
        left, _, desc = line.partition(" - ")
        for name in left.split(" | "):
            name = name.strip()
            if not name:
                continue
            ins = derive(name)
            needs = ins in NEEDS_ARGS
            out.append(mk(name, [ins + (" " if needs else "")], cat, enter=False if needs else None, desc=desc.strip()))
    return out


def seed_data():
    custom = [
        mk("Эфир: Погода", [
            "/e Здравствуйте, Жители Кургана! С вами радио Kurgan RP, и сейчас вас ждёт сводка погоды.",
            "/e Сегодня в нашем городе (опиши погоду), температура воздуха (число) градусов.",
            "/e Берегите себя и будьте осторожны на дорогах. До новых встреч в эфире!"], "Эфиры", pin=True),
        mk("Эфир: Объявление", ["/e Внимание, жители Кургана! (текст объявления)"], "Эфиры", pin=True),
        mk("РП: Мед.карта", ["/me достаёт мед. карту из кармана", "/do Мед. карта в руке.", "~/medcard "], "РП", pin=True),
        mk("РП: Паспорт", ["/me достаёт паспорт из кармана и показывает его", "/do Паспорт в раскрытом виде.", "~/pass "], "РП"),
        mk("РП: Лицензии", ["/me достаёт папку с лицензиями", "/do Папка с лицензиями в руках.", "~/lic "], "РП"),
        mk("РП: Завести двигатель", ["/me вставляет ключ в замок зажигания и поворачивает его", "/do Двигатель завёлся.", "/en"], "РП"),
        mk("РП: Надеть маску", ["/me достаёт маску и надевает её на лицо", "/mask"], "РП"),
        mk("РП: Осмотр", ["/me осматривает пациента"], "Больница", pin=True),
        mk("РП: Лечение", ["/me лечит пациента"], "Больница"),
        mk("РП: Реанимация", ["/me реанимирует пациента"], "Больница"),
        mk("РП: Аптечка", ["/me достаёт аптечку из сумки", "/do Аптечка в руках.", "/healme"], "Больница"),
        mk("Приветствие", ["Здравствуйте! Чем могу вам помочь?"], "Чат"),
        mk("Просьба подождать", ["Пожалуйста, подождите, я скоро освобожусь."], "Чат"),
        mk("Команды: /members", ["/members"], "Фракция"),
        mk("Команды: /calls", ["/calls"], "Фракция"),
        mk("Команды: /myfstats", ["/myfstats"], "Фракция"),
    ]
    items = custom + parse_commands(SEED_COMMANDS)
    order = {c: i for i, c in enumerate(CAT_ORDER)}
    items.sort(key=lambda it: order.get(it["cat"], 99))  # сортировка устойчивая: внутри категории порядок сохраняется
    return list(CAT_ORDER), items


def load_data():
    os.makedirs(DATA_DIR, exist_ok=True)
    data = None
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = None
        if not isinstance(data, dict) or ("items" not in data and "tabs" in data):
            keep = data.get("settings") if isinstance(data, dict) else None
            try:
                os.replace(DATA_FILE, DATA_FILE + ".old")
            except OSError:
                pass
            data = {"settings": keep} if isinstance(keep, dict) else None
    data = data if isinstance(data, dict) else {}
    st = dict(DEFAULTS)
    st.update(data.get("settings") or {})
    data["settings"] = st
    if not isinstance(data.get("items"), list) or not isinstance(data.get("cats"), list):
        data["cats"], data["items"] = seed_data()
    for it in data["items"]:
        for k, v in (("title", ""), ("text", ""), ("cat", "Прочее"), ("desc", ""), ("enter", None), ("pin", False)):
            it.setdefault(k, v)
        if it["cat"] not in data["cats"]:
            data["cats"].append(it["cat"])
    return data


def save_data(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"settings": data["settings"], "cats": data["cats"], "items": data["items"]},
                  f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)


# ───────────────────────── Виджеты ─────────────────────────
def rrect(c, x1, y1, x2, y2, r=10, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def fit(text, font, maxw):
    if maxw <= 10:
        return ""
    if font.measure(text) <= maxw:
        return text
    while text and font.measure(text + "…") > maxw:
        text = text[:-1]
    return text + "…"


def flow(frame, widgets, gap=8):
    """Раскладка «в строку с переносом» для чипов."""
    maxw = frame.winfo_width()
    if maxw < 50:
        maxw = 700
    x = y = rowh = 0
    for w in widgets:
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        if x and x + ww > maxw:
            x, y, rowh = 0, y + rowh + gap, 0
        w.place(x=x, y=y)
        x += ww + gap
        rowh = max(rowh, wh)
    frame.configure(height=y + rowh)


class Btn(tk.Canvas):
    """Скруглённая кнопка. kind: primary | ghost | flat | nav | navon | danger"""

    def __init__(self, parent, text, command=None, kind="ghost", w=None, h=36, bg=None,
                 size=10, align="center", icon="", padx=16, bold=True):
        self.bgc = bg or T["bg"]
        super().__init__(parent, height=h, bg=self.bgc, highlightthickness=0, bd=0, cursor="hand2")
        self.cmd, self.kind, self.align, self.icon, self.padx = command, kind, align, icon, padx
        self.text, self.hover = text, False
        self.f = tkfont.Font(family="Segoe UI", size=size, weight="bold" if bold else "normal")
        self.fi = tkfont.Font(family="Segoe UI Symbol", size=size)
        self.fixed_w = w
        self._size()
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._hv(True))
        self.bind("<Leave>", lambda e: self._hv(False))
        self.bind("<Button-1>", lambda e: self.cmd() if self.cmd else None)

    def _size(self):
        iw = (self.fi.measure(self.icon) + 8) if self.icon else 0
        self.configure(width=self.fixed_w or self.f.measure(self.text) + iw + 2 * self.padx)

    def _hv(self, v):
        self.hover = v
        self.draw()

    def set_kind(self, k):
        self.kind = k
        self.draw()

    def set_text(self, t):
        self.text = t
        self._size()
        self.draw()

    def colors(self):
        k, hv = self.kind, self.hover
        if k == "primary":
            return (T["acc_hi"] if hv else T["acc"]), "#ffffff"
        if k == "ghost":
            return (T["line"] if hv else T["card2"]), T["txt"]
        if k == "flat":
            return (T["card"] if hv else self.bgc), T["acc_hi"]
        if k == "nav":
            return (T["card"] if hv else self.bgc), (T["txt"] if hv else T["sub"])
        if k == "navon":
            return T["navon"], "#ffffff"
        if k == "danger":
            return (mix(T["warn"], "#ffffff", 0.15) if hv else T["warn"]), "#ffffff"
        return self.bgc, T["txt"]

    def draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 2), max(self.winfo_height(), 2)
        fill, fg = self.colors()
        if fill != self.bgc:
            rrect(self, 1, 1, w - 1, h - 1, min(12, h // 2), fill=fill, outline="")
        tw = self.f.measure(self.text)
        iw = (self.fi.measure(self.icon) + 8) if self.icon else 0
        x = self.padx if self.align == "left" else (w - tw - iw) / 2
        if self.icon:
            self.create_text(x, h / 2, anchor="w", text=self.icon,
                             fill=T["acc_hi"] if self.kind in ("nav", "navon") else fg, font=self.fi)
        self.create_text(x + iw, h / 2, anchor="w", text=self.text, fill=fg, font=self.f)


class ItemCard(tk.Canvas):
    """Карточка записи на главной: клик — закрепить/открепить в быстром меню."""
    H = 68

    def __init__(self, parent, item, on_click, bg):
        super().__init__(parent, height=self.H, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.item, self.cb, self.hover = item, on_click, False
        self.ft = tkfont.Font(family="Segoe UI", size=10, weight="bold")
        self.fs = tkfont.Font(family="Segoe UI", size=9)
        self.fi = tkfont.Font(family="Segoe UI Symbol", size=14)
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._hv(True))
        self.bind("<Leave>", lambda e: self._hv(False))
        self.bind("<Button-1>", lambda e: self.cb(self))

    def _hv(self, v):
        self.hover = v
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = max(self.winfo_width(), 60), self.H
        pinned = bool(self.item.get("pin"))
        rrect(self, 1, 1, w - 1, h - 1, 14, fill=T["card2"] if self.hover else T["card"],
              outline=T["acc"] if pinned else T["line"], width=2 if pinned else 1)
        self.create_oval(14, 16, 52, 54, fill=T["acc_lo"], outline="")
        self.create_text(33, 35, text=icon_of(self.item), fill=T["acc_hi"], font=self.fi)
        room = w - 66 - 36
        self.create_text(64, 28, anchor="w", text=fit(self.item["title"], self.ft, room), fill=T["txt"], font=self.ft)
        self.create_text(64, 48, anchor="w", text=fit(subtitle(self.item), self.fs, room), fill=T["sub"], font=self.fs)
        if pinned:
            self.create_text(w - 22, 22, text="★", fill=T["acc_hi"], font=self.fi)


class ScrollFrame(tk.Frame):
    def __init__(self, parent, bg, scrollbar=True):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.wid = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        if scrollbar:
            sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
            self.canvas.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.wid, width=e.width), add="+")

    def clear(self):
        for w in self.inner.winfo_children():
            w.destroy()
        self.canvas.yview_moveto(0)

    def scroll(self, delta):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(int(-delta / 120) * 2, "units")


def on_wheel(root, e):
    w = root.winfo_containing(e.x_root, e.y_root)
    while w is not None:
        if isinstance(w, ScrollFrame):
            w.scroll(e.delta)
            return
        w = getattr(w, "master", None)


def mk_entry(parent):
    return tk.Entry(parent, bg=T["card"], fg=T["txt"], insertbackground=T["acc_hi"], relief="flat",
                    highlightthickness=1, highlightbackground=T["line"], highlightcolor=T["acc"],
                    font=("Segoe UI", 10))


def mk_text(parent, height):
    return tk.Text(parent, height=height, bg=T["card"], fg=T["txt"], insertbackground=T["acc_hi"], relief="flat",
                   highlightthickness=1, highlightbackground=T["line"], highlightcolor=T["acc"],
                   font=("Segoe UI", 10), wrap="word", undo=True, padx=8, pady=8)


def cap(parent, text, pady=(12, 4)):
    tk.Label(parent, text=text, bg=T["bg"], fg=T["sub"], font=("Segoe UI", 10)).pack(anchor="w", pady=pady)


def ask_text(app, title, prompt, initial=""):
    d = tk.Toplevel(app.root)
    d.title(title)
    d.configure(bg=T["bg"])
    d.transient(app.root)
    d.resizable(False, False)
    res = {"v": None}
    tk.Label(d, text=prompt, bg=T["bg"], fg=T["txt"]).pack(padx=18, pady=(16, 6), anchor="w")
    e = mk_entry(d)
    e.configure(width=36)
    e.insert(0, initial)
    e.pack(padx=18, ipady=6)
    e.focus_set()

    def ok(_=None):
        res["v"] = e.get().strip().replace("|", "/")
        d.destroy()

    e.bind("<Return>", ok)
    b = tk.Frame(d, bg=T["bg"])
    b.pack(pady=14)
    Btn(b, "OK", ok, kind="primary", w=90, h=34).pack(side="left", padx=4)
    Btn(b, "Отмена", d.destroy, kind="ghost", w=90, h=34).pack(side="left", padx=4)
    dark_titlebar(d)
    try:
        d.grab_set()
    except tk.TclError:
        pass
    app.root.wait_window(d)
    return res["v"]


class Toast:
    """Маленькое уведомление сверху экрана (не забирает фокус)."""

    def __init__(self, root):
        self.root, self.job = root, None
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=T["acc"])
        self.lbl = tk.Label(self.win, bg=T["card"], fg=T["txt"], font=("Segoe UI", 11), padx=18, pady=9)
        self.lbl.pack(padx=1, pady=1)
        try:
            self.win.attributes("-alpha", 0.0)
            self.win.geometry("+-4000+-4000")
            self.win.deiconify()
            self.win.update()
            set_noactivate(self.win, True)
            self.win.withdraw()
            self.win.attributes("-alpha", 0.96)
        except Exception:
            pass

    def show(self, text, ms=1800):
        self.win.configure(bg=T["acc"])
        self.lbl.configure(text=text, bg=T["card"], fg=T["txt"])
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        self.win.geometry("+%d+%d" % ((self.win.winfo_screenwidth() - w) // 2, 40))
        self.win.deiconify()
        self.win.attributes("-topmost", True)
        set_noactivate(self.win, True)
        if self.job:
            self.root.after_cancel(self.job)
        self.job = self.root.after(ms, self.win.withdraw)


# ───────────────────────── Быстрое меню поверх игры ─────────────────────────
class QuickMenu:
    """Экран 1 макета: компактное меню по горячей клавише. Не забирает фокус у игры."""

    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.visible = False
        self.game_hwnd = None
        self.view = ("root", None)
        self.pos = None
        self.cursor0 = None
        self._prime()

    def _prime(self):
        try:
            self.win.attributes("-alpha", 0.0)
            self.win.geometry("+-4000+-4000")
            self.win.deiconify()
            self.win.update()
            set_noactivate(self.win, True)
            self.win.withdraw()
        except Exception:
            pass

    # ── отрисовка ──
    def row(self, parent, icon, text, cmd, fg=None, ifg=None, chev=False):
        px, fs = self.app.px, self.app.fs
        r = tk.Frame(parent, bg=T["bg"], cursor="hand2")
        r.pack(fill="x", padx=px(6), pady=px(1))
        i = tk.Label(r, text=icon, fg=ifg or T["acc"], bg=T["bg"], width=2, font=("Segoe UI Symbol", fs(13)))
        i.pack(side="left", padx=(px(8), px(4)), pady=px(9))
        t = tk.Label(r, text=text, fg=fg or T["txt"], bg=T["bg"], anchor="w", justify="left",
                     wraplength=px(270), font=("Segoe UI", fs(11)))
        t.pack(side="left", fill="x", expand=True)
        ws = [r, i, t]
        if chev:
            c = tk.Label(r, text="›", fg=T["sub"], bg=T["bg"], font=("Segoe UI", fs(15)))
            c.pack(side="right", padx=px(10))
            ws.append(c)
        for w in ws:
            w.bind("<Button-1>", lambda e, cmd=cmd: self.win.after(1, cmd))
            w.bind("<Enter>", lambda e, ws=ws: [x.configure(bg=T["card2"]) for x in ws])
            w.bind("<Leave>", lambda e, ws=ws: [x.configure(bg=T["bg"]) for x in ws])

    def render(self):
        app, px, fs = self.app, self.app.px, self.app.fs
        data = app.data
        for c in self.win.winfo_children():
            c.destroy()
        self.win.configure(bg=T["line"])
        outer = tk.Frame(self.win, bg=T["bg"])
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        hd = tk.Frame(outer, bg=T["side"])
        hd.pack(fill="x")
        tk.Frame(hd, bg=T["acc"], width=px(4)).pack(side="left", fill="y")
        t1 = tk.Label(hd, text="  Kurgan RP | ", bg=T["side"], fg=T["txt"], font=("Segoe UI", fs(12), "bold"))
        t1.pack(side="left", pady=px(12))
        t2 = tk.Label(hd, text="QuickPanel", bg=T["side"], fg=T["acc_hi"], font=("Segoe UI", fs(12), "bold"))
        t2.pack(side="left")
        x = tk.Label(hd, text="✕", bg=T["side"], fg=T["sub"], padx=px(14), cursor="hand2",
                     font=("Segoe UI Symbol", fs(11)))
        x.pack(side="right")
        x.bind("<Button-1>", lambda e: self.win.after(1, self.hide))
        for w in (hd, t1, t2):
            w.bind("<Button-1>", self.drag_start)
            w.bind("<B1-Motion>", self.drag_move)
            w.bind("<ButtonRelease-1>", self.drag_end)

        body = ScrollFrame(outer, T["bg"], scrollbar=False)
        body.pack(fill="x", pady=(px(4), 0))
        p = body.inner
        kind, arg = self.view
        if kind == "root":
            pins = [it for it in data["items"] if it.get("pin")]
            for it in pins:
                self.row(p, icon_of(it), it["title"], lambda it=it: self.pick(it), chev=True)
            if not pins:
                tk.Label(p, text="Пока пусто.\nЗакрепи записи в панели (★).", bg=T["bg"], fg=T["sub"],
                         font=("Segoe UI", fs(10))).pack(pady=px(14))
            self.row(p, "☰", "Все категории", lambda: self.go(("cats", None)), ifg=T["sub"], chev=True)
        elif kind == "cats":
            self.row(p, "‹", "Назад", lambda: self.go(("root", None)), ifg=T["sub"], fg=T["sub"])
            for c in data["cats"]:
                n = sum(1 for it in data["items"] if it["cat"] == c)
                if n:
                    self.row(p, ICONS.get(c, "▶"), "%s  ·  %d" % (c, n), lambda c=c: self.go(("cat", c)), chev=True)
        else:
            self.row(p, "‹", "Назад · " + arg, lambda: self.go(("cats", None)), ifg=T["sub"], fg=T["sub"])
            for it in data["items"]:
                if it["cat"] == arg:
                    self.row(p, icon_of(it), it["title"], lambda it=it: self.pick(it), chev=True)

        tk.Frame(outer, bg=T["line"], height=1).pack(fill="x", padx=px(10), pady=px(4))
        hk = data["settings"]["hotkey"].upper()
        self.row(outer, "⚙", "Открыть панель (%s)" % hk, app.open_panel, fg=T["acc_hi"])
        self.row(outer, "✕", "Закрыть меню", self.hide, ifg=T["sub"])
        tk.Frame(outer, height=px(4), bg=T["bg"]).pack()

        self.win.update_idletasks()
        need = p.winfo_reqheight()
        body.canvas.configure(width=px(360), height=min(need, int(self.win.winfo_screenheight() * 0.55)))
        self.fit()

    def fit(self):
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        if self.pos is None:
            c = center_of(self.game_hwnd)
            cx, cy = c if c else (self.win.winfo_screenwidth() // 2, self.win.winfo_screenheight() // 2)
            self.pos = (cx - w // 2, cy - h // 2)
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        x = max(0, min(int(self.pos[0]), sw - 60))
        y = max(0, min(int(self.pos[1]), sh - 60))
        self.pos = (x, y)
        self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def go(self, view):
        self.view = view
        self.render()

    # ── поведение ──
    def pick(self, item):
        s = self.app.data["settings"]
        enter = self.app.resolve_enter(item)
        if s["hide_after"]:
            self.hide()
        self.app.send(item, enter)

    def show(self):
        fg = foreground()
        if fg and not is_ours(fg):
            self.game_hwnd = fg
        s = self.app.data["settings"]
        self.view = ("root", None)
        self.pos = None if (s["center"] or s["x"] is None or s["y"] is None) else (s["x"], s["y"])
        self.cursor0 = cursor_pos() if s["restore_cursor"] else None
        self.win.attributes("-alpha", s["opacity"])
        self.win.attributes("-topmost", bool(s["on_top"]))
        self.render()
        self.win.deiconify()
        set_noactivate(self.win, True)
        self.visible = True
        self.win.after(40, self.keep_game_focus)

    def keep_game_focus(self):
        if IS_WIN and self.game_hwnd:
            fg = foreground()
            if fg != self.game_hwnd and is_ours(fg):
                focus_window(self.game_hwnd)

    def hide(self):
        self.win.withdraw()
        self.visible = False
        if self.cursor0:
            set_cursor_pos(*self.cursor0)
            self.cursor0 = None

    def hide_if_visible(self):
        if self.visible:
            self.hide()

    def toggle(self):
        self.hide() if self.visible else self.show()

    def drag_start(self, e):
        self._dx, self._dy = e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y()

    def drag_move(self, e):
        self.win.geometry("+%d+%d" % (e.x_root - self._dx, e.y_root - self._dy))

    def drag_end(self, e):
        self.pos = (self.win.winfo_x(), self.win.winfo_y())
        s = self.app.data["settings"]
        if not s["center"]:
            s["x"], s["y"] = self.pos
            self.app.save()



# ───────────────────────── Страницы главного окна ─────────────────────────
class HomePage(tk.Frame):
    """Экран 2: выбор категорий и заготовок для быстрого меню."""

    def __init__(self, app, parent):
        super().__init__(parent, bg=T["bg"])
        self.app, self.cat, self.cards, self.cols, self._cw = app, "Все", [], 0, -1
        self.chip_widgets = []
        tk.Label(self, text="Выбор категорий и заготовок", bg=T["bg"], fg=T["txt"],
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=24, pady=(20, 2))
        tk.Label(self, text="Нажми на карточку — она появится в быстром меню в игре (★). Нажми ещё раз — уберётся.",
                 bg=T["bg"], fg=T["sub"], font=("Segoe UI", 10)).pack(anchor="w", padx=24)
        self.chip_fr = tk.Frame(self, bg=T["bg"])
        self.chip_fr.pack(fill="x", padx=24, pady=(14, 8))
        self.chip_fr.bind("<Configure>", self.on_chip_cfg)
        self.scroll = ScrollFrame(self, T["bg"])
        self.scroll.pack(fill="both", expand=True, padx=(24, 12))
        self.scroll.canvas.bind("<Configure>", lambda e: self.relayout(), add="+")
        Btn(self, "⚙   Настроить панель", lambda: app.nav("editor"), kind="primary", w=260, h=42).pack(pady=14)
        self.refresh()

    def on_chip_cfg(self, e):
        if e.width != self._cw:
            self._cw = e.width
            flow(self.chip_fr, self.chip_widgets)

    def on_show(self):
        self.after(40, lambda: (flow(self.chip_fr, self.chip_widgets), self.relayout(True)))

    def set_cat(self, n):
        self.cat = n
        self.refresh()

    def refresh(self):
        cats = self.app.data["cats"]
        if self.cat != "Все" and self.cat not in cats:
            self.cat = "Все"
        for w in self.chip_widgets:
            w.destroy()
        self.chip_widgets = []
        for n in ["Все"] + cats:
            b = Btn(self.chip_fr, n, lambda n=n: self.set_cat(n), kind="primary" if n == self.cat else "ghost",
                    h=32, size=9, padx=14, bold=False)
            self.chip_widgets.append(b)
        flow(self.chip_fr, self.chip_widgets)
        self.scroll.clear()
        self.cards = []
        items = [it for it in self.app.data["items"] if self.cat == "Все" or it["cat"] == self.cat]
        for it in items:
            self.cards.append(ItemCard(self.scroll.inner, it, self.toggle_pin, T["bg"]))
        if not items:
            tk.Label(self.scroll.inner, text="Здесь пока пусто. Добавь записи в «Редакторе».", bg=T["bg"],
                     fg=T["sub"], font=("Segoe UI", 11)).grid(row=0, column=0, pady=30, padx=10)
        self.relayout(True)

    def relayout(self, force=False):
        w = self.scroll.canvas.winfo_width()
        cols = max(1, (w - 8) // 290)
        if not force and cols == self.cols:
            return
        self.cols = cols
        for c in range(14):
            self.scroll.inner.columnconfigure(c, weight=0, uniform="")
        for c in range(cols):
            self.scroll.inner.columnconfigure(c, weight=1, uniform="card")
        for i, card in enumerate(self.cards):
            card.grid(row=i // cols, column=i % cols, sticky="ew", padx=4, pady=4)

    def toggle_pin(self, card):
        card.item["pin"] = not card.item.get("pin")
        card.draw()
        self.app.save()


class EditorPage(tk.Frame):
    """Экран 4: редактор заготовок и порядок."""

    def __init__(self, app, parent):
        super().__init__(parent, bg=T["bg"])
        self.app, self.sel, self.mode, self.map = app, None, "add", []
        tk.Label(self, text="Редактор заготовок", bg=T["bg"], fg=T["txt"],
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=24, pady=(20, 8))
        seg = tk.Frame(self, bg=T["bg"])
        seg.pack(anchor="w", padx=24)
        self.b_add = Btn(seg, "Добавить", lambda: self.set_mode("add"), kind="primary", w=110, h=34)
        self.b_del = Btn(seg, "Удалить", lambda: self.set_mode("del"), kind="ghost", w=110, h=34)
        self.b_add.pack(side="left", padx=(0, 8))
        self.b_del.pack(side="left")
        cols = tk.Frame(self, bg=T["bg"])
        cols.pack(fill="both", expand=True, padx=24, pady=(12, 0))
        cols.columnconfigure(0, weight=3)
        cols.columnconfigure(1, weight=2, minsize=300)
        cols.rowconfigure(0, weight=1)
        left = tk.Frame(cols, bg=T["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        self.form = tk.Frame(left, bg=T["bg"])
        self.form.pack(fill="both", expand=True)
        self.delbox = tk.Frame(left, bg=T["bg"])
        self.build_form()
        self.build_delbox()
        self.build_order(cols)
        bottom = tk.Frame(self, bg=T["bg"])
        bottom.pack(fill="x", padx=24, pady=14)
        Btn(bottom, "⟲   Автосортировка", self.autosort, kind="ghost", h=38).pack(side="left")
        Btn(bottom, "✓   Сохранить изменения", self.save_all, kind="primary", h=38).pack(side="right")
        self.refresh_list()

    # ── построение ──
    def build_form(self):
        f = self.form
        cap(f, "Название:", (4, 4))
        self.e_title = mk_entry(f)
        self.e_title.pack(fill="x", ipady=7)
        cap(f, "Текст:")
        self.t_text = mk_text(f, 7)
        self.t_text.pack(fill="x")
        tk.Label(f, text="Каждая строка — отдельное сообщение. «~» в начале строки — без Enter (допишешь сам).",
                 bg=T["bg"], fg=T["sub"], font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 0))
        cap(f, "Категория:")
        row = tk.Frame(f, bg=T["bg"])
        row.pack(fill="x")
        self.c_cat = ttk.Combobox(row, values=self.app.data["cats"], width=26)
        self.c_cat.pack(side="left", ipady=4)
        self.b_apply = Btn(row, "+   Добавить", self.apply, kind="primary", h=36)
        self.b_apply.pack(side="left", padx=10)
        row2 = tk.Frame(f, bg=T["bg"])
        row2.pack(fill="x", pady=(12, 0))
        self.c_ent = ttk.Combobox(row2, values=ENTER_VALUES, state="readonly", width=24)
        self.c_ent.current(0)
        self.c_ent.pack(side="left", ipady=3)
        self.v_pin = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="В быстром меню (★)", variable=self.v_pin).pack(side="left", padx=14)
        row3 = tk.Frame(f, bg=T["bg"])
        row3.pack(fill="x", pady=(10, 0))
        for text, cmd in (("Новая запись", self.clear_form), ("Переименовать категорию", self.rename_cat),
                          ("Удалить категорию", self.delete_cat), ("Импорт списком", self.import_list)):
            Btn(row3, text, cmd, kind="flat", h=32, size=9, padx=10).pack(side="left", padx=(0, 2))

    def build_delbox(self):
        tk.Label(self.delbox, bg=T["bg"], fg=T["sub"], justify="left", font=("Segoe UI", 11),
                 text="Выбери запись в списке справа\nи нажми кнопку ниже.").pack(anchor="w", pady=(20, 14))
        Btn(self.delbox, "🗑   Удалить выбранную запись", self.delete_sel, kind="danger", h=40).pack(anchor="w")

    def build_order(self, cols):
        card = tk.Frame(cols, bg=T["card"])
        card.grid(row=0, column=1, sticky="nsew")
        hd = tk.Frame(card, bg=T["card"])
        hd.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(hd, text="Порядок", bg=T["card"], fg=T["txt"], font=("Segoe UI", 11, "bold")).pack(side="left")
        Btn(hd, "↓", lambda: self.move(1), kind="ghost", w=36, h=30, bg=T["card"]).pack(side="right")
        Btn(hd, "↑", lambda: self.move(-1), kind="ghost", w=36, h=30, bg=T["card"]).pack(side="right", padx=(0, 6))
        self.flt = ttk.Combobox(card, values=["Все"] + self.app.data["cats"], state="readonly")
        self.flt.set("Все")
        self.flt.pack(fill="x", padx=14, pady=(0, 8), ipady=3)
        self.flt.bind("<<ComboboxSelected>>", lambda e: self.refresh_list())
        lf = tk.Frame(card, bg=T["card"])
        lf.pack(fill="both", expand=True, padx=(14, 6), pady=(0, 12))
        sb = ttk.Scrollbar(lf, orient="vertical")
        self.lb = tk.Listbox(lf, bg=T["card"], fg=T["txt"], selectbackground=T["acc"], selectforeground="#ffffff",
                             highlightthickness=0, bd=0, activestyle="none", exportselection=False,
                             font=("Segoe UI", 10), yscrollcommand=sb.set)
        sb.config(command=self.lb.yview)
        sb.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True)
        self.lb.bind("<<ListboxSelect>>", self.on_select)

    # ── данные ──
    def items(self):
        return self.app.data["items"]

    def refresh_combos(self):
        cats = self.app.data["cats"]
        self.c_cat["values"] = cats
        self.flt["values"] = ["Все"] + cats
        if self.flt.get() not in ["Все"] + cats:
            self.flt.set("Все")

    def refresh_list(self, keep=None):
        flt = self.flt.get() or "Все"
        its = self.items()
        self.map = [i for i, it in enumerate(its) if flt == "Все" or it["cat"] == flt]
        self.lb.delete(0, "end")
        for i in self.map:
            self.lb.insert("end", ("★  " if its[i].get("pin") else "     ") + its[i]["title"])
        if keep is not None and keep in self.map:
            p = self.map.index(keep)
            self.lb.selection_set(p)
            self.lb.see(p)

    def after_change(self, keep=None):
        self.app.save()
        self.refresh_combos()
        self.refresh_list(keep)
        self.app.refresh_home()

    def set_mode(self, m):
        self.mode = m
        self.b_add.set_kind("primary" if m == "add" else "ghost")
        self.b_del.set_kind("primary" if m == "del" else "ghost")
        if m == "add":
            self.delbox.pack_forget()
            self.form.pack(fill="both", expand=True)
        else:
            self.form.pack_forget()
            self.delbox.pack(fill="both", expand=True)

    def on_select(self, _=None):
        s = self.lb.curselection()
        if not s:
            return
        self.sel = self.map[s[0]]
        if self.mode == "add":
            self.load_form(self.items()[self.sel])

    def load_form(self, it):
        self.e_title.delete(0, "end")
        self.e_title.insert(0, it["title"])
        self.t_text.delete("1.0", "end")
        self.t_text.insert("1.0", it["text"])
        self.c_cat.set(it["cat"])
        e = it.get("enter")
        self.c_ent.current(0 if e is None else (1 if e else 2))
        self.v_pin.set(bool(it.get("pin")))
        self.b_apply.set_text("✓   Применить")

    def clear_form(self):
        self.sel = None
        self.e_title.delete(0, "end")
        self.t_text.delete("1.0", "end")
        self.c_ent.current(0)
        self.v_pin.set(False)
        self.lb.selection_clear(0, "end")
        self.b_apply.set_text("+   Добавить")
        self.e_title.focus_set()

    def apply(self):
        title = self.e_title.get().strip()
        text = self.t_text.get("1.0", "end").rstrip("\n")
        cat = self.c_cat.get().strip().replace("|", "/")
        if not title or not text.strip() or not cat:
            messagebox.showwarning("Kurgan Quick Panel", "Заполни название, текст и категорию.")
            return
        i = self.c_ent.current()
        enter = None if i <= 0 else (i == 1)
        d = self.app.data
        if cat not in d["cats"]:
            d["cats"].append(cat)
        if self.sel is None:
            d["items"].append({"title": title, "text": text, "cat": cat, "desc": "", "enter": enter,
                               "pin": self.v_pin.get()})
            keep = len(d["items"]) - 1
            self.clear_form()
            self.c_cat.set(cat)
            self.app.toast.show("Добавлено: " + title)
        else:
            it = d["items"][self.sel]
            it.update(title=title, text=text, cat=cat, enter=enter, pin=self.v_pin.get())
            keep = self.sel
            self.app.toast.show("Изменено: " + title)
        self.after_change(keep)

    def delete_sel(self):
        if self.sel is None or self.sel >= len(self.items()):
            self.app.toast.show("Сначала выбери запись справа")
            return
        it = self.items()[self.sel]
        if messagebox.askyesno("Удалить", "Удалить «%s»?" % it["title"]):
            del self.items()[self.sel]
            self.sel = None
            self.after_change()

    def move(self, d):
        s = self.lb.curselection()
        if not s:
            return
        p = s[0]
        q = p + d
        if not (0 <= q < len(self.map)):
            return
        a, b = self.map[p], self.map[q]
        its = self.items()
        its[a], its[b] = its[b], its[a]
        self.sel = b
        self.after_change(b)

    def autosort(self):
        d = self.app.data
        order = {c: i for i, c in enumerate(d["cats"])}
        d["items"].sort(key=lambda it: (order.get(it["cat"], 99), it["title"].lower()))
        self.sel = None
        self.after_change()
        self.app.toast.show("Отсортировано по категориям и алфавиту")

    def save_all(self):
        self.app.save()
        self.app.toast.show("✓ Сохранено")

    def rename_cat(self):
        old = self.c_cat.get().strip()
        d = self.app.data
        if old not in d["cats"]:
            self.app.toast.show("Выбери категорию в списке")
            return
        n = ask_text(self.app, "Переименовать категорию", "Новое название:", old)
        if n and n != old and n not in d["cats"]:
            d["cats"] = [n if c == old else c for c in d["cats"]]
            for it in d["items"]:
                if it["cat"] == old:
                    it["cat"] = n
            self.c_cat.set(n)
            self.after_change()

    def delete_cat(self):
        c = self.c_cat.get().strip()
        d = self.app.data
        if c not in d["cats"]:
            self.app.toast.show("Выбери категорию в списке")
            return
        n = sum(1 for it in d["items"] if it["cat"] == c)
        if messagebox.askyesno("Удалить категорию", "Удалить категорию «%s» вместе с записями (%d)?" % (c, n)):
            d["items"] = [it for it in d["items"] if it["cat"] != c]
            d["cats"].remove(c)
            self.c_cat.set("")
            self.sel = None
            self.after_change()

    def import_list(self):
        dlg = tk.Toplevel(self.app.root)
        dlg.title("Импорт списком")
        dlg.configure(bg=T["bg"])
        dlg.transient(self.app.root)
        tk.Label(dlg, bg=T["bg"], fg=T["sub"], justify="left",
                 text="Вставь список: «/команда - описание» по одной на строку.\n"
                      "Категорию можно задать строкой «## Название»."
                 ).pack(anchor="w", padx=16, pady=(14, 6))
        cb = ttk.Combobox(dlg, values=self.app.data["cats"], width=30)
        cb.set(self.c_cat.get() or "Прочее")
        cb.pack(anchor="w", padx=16, pady=(0, 8))
        t = mk_text(dlg, 16)
        t.configure(width=70)
        t.pack(padx=16)

        def go():
            added = parse_commands(t.get("1.0", "end"), cb.get().strip() or "Прочее")
            d = self.app.data
            for it in added:
                if it["cat"] not in d["cats"]:
                    d["cats"].append(it["cat"])
                d["items"].append(it)
            dlg.destroy()
            self.after_change()
            self.app.toast.show("Добавлено записей: %d" % len(added))

        b = tk.Frame(dlg, bg=T["bg"])
        b.pack(pady=14)
        Btn(b, "Импортировать", go, kind="primary", h=36).pack(side="left", padx=4)
        Btn(b, "Отмена", dlg.destroy, kind="ghost", h=36).pack(side="left", padx=4)
        dark_titlebar(dlg)


class SettingsPage(tk.Frame):
    """Экран 3: настройки + превью."""

    def __init__(self, app, parent):
        super().__init__(parent, bg=T["bg"])
        self.app = app
        s = app.data["settings"]
        tk.Label(self, text="Настройки приложения", bg=T["bg"], fg=T["txt"],
                 font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=24, pady=(20, 4))
        cols = tk.Frame(self, bg=T["bg"])
        cols.pack(fill="both", expand=True, padx=24)
        cols.columnconfigure(0, weight=1)
        cols.columnconfigure(1, minsize=300)
        cols.rowconfigure(0, weight=1)
        sf = ScrollFrame(cols, T["bg"])
        sf.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        p = sf.inner
        self.head(p, "Горячие клавиши", 4)
        self.key_row(p, "Показать / скрыть меню", "hotkey")
        self.key_row(p, "СТОП (прервать отправку)", "stop_hotkey")
        self.key_row(p, "Клавиша открытия чата в игре", "chat_key")
        self.head(p, "Поведение")
        self.check(p, "Открывать поверх игры", "on_top")
        self.check(p, "Центрировать панель (по окну игры)", "center")
        self.check(p, "Возвращать курсор на место после выбора", "restore_cursor")
        self.check(p, "Закрывать меню после выбора", "hide_after")
        self.check(p, "Не пропускать горячую клавишу в игру", "suppress", app.register_hotkeys)
        self.head(p, "Отправка в чат")
        self.check(p, "Авто-Enter по умолчанию (отправлять сразу)", "auto_enter")
        self.check(p, "Открывать чат клавишей перед вставкой", "open_chat")
        cap(p, "Способ ввода", (6, 4))
        cb = ttk.Combobox(p, state="readonly", width=44,
                          values=["Вставка (Ctrl+V) — надёжнее для русского", "Набор текстом"])
        cb.current(0 if s["method"] == "paste" else 1)
        cb.pack(anchor="w", ipady=3)
        cb.bind("<<ComboboxSelected>>", lambda e: self.setv("method", "paste" if cb.current() == 0 else "type"))
        self.num(p, "Пауза после открытия чата, сек", "open_delay", 0.0, 3.0, 0.05)
        self.num(p, "Пауза перед Enter, сек", "paste_delay", 0.0, 3.0, 0.05)
        self.num(p, "Пауза между строками, сек", "line_pause", 0.3, 15.0, 0.1)
        self.av = tk.BooleanVar(value=autostart_enabled())
        ttk.Checkbutton(p, text="Запускать вместе с Windows (в фоне)", variable=self.av,
                        command=self.autostart).pack(anchor="w", pady=(10, 0))
        self.head(p, "Оформление")
        cap(p, "Цвет акцента", (0, 6))
        self.swatches(p)
        self.slider(p, "opacity", 0.4, 1.0, lambda v: "Прозрачность меню: %d%%" % round(v * 100))
        self.slider(p, "scale", 0.7, 1.7, lambda v: "Размер меню: %d%%" % round(v * 100))
        tk.Frame(p, bg=T["bg"], height=16).pack()

        right = tk.Frame(cols, bg=T["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        self.preview(right)
        bar = tk.Frame(right, bg=T["bg"])
        bar.pack(side="bottom", fill="x", pady=(10, 14))
        Btn(bar, "⟲   Сбросить", self.reset, kind="ghost", h=38).pack(side="left")
        Btn(bar, "✓   Сохранить", self.saved, kind="primary", h=38).pack(side="right")

    def setv(self, k, v):
        self.app.data["settings"][k] = v
        self.app.save()

    def head(self, p, text, top=16):
        tk.Label(p, text=text, bg=T["bg"], fg=T["txt"], font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(top, 4))

    def key_row(self, p, text, setting):
        cap(p, text, (8, 4))
        row = tk.Frame(p, bg=T["bg"])
        row.pack(fill="x")
        var = tk.StringVar(value=self.app.data["settings"][setting].upper())
        tk.Label(row, textvariable=var, bg=T["card"], fg=T["txt"], width=18, anchor="w", padx=12, pady=8,
                 font=("Segoe UI", 10)).pack(side="left")
        Btn(row, "Изменить", lambda: self.app.record_key(setting, var), kind="ghost", h=36).pack(side="left", padx=8)

    def check(self, p, text, setting, after=None):
        v = tk.BooleanVar(value=bool(self.app.data["settings"][setting]))

        def cb():
            self.setv(setting, v.get())
            if after:
                after()
        ttk.Checkbutton(p, text=text, variable=v, command=cb).pack(anchor="w", pady=2)

    def num(self, p, text, setting, lo, hi, step):
        cap(p, text, (8, 4))
        v = tk.StringVar(value=str(self.app.data["settings"][setting]))

        def cb(*_):
            try:
                self.setv(setting, max(lo, min(hi, float(v.get().replace(",", ".")))))
            except ValueError:
                pass
        sp = ttk.Spinbox(p, from_=lo, to=hi, increment=step, width=8, textvariable=v, command=cb)
        sp.pack(anchor="w", ipady=3)
        sp.bind("<FocusOut>", cb)
        sp.bind("<Return>", cb)

    def slider(self, p, setting, lo, hi, fmt):
        s = self.app.data["settings"]
        lab = tk.Label(p, text=fmt(s[setting]), bg=T["bg"], fg=T["txt"], font=("Segoe UI", 10))
        lab.pack(anchor="w", pady=(12, 2))
        sc = ttk.Scale(p, from_=lo, to=hi, orient="horizontal", length=300,
                       command=lambda v: lab.configure(text=fmt(float(v))))
        sc.set(s[setting])
        sc.pack(anchor="w")
        sc.bind("<ButtonRelease-1>", lambda e: self.setv(setting, round(float(sc.get()), 2)))

    def swatches(self, p):
        cur = self.app.data["settings"]["accent"].lower()
        row = tk.Frame(p, bg=T["bg"])
        row.pack(fill="x")
        for c in ACCENTS:
            cv = tk.Canvas(row, width=32, height=32, bg=T["bg"], highlightthickness=0, cursor="hand2")
            cv.create_oval(4, 4, 28, 28, fill=c, outline="#ffffff" if c.lower() == cur else T["bg"], width=2)
            cv.bind("<Button-1>", lambda e, c=c: self.set_accent(c))
            cv.pack(side="left", padx=3)
        Btn(row, "Свой цвет…", self.pick_color, kind="flat", h=30, size=9).pack(side="left", padx=8)

    def pick_color(self):
        c = colorchooser.askcolor(color=self.app.data["settings"]["accent"], title="Цвет акцента")[1]
        if c:
            self.set_accent(c)

    def set_accent(self, c):
        self.setv("accent", c)
        self.app.root.after(10, lambda: self.app.rebuild_ui("settings"))

    def autostart(self):
        if not set_autostart(self.av.get()):
            self.av.set(not self.av.get())
            messagebox.showwarning("Автозапуск", "Не удалось изменить автозапуск.\n"
                                                  "Запусти программу от имени администратора.")

    def preview(self, parent):
        tk.Label(parent, text="Превью", bg=T["bg"], fg=T["sub"], font=("Segoe UI", 10)).pack(anchor="w", pady=(6, 6))
        box = tk.Frame(parent, bg=T["line"])
        box.pack(fill="x")
        inner = tk.Frame(box, bg=T["bg"])
        inner.pack(fill="x", padx=1, pady=1)
        hd = tk.Frame(inner, bg=T["side"])
        hd.pack(fill="x")
        tk.Frame(hd, bg=T["acc"], width=4).pack(side="left", fill="y")
        tk.Label(hd, text="  Kurgan RP | ", bg=T["side"], fg=T["txt"], font=("Segoe UI", 11, "bold")).pack(side="left", pady=10)
        tk.Label(hd, text="QuickPanel", bg=T["side"], fg=T["acc_hi"], font=("Segoe UI", 11, "bold")).pack(side="left")
        tk.Label(hd, text="✕", bg=T["side"], fg=T["sub"], padx=12).pack(side="right")
        pins = [it for it in self.app.data["items"] if it.get("pin")][:2]
        for it in pins:
            r = tk.Frame(inner, bg=T["bg"])
            r.pack(fill="x", padx=6, pady=1)
            tk.Label(r, text=icon_of(it), fg=T["acc"], bg=T["bg"], width=2, font=("Segoe UI Symbol", 12)).pack(side="left", padx=(8, 4), pady=8)
            tk.Label(r, text=it["title"], fg=T["txt"], bg=T["bg"], font=("Segoe UI", 10)).pack(side="left")
        r = tk.Frame(inner, bg=T["bg"])
        r.pack(fill="x", padx=6, pady=(1, 8))
        tk.Label(r, text="⚙", fg=T["acc"], bg=T["bg"], width=2, font=("Segoe UI Symbol", 12)).pack(side="left", padx=(8, 4), pady=8)
        tk.Label(r, text="Настройки", fg=T["acc_hi"], bg=T["bg"], font=("Segoe UI", 10)).pack(side="left")

    def reset(self):
        if messagebox.askyesno("Сбросить", "Сбросить все настройки к стандартным?\n(Записи не удаляются.)"):
            s = self.app.data["settings"]
            s.clear()
            s.update(DEFAULTS)
            self.app.save()
            self.app.register_hotkeys()
            self.app.root.after(10, lambda: self.app.rebuild_ui("settings"))

    def saved(self):
        self.app.save()
        self.app.toast.show("✓ Настройки сохранены")


class AboutPage(tk.Frame):
    def __init__(self, app, parent):
        super().__init__(parent, bg=T["bg"])
        self.app = app
        tk.Label(self, text="О программе", bg=T["bg"], fg=T["txt"], font=("Segoe UI", 16, "bold")).pack(anchor="w", padx=24, pady=(20, 10))
        s = app.data["settings"]
        txt = ("Kurgan RP QuickPanel  v%s\n\n"
               "%s — показать / скрыть быстрое меню над игрой.\n"
               "%s — прервать отправку.\n\n"
               "Выбери записи на «Главной» (★) — они попадут в меню. Остальное — в «Редакторе».\n"
               "Игру запускай в окне или «без рамки»: поверх полноэкранного режима меню показать нельзя.\n"
               "Fn — аппаратная клавиша ноутбука, программа её не видит: используй F6.\n\n"
               "Данные: %s") % (VERSION, s["hotkey"].upper(), s["stop_hotkey"].upper(), DATA_DIR)
        tk.Label(self, text=txt, bg=T["bg"], fg=T["sub"], justify="left", font=("Segoe UI", 10),
                 wraplength=620).pack(anchor="w", padx=24)
        bar = tk.Frame(self, bg=T["bg"])
        bar.pack(anchor="w", padx=24, pady=18)
        Btn(bar, "Открыть папку данных", lambda: self.opn(DATA_DIR), kind="ghost", h=38).pack(side="left", padx=(0, 8))
        Btn(bar, "Лог ошибок", lambda: self.opn(LOG_FILE), kind="ghost", h=38).pack(side="left", padx=(0, 8))
        Btn(bar, "Выход из программы", app.quit, kind="danger", h=38).pack(side="left")
        tk.Label(self, text="Поделиться набором", bg=T["bg"], fg=T["txt"],
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=24, pady=(14, 2))
        tk.Label(self, text="Экспорт сохраняет все твои записи и категории в один файл — отправь его другу.\n"
                            "Импорт добавляет записи из файла к твоим (дубликаты пропускаются). Настройки не передаются.",
                 bg=T["bg"], fg=T["sub"], justify="left", font=("Segoe UI", 10)).pack(anchor="w", padx=24)
        bar2 = tk.Frame(self, bg=T["bg"])
        bar2.pack(anchor="w", padx=24, pady=12)
        Btn(bar2, "⭱   Экспорт набора", self.export_set, kind="primary", h=38).pack(side="left", padx=(0, 8))
        Btn(bar2, "⭳   Импорт набора", self.import_set, kind="ghost", h=38).pack(side="left")

    def export_set(self):
        d = self.app.data
        path = filedialog.asksaveasfilename(title="Сохранить набор", defaultextension=".json",
                                            initialfile="kurgan_quickpanel_nabor.json",
                                            filetypes=[("Набор QuickPanel", "*.json")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"kind": "kurgan-quickpanel-set", "cats": d["cats"], "items": d["items"]},
                          f, ensure_ascii=False, indent=1)
            self.app.toast.show("✓ Набор сохранён")
        except Exception as ex:
            messagebox.showerror("Экспорт", "Не удалось сохранить файл:\n%s" % ex)

    def import_set(self):
        path = filedialog.askopenfilename(title="Открыть набор",
                                          filetypes=[("Набор QuickPanel", "*.json"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                items = json.load(f)["items"]
            assert isinstance(items, list)
        except Exception:
            messagebox.showerror("Импорт", "Это не файл набора QuickPanel.")
            return
        d = self.app.data
        have = {(it["title"], it["text"], it["cat"]) for it in d["items"]}
        n = 0
        for it in items:
            if not isinstance(it, dict) or not it.get("title") or not it.get("text"):
                continue
            new = {"title": str(it["title"]), "text": str(it["text"]), "cat": str(it.get("cat") or "Прочее"),
                   "desc": str(it.get("desc") or ""), "enter": it.get("enter"), "pin": bool(it.get("pin"))}
            key = (new["title"], new["text"], new["cat"])
            if key in have:
                continue
            have.add(key)
            if new["cat"] not in d["cats"]:
                d["cats"].append(new["cat"])
            d["items"].append(new)
            n += 1
        self.app.pages["editor"].after_change()
        self.app.toast.show("Добавлено записей: %d" % n)

    def opn(self, path):
        try:
            if os.path.exists(path):
                os.startfile(path)
        except Exception:
            pass


# ───────────────────────── Приложение ─────────────────────────
NAV = [("home", "⌂", "Главная"), ("editor", "✎", "Редактор"), ("settings", "⚙", "Настройки"), ("about", "ⓘ", "О программе")]


class App:
    def __init__(self):
        self.data = load_data()
        set_theme(self.data["settings"]["accent"])
        self.q = queue.Queue()
        self.cancel = threading.Event()
        self.sending = False
        self.hk = []
        self.pages, self.nav_btns, self.shell = {}, {}, None
        self.root = tk.Tk()
        self.root.title("Kurgan RP QuickPanel")
        self.root.configure(bg=T["bg"])
        self.root.geometry("1060x680")
        self.root.minsize(960, 620)
        try:
            self.root.iconbitmap(default=resource_path("icon.ico"))
        except Exception:
            pass
        self.root.report_callback_exception = lambda *a: self.log_exc("".join(traceback.format_exception(*a)))
        try:
            self.dpi = self.root.winfo_fpixels("1i") / 96.0
        except Exception:
            self.dpi = 1.0
        self.style()
        self.toast = Toast(self.root)
        self.menu = QuickMenu(self)
        self.build_shell("home")
        dark_titlebar(self.root)
        self.root.bind_all("<MouseWheel>", lambda e: on_wheel(self.root, e))
        self.root.protocol("WM_DELETE_WINDOW", self.root.iconify)  # крестик = свернуть, выход — кнопкой
        self.register_hotkeys()
        self.poll()
        if "--hidden" in sys.argv:
            self.root.iconify()

    # размеры быстрого меню
    def px(self, n):
        return int(n * self.data["settings"]["scale"] * self.dpi)

    def fs(self, n):
        return max(7, int(round(n * self.data["settings"]["scale"])))

    def save(self):
        try:
            save_data(self.data)
        except Exception:
            self.log_exc(traceback.format_exc())

    def log_exc(self, text=None):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + (text or traceback.format_exc()) + "\n")
        except Exception:
            pass

    def poll(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            self.log_exc()
        self.root.after(30, self.poll)

    def resolve_enter(self, item):
        e = item.get("enter")
        return self.data["settings"]["auto_enter"] if e is None else bool(e)

    # ── оболочка окна ──
    def build_shell(self, page="home"):
        if self.shell is not None:
            self.shell.destroy()
        self.root.configure(bg=T["bg"])
        self.shell = tk.Frame(self.root, bg=T["bg"])
        self.shell.pack(fill="both", expand=True)
        side = tk.Frame(self.shell, bg=T["side"], width=236)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = tk.Frame(side, bg=T["side"])
        logo.pack(anchor="w", padx=24, pady=(26, 0))
        tk.Label(logo, text="KURGAN ", bg=T["side"], fg=T["txt"], font=("Segoe UI", 19, "bold")).pack(side="left")
        tk.Label(logo, text="RP", bg=T["side"], fg=T["acc_hi"], font=("Segoe UI", 19, "bold")).pack(side="left")
        tk.Label(side, text="QuickPanel", bg=T["side"], fg=T["txt"], font=("Segoe UI", 14)).pack(anchor="w", padx=24, pady=(0, 24))
        self.nav_btns = {}
        for key, icon, text in NAV:
            b = Btn(side, text, lambda k=key: self.nav(k), kind="nav", bg=T["side"], w=202, h=42,
                    align="left", icon=icon, size=11, bold=False)
            b.pack(padx=17, pady=3)
            self.nav_btns[key] = b
        box = tk.Frame(side, bg=T["card"])
        box.pack(side="bottom", fill="x", padx=17, pady=18)
        self.status = tk.Label(box, text="● Готов к запуску", bg=T["card"], fg=T["ok"], anchor="w",
                               justify="left", wraplength=180, font=("Segoe UI", 9))
        self.status.pack(fill="x", padx=12, pady=(10, 0))
        tk.Label(box, text="v" + VERSION, bg=T["card"], fg=T["sub"], anchor="w", font=("Segoe UI", 9)).pack(fill="x", padx=12, pady=(2, 10))
        content = tk.Frame(self.shell, bg=T["bg"])
        content.pack(side="left", fill="both", expand=True)
        self.pages = {"home": HomePage(self, content), "editor": EditorPage(self, content),
                      "settings": SettingsPage(self, content), "about": AboutPage(self, content)}
        self.nav(page)
        self.refresh_status()

    def nav(self, name):
        for p in self.pages.values():
            p.pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        for k, b in self.nav_btns.items():
            b.set_kind("navon" if k == name else "nav")
        on_show = getattr(self.pages[name], "on_show", None)
        if on_show:
            on_show()

    def rebuild_ui(self, page="home"):
        set_theme(self.data["settings"]["accent"])
        self.style()
        self.build_shell(page)

    def refresh_home(self):
        p = self.pages.get("home")
        if p:
            p.refresh()

    def show_manager(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def open_panel(self):
        self.menu.hide()
        self.show_manager()

    def set_status(self, text, ok=True):
        self._status = (text, ok)
        if getattr(self, "status", None):
            try:
                self.status.configure(text=("● " if ok else "⚠ ") + text, fg=T["ok"] if ok else T["warn"])
            except tk.TclError:
                pass

    def refresh_status(self):
        t = getattr(self, "_status", None)
        if t:
            self.set_status(*t)

    def quit(self):
        self.cancel.set()
        self.unregister_hotkeys()
        self.save()
        self.root.destroy()

    # ── горячие клавиши ──
    def unregister_hotkeys(self):
        if keyboard is None:
            return
        for h in self.hk:
            try:
                keyboard.remove_hotkey(h)
            except Exception:
                pass
        self.hk = []

    def register_hotkeys(self):
        self.unregister_hotkeys()
        if keyboard is None:
            self.set_status("Нет библиотеки keyboard", False)
            return
        s = self.data["settings"]
        errs = []
        for key, cb, sup in (("hotkey", lambda: self.q.put(self.menu.toggle), s["suppress"]),
                             ("stop_hotkey", self.stop_sending, False)):
            try:
                self.hk.append(keyboard.add_hotkey(s[key], cb, suppress=sup))
            except Exception as ex:
                errs.append("%s: %s" % (s[key], ex))
        try:
            self.hk.append(keyboard.add_hotkey("esc", lambda: self.q.put(self.menu.hide_if_visible), suppress=False))
        except Exception:
            pass
        if errs:
            self.set_status("Клавиша не назначена: " + "; ".join(errs), False)
        elif is_admin():
            self.set_status("Готов к запуску · %s" % s["hotkey"].upper())
        else:
            self.set_status("Запущено не от администратора — если игра от админа, клавиши не дойдут", False)

    def stop_sending(self):
        self.cancel.set()
        self.q.put(lambda: self.toast.show("Остановлено"))

    def record_key(self, setting, var):
        if keyboard is None:
            return
        var.set("Нажми клавишу…")
        self.unregister_hotkeys()

        def work():
            try:
                hk = keyboard.read_hotkey(suppress=False)
            except Exception:
                hk = None

            def done():
                if hk:
                    self.data["settings"][setting] = hk
                    self.save()
                var.set(self.data["settings"][setting].upper())
                self.register_hotkeys()
            self.q.put(done)
        threading.Thread(target=work, daemon=True).start()

    def style(self):
        r = self.root
        st = ttk.Style(r)
        st.theme_use("clam")
        st.configure(".", background=T["bg"], foreground=T["txt"], fieldbackground=T["card"], bordercolor=T["line"],
                     lightcolor=T["card"], darkcolor=T["card"], troughcolor=T["card2"], focuscolor=T["bg"],
                     font=("Segoe UI", 10))
        st.configure("TFrame", background=T["bg"])
        st.configure("TLabel", background=T["bg"], foreground=T["txt"])
        st.configure("TCheckbutton", background=T["bg"], foreground=T["txt"], padding=5,
                     indicatorbackground=T["card2"], indicatorforeground="#ffffff")
        st.map("TCheckbutton", background=[("active", T["bg"])],
               indicatorbackground=[("selected", T["acc"]), ("active", T["line"])],
               indicatorcolor=[("selected", T["acc"]), ("!selected", T["card2"])])
        st.configure("TCombobox", fieldbackground=T["card"], background=T["card2"], foreground=T["txt"],
                     arrowcolor=T["txt"], selectbackground=T["card"], selectforeground=T["txt"], bordercolor=T["line"])
        st.map("TCombobox", fieldbackground=[("readonly", T["card"])], foreground=[("readonly", T["txt"])])
        st.configure("TSpinbox", fieldbackground=T["card"], foreground=T["txt"], arrowcolor=T["txt"],
                     background=T["card2"], bordercolor=T["line"])
        st.configure("Vertical.TScrollbar", background=T["card2"], troughcolor=T["bg"], bordercolor=T["bg"],
                     arrowcolor=T["sub"], lightcolor=T["card2"], darkcolor=T["card2"])
        st.configure("Horizontal.TScale", background=T["bg"], troughcolor=T["card2"], lightcolor=T["acc"],
                     darkcolor=T["acc"], bordercolor=T["card2"])
        r.option_add("*TCombobox*Listbox.background", T["card"])
        r.option_add("*TCombobox*Listbox.foreground", T["txt"])
        r.option_add("*TCombobox*Listbox.selectBackground", T["acc"])
        r.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

    # ── отправка в игру ──
    def send(self, item, enter):
        lines = [l for l in item["text"].split("\n") if l.strip()]
        if not lines:
            return
        if keyboard is None:
            self.toast.show("Нет библиотеки keyboard — панель не может печатать")
            return
        if self.sending:
            self.toast.show("Ещё идёт отправка (стоп: %s)" % self.data["settings"]["stop_hotkey"].upper())
            return
        self.cancel.clear()
        self.sending = True
        threading.Thread(target=self._worker, args=(lines, enter), daemon=True).start()

    def _sleep(self, sec):
        end = time.time() + sec
        while time.time() < end and not self.cancel.is_set():
            time.sleep(0.02)

    def _wait_user_enter(self, pause):
        self.q.put(lambda: self.toast.show("Допиши и нажми Enter — продолжу", 2500))
        end = time.time() + 120
        while not self.cancel.is_set() and time.time() < end:
            if keyboard.is_pressed("enter"):
                while keyboard.is_pressed("enter") and not self.cancel.is_set():
                    time.sleep(0.02)
                break
            time.sleep(0.03)
        self._sleep(pause)

    def _worker(self, lines, enter):
        s = self.data["settings"]
        try:
            self._sleep(0.25)
            for i, raw in enumerate(lines):
                if self.cancel.is_set():
                    break
                no_enter = raw.startswith("~")
                line = raw[1:] if no_enter else raw
                press = enter and not no_enter
                if s["open_chat"]:
                    keyboard.send(s["chat_key"])
                    self._sleep(float(s["open_delay"]))
                if s["method"] == "type" or not set_clipboard(line):
                    keyboard.write(line, delay=0.004)
                else:
                    self._sleep(0.03)
                    keyboard.send("ctrl+v")
                self._sleep(float(s["paste_delay"]))
                if press:
                    keyboard.send("enter")
                if i < len(lines) - 1:
                    if press:
                        self._sleep(float(s["line_pause"]))
                    else:
                        self._wait_user_enter(float(s["line_pause"]))
        except Exception:
            self.log_exc()
            self.q.put(lambda: self.toast.show("Ошибка отправки, см. error.log"))
        finally:
            self.sending = False


def main():
    if not single_instance():
        try:
            messagebox.showinfo("Kurgan RP QuickPanel", "Программа уже запущена.")
        except Exception:
            pass
        return
    app = App()
    app.root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
            messagebox.showerror("Kurgan RP QuickPanel", "Ошибка запуска. Подробности:\n" + LOG_FILE)
        except Exception:
            pass
