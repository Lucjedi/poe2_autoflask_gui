"""
PoE2 Auto-Flask (GUI) — por Lucjedi
-----------------------------------
Lê vida e mana do Path of Exile 2 e aperta a tecla do frasco quando o valor
fica abaixo do limite configurado (em % ou em número inteiro).

Fontes de leitura:
  - Números (OCR): lê o texto "710/710" ao lado dos orbes (mais preciso).
  - Orbe (cor): mede o nível do líquido vermelho/azul (não precisa de OCR).
  - Automático: usa os números quando aparecem; senão, o orbe.

Requisitos (Windows):
  pip install mss numpy pillow opencv-python pytesseract pywin32 pydirectinput
  + Tesseract OCR instalado (https://github.com/UB-Mannheim/tesseract/wiki)

Uso:
  python poe2_autoflask_gui.py                 -> abre a interface
  python poe2_autoflask_gui.py --testar x.png  -> só mede um print (debug)

Atalhos com o monitor ligado: F10 = pausar/retomar   F12 = parar
"""

import json
import os
import re
import sys
import threading
import time

# Pasta do programa: ao lado do .exe (PyInstaller) ou do .py
PASTA = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
         else os.path.dirname(os.path.abspath(__file__)))
ARQ_CONFIG = os.path.join(PASTA, "autoflask_config.json")
TESS_JUNTO = os.path.join(PASTA, "Tesseract-OCR", "tesseract.exe")

PADRAO = {
    "titulo_janela": "Path of Exile 2",
    "fonte": "auto",                 # "auto" | "numeros" | "orbe"
    "tesseract": r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    "intervalo_ms": 50,
    "aperto_ms": 80,
    "envio": "jogo",   # "jogo" (scancode) | "rewasd" (Send Input)
                       # | "interception" (driver: parece teclado físico)
                       # | "x360" / "ds4" (controle virtual via ViGEmBus;
                       #   a "tecla" vira botão: dpad_left, dpad_right...)
    "so_janela_ativa": True,
    "vida": {"ativo": True, "modo": "%", "limite": 50, "tecla": "1",
             "cooldown": 1.2},
    "mana": {"ativo": True, "modo": "%", "limite": 30, "tecla": "2",
             "cooldown": 1.2},
}

# ---------------- posições na tela (fração da área do jogo, 16:9) ----------
# Medidas em print 3840x2160 com o HUD padrão.
NUM_Y = (0.7278, 0.7523)             # linha "Life 710/710" e "Mana 166/322"
NUM_VIDA_X = (0.0443, 0.1029)
NUM_MANA_X = (0.9258, 0.9831)
ORBE_TOPO = 0.8264
ORBE_BASE = 0.9785                   # fundo "real" (escondido pela moldura)
ORBE_VIDA_X = 0.0794
ORBE_MANA_X = 0.9219
ORBE_LARGURA = 0.006


# ============================ LEITURA ============================

def _recorte(img, xs, ys):
    h, w = img.shape[:2]
    return img[int(ys[0] * h):int(ys[1] * h), int(xs[0] * w):int(xs[1] * w)]


def ler_numero(img, xs):
    """OCR de 'atual/máximo'. Retorna (atual, maximo) ou None."""
    import cv2
    import numpy as np
    import pytesseract
    crop = _recorte(img, xs, NUM_Y)
    branco = (crop.min(axis=2) > 170).astype(np.uint8) * 255
    if branco.mean() < 2:            # nada de texto branco: números ocultos
        return None
    escala = 2 * 2160 / img.shape[0]  # normaliza p/ o tamanho testado em 4K
    branco = cv2.resize(branco, None, fx=escala, fy=escala,
                        interpolation=cv2.INTER_NEAREST)
    branco = cv2.copyMakeBorder(255 - branco, 20, 20, 20, 20,
                                cv2.BORDER_CONSTANT, value=255)
    txt = pytesseract.image_to_string(
        branco, config="--psm 7 -c tessedit_char_whitelist=0123456789/")
    m = re.search(r"(\d+)\s*/\s*(\d+)", txt)
    if not m:
        return None
    atual, maximo = int(m.group(1)), int(m.group(2))
    if maximo == 0 or atual > maximo or maximo > 99999:
        return None
    return atual, maximo


def ler_orbe(img, cx, cor):
    """Porcentagem (0-100) pelo nível do líquido do orbe."""
    h, w = img.shape[:2]
    topo, base = int(ORBE_TOPO * h), int(ORBE_BASE * h)
    x = int(cx * w)
    meia = max(4, int(ORBE_LARGURA * w / 2))
    f = img[topo:min(base, h), x - meia:x + meia].astype("int16")
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    if cor == "vermelho":
        m = (r > 90) & (r > 1.8 * g) & (r > 1.8 * b)
    else:
        m = (b > 80) & (b > 1.4 * r) & (b > 1.15 * g)
    linhas = m.mean(axis=1) > 0.5
    altura = base - topo
    for i in range(len(linhas) - 2):
        if linhas[i] and linhas[i + 1] and linhas[i + 2]:
            return 100 * (altura - i) / altura
    return 0.0


class Leitor:
    """Junta OCR e orbe; lembra o último máximo lido para converter %."""

    def __init__(self, fonte):
        self.fonte = fonte
        self.maximo = {"vida": None, "mana": None}

    def ler(self, img, nome):
        """Retorna dict {pct, atual, maximo, fonte} ou None."""
        xs = NUM_VIDA_X if nome == "vida" else NUM_MANA_X
        if self.fonte in ("auto", "numeros"):
            try:
                r = ler_numero(img, xs)
            except Exception:
                r = None
            if r:
                self.maximo[nome] = r[1]
                return {"pct": 100 * r[0] / r[1], "atual": r[0],
                        "maximo": r[1], "fonte": "números"}
            if self.fonte == "numeros":
                return None
        cx = ORBE_VIDA_X if nome == "vida" else ORBE_MANA_X
        pct = ler_orbe(img, cx, "vermelho" if nome == "vida" else "azul")
        mx = self.maximo[nome]
        return {"pct": pct, "atual": round(pct * mx / 100) if mx else None,
                "maximo": mx, "fonte": "orbe"}


def abaixo_do_limite(leitura, cfg):
    if cfg["modo"] == "%":
        return leitura["pct"] < cfg["limite"]
    if leitura["atual"] is None:     # modo número sem saber o máximo ainda
        return False
    return leitura["atual"] < cfg["limite"]


# ============================ WINDOWS ============================

def _janelas_visiveis():
    """Lista (hwnd, titulo, x, y, w, h) das janelas visíveis (área cliente)."""
    import win32gui
    saida = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return True
        titulo = win32gui.GetWindowText(hwnd)
        if not titulo.strip():
            return True
        try:
            l, t, r, b = win32gui.GetClientRect(hwnd)
            x, y = win32gui.ClientToScreen(hwnd, (0, 0))
        except Exception:
            return True
        if r - l >= 300 and b - t >= 200:
            saida.append((hwnd, titulo, x, y, r - l, b - t))
        return True
    win32gui.EnumWindows(cb, None)
    return saida


def listar_janelas():
    """Títulos das janelas abertas (para o botão Escolher)."""
    vistos, nomes = set(), []
    for _, t, *_ in _janelas_visiveis():
        if t not in vistos and t not in ("Program Manager",):
            vistos.add(t)
            nomes.append(t)
    return nomes


def area_da_janela(titulo):
    """Acha a janela pelo título (exato ou contendo o texto, sem diferenciar
    maiúsculas). Retorna (hwnd, x, y, largura, altura) da área cliente."""
    alvo = titulo.strip().lower()
    if not alvo:
        return None
    candidatas = [j for j in _janelas_visiveis() if alvo in j[1].lower()]
    if not candidatas:
        return None
    exatas = [j for j in candidatas if j[1].lower() == alvo]
    j = max(exatas or candidatas, key=lambda j: j[4] * j[5])
    return j[0], j[2], j[3], j[4], j[5]


def recortar_16_9(img):
    """Tira faixas pretas: deixa só o retângulo 16:9 central (no PoE2 em
    tela cheia 16:9 não muda nada; ajuda em janelas de Remote Play)."""
    h, w = img.shape[:2]
    if abs(w / h - 16 / 9) < 0.01:
        return img
    if w / h > 16 / 9:
        nw = int(h * 16 / 9)
        x0 = (w - nw) // 2
        return img[:, x0:x0 + nw]
    nh = int(w * 9 / 16)
    y0 = (h - nh) // 2
    return img[y0:y0 + nh]


def capturar(sct, janela):
    import numpy as np
    _, x, y, w, h = janela
    shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
    return np.asarray(shot)[..., [2, 1, 0]]


def tecla_apertada(vk):
    import ctypes
    return ctypes.windll.user32.GetAsyncKeyState(vk) & 1


# ============================ ENVIO DE TECLAS ============================

VK = {**{f"f{i}": 0x6F + i for i in range(1, 25)},
      **{str(i): 0x30 + i for i in range(10)},
      **{chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)},
      **{f"num{i}": 0x60 + i for i in range(10)},
      "space": 0x20, "tab": 0x09, "insert": 0x2D, "home": 0x24,
      "pageup": 0x21, "pagedown": 0x22, "end": 0x23,
      "pause": 0x13, "scrolllock": 0x91}


class Teclado:
    """Envia teclas.
    modo "jogo":   SendInput por scancode (pydirectinput) direto pro jogo.
    modo "rewasd": SendInput por virtual-key, igual a um teclado na tela, que
                   é o que o dispositivo "Send Input" do reWASD captura.
    """

    def __init__(self, modo, aperto_ms):
        self.modo = modo
        self.aperto = aperto_ms / 1000
        if modo in ("x360", "ds4"):
            self._iniciar_pad(modo)
            return
        if modo == "interception":
            import interception
            interception.auto_capture_devices(keyboard=True, mouse=False)
            self.itc = interception
            return
        if modo == "jogo":
            import pydirectinput
            pydirectinput.PAUSE = 0
            pydirectinput.FAILSAFE = False
            self.pdi = pydirectinput
        else:
            import ctypes
            from ctypes import wintypes
            self.ct = ctypes
            ULONG_PTR = ctypes.c_size_t

            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                            ("dwFlags", wintypes.DWORD),
                            ("time", wintypes.DWORD),
                            ("dwExtraInfo", ULONG_PTR)]

            class MOUSEINPUT(ctypes.Structure):
                _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                            ("mouseData", wintypes.DWORD),
                            ("dwFlags", wintypes.DWORD),
                            ("time", wintypes.DWORD),
                            ("dwExtraInfo", ULONG_PTR)]

            class _U(ctypes.Union):
                _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

            class INPUT(ctypes.Structure):
                _fields_ = [("type", wintypes.DWORD), ("u", _U)]

            self.KEYBDINPUT, self.INPUT = KEYBDINPUT, INPUT
            self.user32 = ctypes.windll.user32

    def _iniciar_pad(self, modo):
        import vgamepad as vg
        self.vg = vg
        if modo == "ds4":
            self.pad = vg.VDS4Gamepad()
            D, B = vg.DS4_DPAD_DIRECTIONS, vg.DS4_BUTTONS
            self.dpad = {"dpad_left": D.DS4_BUTTON_DPAD_WEST,
                         "dpad_right": D.DS4_BUTTON_DPAD_EAST,
                         "dpad_up": D.DS4_BUTTON_DPAD_NORTH,
                         "dpad_down": D.DS4_BUTTON_DPAD_SOUTH}
            self.botoes = {"l1": B.DS4_BUTTON_SHOULDER_LEFT,
                           "r1": B.DS4_BUTTON_SHOULDER_RIGHT,
                           "cross": B.DS4_BUTTON_CROSS,
                           "circle": B.DS4_BUTTON_CIRCLE,
                           "square": B.DS4_BUTTON_SQUARE,
                           "triangle": B.DS4_BUTTON_TRIANGLE}
        else:
            self.pad = vg.VX360Gamepad()
            X = vg.XUSB_BUTTON
            self.dpad = {}
            self.botoes = {"dpad_left": X.XUSB_GAMEPAD_DPAD_LEFT,
                           "dpad_right": X.XUSB_GAMEPAD_DPAD_RIGHT,
                           "dpad_up": X.XUSB_GAMEPAD_DPAD_UP,
                           "dpad_down": X.XUSB_GAMEPAD_DPAD_DOWN,
                           "l1": X.XUSB_GAMEPAD_LEFT_SHOULDER,
                           "r1": X.XUSB_GAMEPAD_RIGHT_SHOULDER,
                           "cross": X.XUSB_GAMEPAD_A,
                           "circle": X.XUSB_GAMEPAD_B,
                           "square": X.XUSB_GAMEPAD_X,
                           "triangle": X.XUSB_GAMEPAD_Y}
        self.pad.reset()
        self.pad.update()
        time.sleep(0.5)          # dá tempo do Windows/jogo ver o controle

    def _pad(self, botao):
        botao = botao.lower()
        if botao in self.dpad:
            self.pad.directional_pad(direction=self.dpad[botao])
            self.pad.update()
            time.sleep(self.aperto)
            self.pad.directional_pad(
                direction=self.vg.DS4_DPAD_DIRECTIONS.DS4_BUTTON_DPAD_NONE)
        elif botao in self.botoes:
            self.pad.press_button(button=self.botoes[botao])
            self.pad.update()
            time.sleep(self.aperto)
            self.pad.release_button(button=self.botoes[botao])
        else:
            raise ValueError(f"Botão inválido: {botao} (use dpad_left, "
                             "dpad_right, dpad_up, dpad_down, l1, r1, "
                             "cross, circle, square, triangle)")
        self.pad.update()

    def _vk(self, tecla, soltar):
        vk = VK.get(tecla.lower())
        if vk is None:
            raise ValueError(f"Tecla não suportada: {tecla}")
        scan = self.user32.MapVirtualKeyW(vk, 0)
        flags = 0x0002 if soltar else 0          # KEYEVENTF_KEYUP
        if vk in (0x21, 0x22, 0x23, 0x24, 0x2D):
            flags |= 0x0001                      # tecla estendida
        inp = self.INPUT()
        inp.type = 1
        inp.u.ki = self.KEYBDINPUT(vk, scan, flags, 0, 0)
        self.user32.SendInput(1, self.ct.byref(inp), self.ct.sizeof(inp))

    def apertar(self, tecla):
        if self.modo in ("x360", "ds4"):
            self._pad(tecla)
        elif self.modo == "interception":
            self.itc.key_down(tecla)
            time.sleep(self.aperto)
            self.itc.key_up(tecla)
        elif self.modo == "jogo":
            self.pdi.keyDown(tecla)
            time.sleep(self.aperto)
            self.pdi.keyUp(tecla)
        else:
            self._vk(tecla, False)
            time.sleep(self.aperto)
            self._vk(tecla, True)


_TECLADOS = {}
_TECLADOS_LOCK = threading.Lock()


def obter_teclado(modo, aperto_ms):
    """Reaproveita o mesmo envio (evita criar vários controles virtuais)."""
    with _TECLADOS_LOCK:
        t = _TECLADOS.get(modo)
        if t is None:
            t = _TECLADOS[modo] = Teclado(modo, aperto_ms)
        t.aperto = aperto_ms / 1000
        return t


# ============================ MONITOR ============================

class Monitor(threading.Thread):
    def __init__(self, cfg, ao_status, ao_log):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.ao_status = ao_status
        self.ao_log = ao_log
        self.parar = threading.Event()
        self.pausado = False

    def run(self):
        import mss
        import win32gui
        cfg = self.cfg
        teclado = obter_teclado(cfg["envio"], cfg["aperto_ms"])
        leitor = Leitor(cfg["fonte"])
        ultimo = {"vida": 0.0, "mana": 0.0}
        tecla_apertada(0x79), tecla_apertada(0x7B)  # limpa estado anterior
        self.ao_log("Monitor iniciado.")
        with mss.mss() as sct:
            while not self.parar.is_set():
                if tecla_apertada(0x7B):           # F12
                    self.ao_log("F12: parado.")
                    break
                if tecla_apertada(0x79):           # F10
                    self.pausado = not self.pausado
                    self.ao_log("PAUSADO (F10)" if self.pausado
                                else "Retomado (F10)")
                if self.pausado:
                    self.ao_status(None, None, "Pausado")
                    time.sleep(0.1)
                    continue
                janela = area_da_janela(cfg["titulo_janela"])
                if not janela:
                    self.ao_status(None, None, "Janela não encontrada: "
                                   + cfg["titulo_janela"])
                    time.sleep(0.5)
                    continue
                if cfg["so_janela_ativa"] and \
                        win32gui.GetForegroundWindow() != janela[0]:
                    self.ao_status(None, None, "Jogo fora de foco")
                    time.sleep(0.3)
                    continue

                img = recortar_16_9(capturar(sct, janela))
                vida = leitor.ler(img, "vida")
                mana = leitor.ler(img, "mana")
                self.ao_status(vida, mana, "Ativo")
                vivo = vida is not None and vida["pct"] > 0
                agora = time.time()
                for nome, leitura in (("vida", vida), ("mana", mana)):
                    c = cfg[nome]
                    if not (c["ativo"] and vivo and leitura):
                        continue
                    if abaixo_do_limite(leitura, c) and \
                            agora - ultimo[nome] > c["cooldown"]:
                        try:
                            teclado.apertar(c["tecla"])
                        except Exception as e:
                            self.ao_log(f"Erro ao enviar tecla: {e}")
                        ultimo[nome] = agora
                        self.ao_log(f"{nome.capitalize()} {formatar(leitura)}"
                                    f" -> tecla {c['tecla']}")
                time.sleep(cfg["intervalo_ms"] / 1000)
        self.ao_status(None, None, "Parado")


def formatar(l):
    if not l:
        return "—"
    if l["atual"] is not None and l["maximo"]:
        return f"{l['atual']}/{l['maximo']} ({l['pct']:.0f}%)"
    return f"{l['pct']:.0f}%"


# ============================ CONFIG ============================

def carregar_config():
    cfg = json.loads(json.dumps(PADRAO))
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f:
            salvo = json.load(f)
        for k, v in salvo.items():
            if isinstance(v, dict) and k in cfg:
                cfg[k].update(v)
            else:
                cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def salvar_config(cfg):
    with open(ARQ_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ============================ DRIVER ViGEmBus ============================

VIGEM_PAGINA = "https://github.com/nefarius/ViGEmBus/releases/latest"
VIGEM_DOWNLOAD = ("https://github.com/nefarius/ViGEmBus/releases/download/"
                  "v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe")
VIGEM_WINGET = "winget install -e --id ViGEm.ViGEmBus"


def vigem_instalado():
    """Confere se o serviço do driver ViGEmBus existe no Windows."""
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Services\ViGEmBus"))
        return True
    except OSError:
        return False
    except ImportError:          # fora do Windows
        return True


# ============================ GUI ============================

def escolher_janela(root, var, listar):
    """Janelinha com a lista das janelas abertas; ao escolher, preenche var."""
    import tkinter as tk
    from tkinter import messagebox, ttk
    try:
        nomes = listar()
    except Exception as e:
        messagebox.showerror("Janelas", f"Não consegui listar as janelas:\n{e}")
        return
    win = tk.Toplevel(root)
    win.title("Escolher janela")
    win.transient(root)
    ttk.Label(win, text="Selecione a janela do jogo (ou do Remote Play):"
              ).pack(anchor="w", padx=10, pady=(10, 4))
    lb = tk.Listbox(win, width=60, height=14)
    lb.pack(fill="both", expand=True, padx=10)
    for n in nomes:
        lb.insert("end", n)

    def ok(_=None):
        sel = lb.curselection()
        if sel:
            var.set(lb.get(sel[0]))
        win.destroy()
    lb.bind("<Double-Button-1>", ok)
    fr = ttk.Frame(win)
    fr.pack(fill="x", padx=10, pady=10)
    ttk.Button(fr, text="Usar esta", command=ok).pack(side="right")
    ttk.Button(fr, text="Cancelar", command=win.destroy).pack(
        side="right", padx=6)
    ttk.Label(fr, text="Dica: depois você pode apagar parte do nome; ele "
              "procura pelo trecho.", foreground="gray").pack(side="left")


def abrir_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    faltando = []
    for mod, pacote in (("mss", "mss"), ("numpy", "numpy"),
                        ("PIL", "pillow"), ("cv2", "opencv-python"),
                        ("pytesseract", "pytesseract"),
                        ("win32gui", "pywin32"),
                        ("pydirectinput", "pydirectinput")):
        try:
            __import__(mod)
        except ImportError:
            faltando.append(pacote)
    if faltando:
        cmd = f'"{sys.executable}" -m pip install ' + " ".join(faltando)
        print("Pacotes faltando. Rode:\n" + cmd)
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(
            "Pacotes faltando",
            "Instale os pacotes que faltam rodando no terminal:\n\n" + cmd +
            "\n\n(o comando também foi impresso no console)")
        r.destroy()
        return

    cfg = carregar_config()
    fila = queue.Queue()
    estado = {"monitor": None}

    root = tk.Tk()
    root.title("PoE2 Auto-Flask — Lucjedi")
    root.resizable(False, False)
    pad = {"padx": 6, "pady": 4}

    # ---- leitura ao vivo ----
    vivo = ttk.LabelFrame(root, text="Leitura")
    vivo.grid(row=0, column=0, columnspan=2, sticky="ew", **pad)
    lbl_vida = tk.Label(vivo, text="Vida: —", fg="#c0392b",
                        font=("Segoe UI", 14, "bold"), width=22, anchor="w")
    lbl_mana = tk.Label(vivo, text="Mana: —", fg="#2e64c8",
                        font=("Segoe UI", 14, "bold"), width=22, anchor="w")
    lbl_estado = tk.Label(vivo, text="Parado", fg="gray")
    lbl_vida.grid(row=0, column=0, padx=8)
    lbl_mana.grid(row=0, column=1, padx=8)
    lbl_estado.grid(row=1, column=0, columnspan=2, sticky="w", padx=8)

    # ---- painéis vida / mana ----
    vars_ = {}

    def painel(nome, titulo, col):
        c = cfg[nome]
        fr = ttk.LabelFrame(root, text=titulo)
        fr.grid(row=1, column=col, sticky="nsew", **pad)
        v = {"ativo": tk.BooleanVar(value=c["ativo"]),
             "modo": tk.StringVar(value=c["modo"]),
             "limite": tk.StringVar(value=str(c["limite"])),
             "tecla": tk.StringVar(value=c["tecla"]),
             "cooldown": tk.StringVar(value=str(c["cooldown"]))}
        vars_[nome] = v
        ttk.Checkbutton(fr, text="Ativado", variable=v["ativo"]).grid(
            row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(fr, text="Usar abaixo de:").grid(row=1, column=0,
                                                   sticky="w", **pad)
        ttk.Spinbox(fr, from_=0, to=99999, width=7,
                    textvariable=v["limite"]).grid(row=1, column=1, **pad)
        ttk.Combobox(fr, values=["%", "valor"], width=6, state="readonly",
                     textvariable=v["modo"]).grid(row=1, column=2, **pad)
        ttk.Label(fr, text="Tecla / botão:").grid(row=2, column=0,
                                                  sticky="w", **pad)
        ttk.Combobox(fr, width=11, textvariable=v["tecla"],
                     values=["1", "2", "f13", "f14", "dpad_left",
                             "dpad_right", "dpad_up", "dpad_down",
                             "l1", "r1"]).grid(row=2, column=1, columnspan=2,
                                               sticky="w", **pad)
        ttk.Label(fr, text="Cooldown (s):").grid(row=3, column=0,
                                                 sticky="w", **pad)
        ttk.Spinbox(fr, from_=0.1, to=30, increment=0.1, width=7,
                    textvariable=v["cooldown"]).grid(row=3, column=1,
                                                     sticky="w", **pad)

    painel("vida", "Frasco de vida", 0)
    painel("mana", "Frasco de mana", 1)

    # ---- geral ----
    ger = ttk.LabelFrame(root, text="Geral")
    ger.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
    fontes = {"Automático (números, senão orbe)": "auto",
              "Só números (OCR)": "numeros", "Só orbe (cor)": "orbe"}
    v_fonte = tk.StringVar(value=next(k for k, x in fontes.items()
                                      if x == cfg["fonte"]))
    v_interv = tk.StringVar(value=str(cfg["intervalo_ms"]))
    v_ativa = tk.BooleanVar(value=cfg["so_janela_ativa"])
    envios = {"Direto no jogo": "jogo",
              "Via reWASD (Send Input)": "rewasd",
              "Como teclado físico (Interception)": "interception",
              "Controle virtual DS4 (botão)": "ds4",
              "Controle virtual Xbox 360 (botão)": "x360"}
    v_envio = tk.StringVar(value=next(k for k, x in envios.items()
                                      if x == cfg["envio"]))
    v_aperto = tk.StringVar(value=str(cfg["aperto_ms"]))
    v_tess = tk.StringVar(value=cfg["tesseract"])
    ttk.Label(ger, text="Leitura:").grid(row=0, column=0, sticky="w", **pad)
    ttk.Combobox(ger, values=list(fontes), textvariable=v_fonte, width=32,
                 state="readonly").grid(row=0, column=1, columnspan=2,
                                        sticky="w", **pad)
    ttk.Label(ger, text="Intervalo (ms):").grid(row=1, column=0,
                                                sticky="w", **pad)
    ttk.Spinbox(ger, from_=10, to=1000, increment=10, width=7,
                textvariable=v_interv).grid(row=1, column=1, sticky="w", **pad)
    ttk.Checkbutton(ger, text="Só com o jogo em foco",
                    variable=v_ativa).grid(row=1, column=2, sticky="w", **pad)
    ttk.Label(ger, text="Enviar tecla:").grid(row=3, column=0,
                                              sticky="w", **pad)
    ttk.Combobox(ger, values=list(envios), textvariable=v_envio, width=32,
                 state="readonly").grid(row=3, column=1, sticky="w", **pad)
    fr_ap = ttk.Frame(ger)
    fr_ap.grid(row=3, column=2, sticky="w", **pad)
    ttk.Label(fr_ap, text="Aperto (ms):").pack(side="left")
    ttk.Spinbox(fr_ap, from_=20, to=500, increment=10, width=5,
                textvariable=v_aperto).pack(side="left")
    v_janela = tk.StringVar(value=cfg["titulo_janela"])
    ttk.Label(ger, text="Janela:").grid(row=4, column=0, sticky="w", **pad)
    ttk.Entry(ger, textvariable=v_janela, width=34).grid(row=4, column=1,
                                                         sticky="w", **pad)
    ttk.Button(ger, text="Escolher...",
               command=lambda: escolher_janela(root, v_janela,
                                               listar_janelas)).grid(
        row=4, column=2, sticky="w", **pad)
    ttk.Label(ger, text="Tesseract:").grid(row=2, column=0, sticky="w", **pad)
    ttk.Entry(ger, textvariable=v_tess, width=40).grid(row=2, column=1,
                                                       sticky="w", **pad)

    def escolher_tess():
        p = filedialog.askopenfilename(filetypes=[("tesseract.exe", "*.exe")])
        if p:
            v_tess.set(p)
    ttk.Button(ger, text="...", width=3, command=escolher_tess).grid(
        row=2, column=2, sticky="w", **pad)

    # ---- log ----
    log = tk.Text(root, height=8, width=70, state="disabled")
    log.grid(row=4, column=0, columnspan=2, **pad)

    def escrever(msg):
        fila.put(("log", f"[{time.strftime('%H:%M:%S')}] {msg}"))

    def status(vida, mana, txt):
        fila.put(("status", vida, mana, txt))

    def ler_form():
        try:
            for nome in ("vida", "mana"):
                v = vars_[nome]
                limite = float(v["limite"].get().replace(",", "."))
                cfg[nome] = {
                    "ativo": v["ativo"].get(),
                    "modo": v["modo"].get(),
                    "limite": limite if v["modo"].get() == "%"
                    else int(limite),
                    "tecla": v["tecla"].get().strip().lower() or "1",
                    "cooldown": float(v["cooldown"].get().replace(",", ".")),
                }
            cfg["fonte"] = fontes[v_fonte.get()]
            cfg["titulo_janela"] = (v_janela.get().strip()
                                    or PADRAO["titulo_janela"])
            cfg["intervalo_ms"] = int(float(v_interv.get()))
            cfg["so_janela_ativa"] = v_ativa.get()
            cfg["envio"] = envios[v_envio.get()]
            cfg["aperto_ms"] = int(float(v_aperto.get()))
            cfg["tesseract"] = v_tess.get().strip()
        except ValueError:
            messagebox.showerror("Erro", "Algum número está inválido.")
            return False
        return True

    def preparar_ocr():
        if cfg["fonte"] == "orbe":
            return True
        import pytesseract
        if os.path.isfile(cfg["tesseract"]):
            pytesseract.pytesseract.tesseract_cmd = cfg["tesseract"]
        elif os.path.isfile(TESS_JUNTO):        # Tesseract junto do .exe
            pytesseract.pytesseract.tesseract_cmd = TESS_JUNTO
        try:
            pytesseract.get_tesseract_version()
            return True
        except Exception:
            if cfg["fonte"] == "numeros":
                messagebox.showerror(
                    "Tesseract", "Tesseract não encontrado. Instale ou "
                    "aponte o caminho do tesseract.exe.")
                return False
            escrever("Tesseract não encontrado: usando só o orbe.")
            cfg["fonte"] = "orbe"
            return True

    # ---- botões ----
    bts = ttk.Frame(root)
    bts.grid(row=3, column=0, columnspan=2, sticky="ew", **pad)

    def checar_vigem():
        """Só vale para os modos de controle virtual. Retorna True se ok."""
        if cfg["envio"] not in ("ds4", "x360") or vigem_instalado():
            return True
        import subprocess
        import webbrowser
        win = tk.Toplevel(root)
        win.title("Driver do controle virtual não encontrado")
        win.resizable(False, False)
        win.transient(root)
        ttk.Label(win, justify="left", text=(
            "Para usar o controle virtual é preciso o driver ViGEmBus "
            "(projeto oficial do Nefarius).\n\n"
            "Opção 1 — PowerShell (winget):")).pack(anchor="w", padx=10,
                                                     pady=(10, 2))
        fr = ttk.Frame(win)
        fr.pack(fill="x", padx=10)
        v_cmd = tk.StringVar(value=VIGEM_WINGET)
        ent = ttk.Entry(fr, textvariable=v_cmd, width=48, state="readonly",
                        font=("Consolas", 10))
        ent.pack(side="left")

        def copiar():
            root.clipboard_clear()
            root.clipboard_append(VIGEM_WINGET)
            escrever("Comando copiado: " + VIGEM_WINGET)
        ttk.Button(fr, text="Copiar", command=copiar).pack(side="left",
                                                           padx=4)

        def rodar_ps():
            try:
                subprocess.Popen(["powershell", "-NoExit", "-Command",
                                  VIGEM_WINGET],
                                 creationflags=getattr(
                                     subprocess, "CREATE_NEW_CONSOLE", 0))
                escrever("PowerShell aberto rodando o winget. Aceite o "
                         "pedido de administrador.")
            except Exception as e:
                escrever(f"Não consegui abrir o PowerShell: {e}")
        ttk.Button(win, text="Abrir PowerShell e instalar agora",
                   command=rodar_ps).pack(anchor="w", padx=10, pady=4)

        ttk.Label(win, text="Opção 2 — baixar o instalador no GitHub:"
                  ).pack(anchor="w", padx=10, pady=(8, 2))

        def baixar():
            webbrowser.open(VIGEM_PAGINA)
            webbrowser.open(VIGEM_DOWNLOAD)
            escrever("Abrindo o download do ViGEmBus no navegador.")
        ttk.Button(win, text="Abrir página oficial e baixar",
                   command=baixar).pack(anchor="w", padx=10)

        ttk.Label(win, foreground="gray", text=(
            "Depois de instalar, reinicie o PC se pedir e abra o "
            "programa de novo.")).pack(anchor="w", padx=10, pady=(10, 4))
        ttk.Button(win, text="Fechar", command=win.destroy).pack(
            anchor="e", padx=10, pady=(0, 10))
        return False

    def iniciar_parar():
        m = estado["monitor"]
        if m and m.is_alive():
            m.parar.set()
            return
        if not ler_form():
            return
        salvar_config(cfg)
        if not checar_vigem():
            return
        if not preparar_ocr():
            return
        estado["monitor"] = Monitor(dict(cfg), status, escrever)
        estado["monitor"].start()

    def salvar():
        if ler_form():
            salvar_config(cfg)
            escrever("Configuração salva.")

    def testar_print():
        p = filedialog.askopenfilename(
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.bmp")])
        if not p or not ler_form() or not preparar_ocr():
            return
        import numpy as np
        from PIL import Image
        img = recortar_16_9(np.asarray(Image.open(p).convert("RGB")))
        lt = Leitor(cfg["fonte"])
        escrever(f"Teste {os.path.basename(p)}: vida "
                 f"{formatar(lt.ler(img, 'vida'))} | mana "
                 f"{formatar(lt.ler(img, 'mana'))}")

    v_atraso = tk.StringVar(value="3")

    def testar_tecla(nome):
        if not ler_form() or not checar_vigem():
            return
        tecla, envio, ap = cfg[nome]["tecla"], cfg["envio"], cfg["aperto_ms"]
        try:
            atraso = max(0, int(float(v_atraso.get())))
        except ValueError:
            atraso = 3

        def trabalho():
            try:
                tec = obter_teclado(envio, ap)
                for i in range(atraso, 0, -1):
                    escrever(f"Teste {nome}: enviando '{tecla}' em {i}...")
                    time.sleep(1)
                tec.apertar(tecla)
                escrever(f"Teste {nome}: tecla '{tecla}' enviada "
                         f"({'via reWASD' if envio == 'rewasd' else 'direto'}).")
            except Exception as e:
                escrever(f"Teste {nome}: erro — {e}")
        threading.Thread(target=trabalho, daemon=True).start()

    tst = ttk.LabelFrame(root, text="Teste de tecla")
    tst.grid(row=5, column=0, columnspan=2, sticky="ew", **pad)
    ttk.Button(tst, text="Testar tecla da vida",
               command=lambda: testar_tecla("vida")).pack(side="left",
                                                          padx=4, pady=4)
    ttk.Button(tst, text="Testar tecla da mana",
               command=lambda: testar_tecla("mana")).pack(side="left",
                                                          padx=4, pady=4)
    ttk.Label(tst, text="Esperar (s):").pack(side="left", padx=(12, 2))
    ttk.Spinbox(tst, from_=0, to=10, width=4,
                textvariable=v_atraso).pack(side="left")
    ttk.Label(tst, text="dá tempo de clicar no campo do reWASD",
              foreground="gray").pack(side="left", padx=6)

    btn = ttk.Button(bts, text="▶ Iniciar", command=iniciar_parar)
    btn.pack(side="left", padx=4)
    ttk.Button(bts, text="Salvar", command=salvar).pack(side="left", padx=4)
    ttk.Button(bts, text="Testar com print...",
               command=testar_print).pack(side="left", padx=4)
    ttk.Label(bts, text="F10 pausa · F12 para",
              foreground="gray").pack(side="right", padx=4)

    def processar_fila():
        while not fila.empty():
            item = fila.get()
            if item[0] == "log":
                log.configure(state="normal")
                log.insert("end", item[1] + "\n")
                log.see("end")
                log.configure(state="disabled")
            else:
                _, vida, mana, txt = item
                if vida is not None or txt == "Ativo":
                    lbl_vida.config(text="Vida: " + formatar(vida))
                    lbl_mana.config(text="Mana: " + formatar(mana))
                fonte = vida["fonte"] if vida else ""
                lbl_estado.config(text=txt + (f" · leitura por {fonte}"
                                              if fonte else ""))
        m = estado["monitor"]
        btn.config(text="■ Parar" if m and m.is_alive() else "▶ Iniciar")
        root.after(100, processar_fila)

    def fechar():
        m = estado["monitor"]
        if m:
            m.parar.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", fechar)
    processar_fila()
    root.after(300, checar_vigem)   # avisa logo ao abrir, se o modo pedir
    root.mainloop()


def testar_cli(caminho):
    import numpy as np
    from PIL import Image
    img = np.asarray(Image.open(caminho).convert("RGB"))
    for fonte in ("numeros", "orbe"):
        lt = Leitor(fonte)
        print(f"{fonte:8} vida {formatar(lt.ler(img, 'vida'))} | "
              f"mana {formatar(lt.ler(img, 'mana'))}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--testar":
        testar_cli(sys.argv[2])
    else:
        abrir_gui()
