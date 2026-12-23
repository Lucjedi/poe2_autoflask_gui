"""
PoE2 Auto-Flask (macOS / chiaki-ng) — por Lucjedi
-------------------------------------------------
Para jogar o PS5 pelo chiaki-ng no Mac. Lê os orbes de vida (vermelho) e
mana (azul) na janela do chiaki-ng e, quando ficam abaixo da % configurada,
aperta uma tecla. No chiaki-ng você mapeia essa tecla para o D-pad.

Requisitos (para rodar o .py direto):
  pip3 install mss numpy pillow pyobjc-framework-Quartz pyobjc-framework-Cocoa

Permissões do macOS (Ajustes do Sistema > Privacidade e Segurança):
  - Gravação de Tela  -> para ler a janela do chiaki-ng
  - Acessibilidade    -> para enviar as teclas

Uso:
  python3 poe2_autoflask_mac.py                 -> abre a interface
  python3 poe2_autoflask_mac.py --testar x.png  -> mede um print (debug)

Atalhos com o monitor ligado: F10 = pausar/retomar   F12 = parar
(no teclado do Mac pode ser preciso segurar fn)
"""

import json
import os
import sys
import threading
import time

APP_NOME = "PoE2AutoFlask"

# Config fica em ~/Library/Application Support/PoE2AutoFlask (o .app é
# somente leitura depois de assinado/quarentenado)
PASTA_CFG = os.path.join(os.path.expanduser("~"), "Library",
                         "Application Support", APP_NOME)
ARQ_CONFIG = os.path.join(PASTA_CFG, "autoflask_config.json")

PADRAO = {
    "janela": "chiaki",          # parte do nome do app/janela a procurar
    "intervalo_ms": 50,
    "aperto_ms": 80,
    "so_janela_ativa": True,
    "barra_titulo": "auto",      # "auto" | "sim" | "nao"
    "vida": {"ativo": True, "limite": 50, "tecla": "f13", "cooldown": 1.2},
    "mana": {"ativo": True, "limite": 30, "tecla": "f14", "cooldown": 1.2},
}

# ---- posição dos orbes (fração da imagem 16:9 do jogo; mesma do Windows) --
ORBE_TOPO = 0.8264
ORBE_BASE = 0.9785               # fundo "real" (escondido pela moldura)
ORBE_VIDA_X = 0.0794
ORBE_MANA_X = 0.9219
ORBE_LARGURA = 0.006


# ============================ LEITURA ============================

def ler_orbe(img, cx, cor):
    """Porcentagem (0-100) pelo nível do líquido do orbe."""
    h, w = img.shape[:2]
    topo, base = int(ORBE_TOPO * h), int(ORBE_BASE * h)
    x = int(cx * w)
    meia = max(3, int(ORBE_LARGURA * w / 2))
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


BARRA_TITULO_PT = 28            # altura da barra de título do macOS


def area_16_9(img, tirar_titulo, escala=1.0):
    """Recorta a imagem do jogo: tira a barra de título (se houver) e as
    faixas pretas, deixando só o retângulo 16:9 centralizado.
    escala = pixels por ponto (2 em tela Retina)."""
    h, w = img.shape[:2]
    if tirar_titulo:
        corte = int(round(BARRA_TITULO_PT * escala))
        if h - corte > w * 0.4:
            img = img[corte:]
            h -= corte
    if w / h > 16 / 9:                       # sobra nas laterais
        nw = int(h * 16 / 9)
        x0 = (w - nw) // 2
        return img[:, x0:x0 + nw]
    nh = int(w * 9 / 16)                     # sobra em cima/embaixo
    y0 = (h - nh) // 2
    return img[y0:y0 + nh]


def medir(img):
    return (ler_orbe(img, ORBE_VIDA_X, "vermelho"),
            ler_orbe(img, ORBE_MANA_X, "azul"))


# ============================ macOS ============================

def achar_janela(nome):
    """Retorna (window_id, x, y, w, h, nome_app, pid) da maior janela visível
    cujo app ou título contém `nome`. Coordenadas em pontos."""
    import Quartz
    lista = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID)
    nome = nome.lower()
    melhor = None
    for jw in lista or []:
        app = str(jw.get("kCGWindowOwnerName", "") or "")
        tit = str(jw.get("kCGWindowName", "") or "")
        if nome not in app.lower() and nome not in tit.lower():
            continue
        if jw.get("kCGWindowLayer", 0) != 0:
            continue
        b = jw.get("kCGWindowBounds", {})
        w, h = int(b.get("Width", 0)), int(b.get("Height", 0))
        if w < 300 or h < 200:
            continue
        if melhor is None or w * h > melhor[3] * melhor[4]:
            melhor = (jw.get("kCGWindowNumber"), int(b.get("X", 0)),
                      int(b.get("Y", 0)), w, h, app,
                      jw.get("kCGWindowOwnerPID"))
    return melhor


def listar_janelas():
    """[(app, titulo)] das janelas visíveis, para o botão Escolher."""
    import Quartz
    lista = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID)
    saida, vistos = [], set()
    for jw in lista or []:
        if jw.get("kCGWindowLayer", 0) != 0:
            continue
        b = jw.get("kCGWindowBounds", {})
        if int(b.get("Width", 0)) < 300 or int(b.get("Height", 0)) < 200:
            continue
        app = str(jw.get("kCGWindowOwnerName", "") or "")
        tit = str(jw.get("kCGWindowName", "") or "")
        if (app, tit) not in vistos and app:
            vistos.add((app, tit))
            saida.append((app, tit))
    return saida


def tela_cheia(janela):
    """Janela do tamanho exato de uma tela = tela cheia (sem barra)."""
    import Quartz
    _, x, y, w, h, _, _ = janela
    ok, ids, n = Quartz.CGGetActiveDisplayList(16, None, None)
    for d in ids[:n] if ids else []:
        r = Quartz.CGDisplayBounds(d)
        if (int(r.origin.x), int(r.origin.y), int(r.size.width),
                int(r.size.height)) == (x, y, w, h):
            return True
    return False


def app_ativo_pid():
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.processIdentifier() if app else None


def capturar(sct, janela):
    import numpy as np
    _, x, y, w, h, _, _ = janela
    shot = sct.grab({"left": x, "top": y, "width": w, "height": h})
    return np.asarray(shot)[..., [2, 1, 0]]   # BGRA -> RGB


# códigos de tecla do macOS (kVK_*)
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8,
    "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26,
    "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38,
    "k": 40, "n": 45, "m": 46, "space": 49, "tab": 48,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79,
    "f19": 80, "f20": 90,
    "left": 123, "right": 124, "down": 125, "up": 126,
}


class Teclado:
    def __init__(self, aperto_ms):
        import Quartz
        self.Q = Quartz
        self.aperto = aperto_ms / 1000
        self.fonte = Quartz.CGEventSourceCreate(
            Quartz.kCGEventSourceStateHIDSystemState)

    def _evento(self, code, desce):
        ev = self.Q.CGEventCreateKeyboardEvent(self.fonte, code, desce)
        self.Q.CGEventSetFlags(ev, 0)
        self.Q.CGEventPost(self.Q.kCGHIDEventTap, ev)

    def apertar(self, tecla):
        code = KEYCODES.get(tecla.lower())
        if code is None:
            raise ValueError(f"Tecla não suportada: {tecla}")
        self._evento(code, True)
        time.sleep(self.aperto)
        self._evento(code, False)


def tecla_fisica(code):
    """Estado atual de uma tecla (para os atalhos F10/F12)."""
    import Quartz
    return bool(Quartz.CGEventSourceKeyState(
        Quartz.kCGEventSourceStateHIDSystemState, code))


def acessibilidade_ok(perguntar=False):
    try:
        from ApplicationServices import (AXIsProcessTrustedWithOptions,
                                         kAXTrustedCheckOptionPrompt)
        return bool(AXIsProcessTrustedWithOptions(
            {kAXTrustedCheckOptionPrompt: bool(perguntar)}))
    except Exception:
        return True


def gravacao_tela_ok(pedir=False):
    try:
        import Quartz
        if pedir and hasattr(Quartz, "CGRequestScreenCaptureAccess"):
            return bool(Quartz.CGRequestScreenCaptureAccess())
        if hasattr(Quartz, "CGPreflightScreenCaptureAccess"):
            return bool(Quartz.CGPreflightScreenCaptureAccess())
    except Exception:
        pass
    return True


def abrir_ajuste(qual):
    import subprocess
    url = {"tela": "Privacy_ScreenCapture",
           "acess": "Privacy_Accessibility"}[qual]
    subprocess.Popen(["open", "x-apple.systempreferences:"
                      "com.apple.preference.security?" + url])


# ============================ MONITOR ============================

class Monitor(threading.Thread):
    def __init__(self, cfg, ao_status, ao_log):
        super().__init__(daemon=True)
        self.cfg, self.ao_status, self.ao_log = cfg, ao_status, ao_log
        self.parar = threading.Event()
        self.pausado = False

    def run(self):
        import mss
        cfg = self.cfg
        teclado = Teclado(cfg["aperto_ms"])
        ultimo = {"vida": 0.0, "mana": 0.0}
        antes = {109: True, 111: True}          # F10, F12 (evita disparo)
        self.ao_log("Monitor iniciado.")
        with mss.mss() as sct:
            while not self.parar.is_set():
                for code in (109, 111):
                    agora_tecla = tecla_fisica(code)
                    if agora_tecla and not antes[code]:
                        if code == 111:
                            self.ao_log("F12: parado.")
                            self.parar.set()
                        else:
                            self.pausado = not self.pausado
                            self.ao_log("PAUSADO (F10)" if self.pausado
                                        else "Retomado (F10)")
                    antes[code] = agora_tecla
                if self.parar.is_set():
                    break
                if self.pausado:
                    self.ao_status(None, None, "Pausado")
                    time.sleep(0.1)
                    continue

                janela = achar_janela(cfg["janela"])
                if not janela:
                    self.ao_status(None, None, "Janela não encontrada: "
                                   + cfg["janela"])
                    time.sleep(0.5)
                    continue
                if cfg["so_janela_ativa"] and app_ativo_pid() != janela[6]:
                    self.ao_status(None, None, "Janela fora de foco")
                    time.sleep(0.3)
                    continue

                bruta = capturar(sct, janela)
                tirar = {"sim": True, "nao": False}.get(
                    cfg["barra_titulo"], not tela_cheia(janela))
                img = area_16_9(bruta, tirar, bruta.shape[1] / janela[3])
                vida, mana = medir(img)
                self.ao_status(vida, mana, "Ativo")
                agora = time.time()
                if vida > 0:                    # 0 = morto / loading
                    for nome, pct in (("vida", vida), ("mana", mana)):
                        c = cfg[nome]
                        if c["ativo"] and pct < c["limite"] and \
                                agora - ultimo[nome] > c["cooldown"]:
                            try:
                                teclado.apertar(c["tecla"])
                                self.ao_log(f"{nome.capitalize()} {pct:.0f}%"
                                            f" -> tecla {c['tecla']}")
                            except Exception as e:
                                self.ao_log(f"Erro ao enviar tecla: {e}")
                            ultimo[nome] = agora
                time.sleep(cfg["intervalo_ms"] / 1000)
        self.ao_status(None, None, "Parado")


# ============================ CONFIG ============================

def carregar_config():
    cfg = json.loads(json.dumps(PADRAO))
    try:
        with open(ARQ_CONFIG, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(v, dict) and k in cfg:
                    cfg[k].update(v)
                else:
                    cfg[k] = v
    except (OSError, ValueError):
        pass
    return cfg


def salvar_config(cfg):
    os.makedirs(PASTA_CFG, exist_ok=True)
    with open(ARQ_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ============================ GUI ============================

def abrir_gui():
    import queue
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    cfg = carregar_config()
    fila = queue.Queue()
    estado = {"monitor": None}

    root = tk.Tk()
    root.title("PoE2 Auto-Flask (Mac) — Lucjedi")
    root.resizable(False, False)
    pad = {"padx": 6, "pady": 4}

    vivo = ttk.LabelFrame(root, text="Leitura")
    vivo.grid(row=0, column=0, columnspan=2, sticky="ew", **pad)
    lbl_vida = tk.Label(vivo, text="Vida: —", fg="#c0392b",
                        font=("Helvetica", 18, "bold"), width=14, anchor="w")
    lbl_mana = tk.Label(vivo, text="Mana: —", fg="#2e64c8",
                        font=("Helvetica", 18, "bold"), width=14, anchor="w")
    lbl_estado = tk.Label(vivo, text="Parado", fg="gray")
    lbl_vida.grid(row=0, column=0, padx=8)
    lbl_mana.grid(row=0, column=1, padx=8)
    lbl_estado.grid(row=1, column=0, columnspan=2, sticky="w", padx=8)

    teclas = ["f13", "f14", "f15", "f16", "f17", "f18", "f19", "1", "2"]
    vars_ = {}

    def painel(nome, titulo, col):
        c = cfg[nome]
        fr = ttk.LabelFrame(root, text=titulo)
        fr.grid(row=1, column=col, sticky="nsew", **pad)
        v = {"ativo": tk.BooleanVar(value=c["ativo"]),
             "limite": tk.StringVar(value=str(c["limite"])),
             "tecla": tk.StringVar(value=c["tecla"]),
             "cooldown": tk.StringVar(value=str(c["cooldown"]))}
        vars_[nome] = v
        ttk.Checkbutton(fr, text="Ativado", variable=v["ativo"]).grid(
            row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Label(fr, text="Usar abaixo de (%):").grid(row=1, column=0,
                                                       sticky="w", **pad)
        ttk.Spinbox(fr, from_=1, to=99, width=6,
                    textvariable=v["limite"]).grid(row=1, column=1, **pad)
        ttk.Label(fr, text="Tecla:").grid(row=2, column=0, sticky="w", **pad)
        ttk.Combobox(fr, values=teclas, width=6,
                     textvariable=v["tecla"]).grid(row=2, column=1, **pad)
        ttk.Label(fr, text="Cooldown (s):").grid(row=3, column=0,
                                                 sticky="w", **pad)
        ttk.Spinbox(fr, from_=0.1, to=30, increment=0.1, width=6,
                    textvariable=v["cooldown"]).grid(row=3, column=1, **pad)

    painel("vida", "Frasco de vida", 0)
    painel("mana", "Frasco de mana", 1)

    ger = ttk.LabelFrame(root, text="Geral")
    ger.grid(row=2, column=0, columnspan=2, sticky="ew", **pad)
    v_jan = tk.StringVar(value=cfg["janela"])
    v_int = tk.StringVar(value=str(cfg["intervalo_ms"]))
    v_ap = tk.StringVar(value=str(cfg["aperto_ms"]))
    v_ativa = tk.BooleanVar(value=cfg["so_janela_ativa"])
    barras = {"Automático": "auto", "Tem barra de título": "sim",
              "Sem barra (tela cheia)": "nao"}
    v_barra = tk.StringVar(value=next(k for k, x in barras.items()
                                      if x == cfg["barra_titulo"]))
    ttk.Label(ger, text="Janela (nome):").grid(row=0, column=0,
                                               sticky="w", **pad)
    fr_jan = ttk.Frame(ger)
    fr_jan.grid(row=0, column=1, columnspan=2, sticky="w", **pad)
    ttk.Entry(fr_jan, textvariable=v_jan, width=22).pack(side="left")

    def escolher_janela():
        try:
            janelas = listar_janelas()
        except Exception as e:
            messagebox.showerror("Janelas", f"Não consegui listar:\n{e}")
            return
        win = tk.Toplevel(root)
        win.title("Escolher janela")
        win.transient(root)
        ttk.Label(win, text="Selecione a janela do Remote Play / chiaki-ng."
                  "\nSe a lista vier sem títulos, libere a Gravação de Tela."
                  ).pack(anchor="w", padx=10, pady=(10, 4))
        lb = tk.Listbox(win, width=60, height=14)
        lb.pack(fill="both", expand=True, padx=10)
        for app, tit in janelas:
            lb.insert("end", f"{app} — {tit}" if tit else app)

        def ok(_=None):
            sel = lb.curselection()
            if sel:
                v_jan.set(janelas[sel[0]][0])   # usa o nome do app
            win.destroy()
        lb.bind("<Double-Button-1>", ok)
        fb = ttk.Frame(win)
        fb.pack(fill="x", padx=10, pady=10)
        ttk.Button(fb, text="Usar esta", command=ok).pack(side="right")
        ttk.Button(fb, text="Cancelar", command=win.destroy).pack(
            side="right", padx=6)
    ttk.Button(fr_jan, text="Escolher...",
               command=escolher_janela).pack(side="left", padx=4)
    ttk.Checkbutton(ger, text="Só com a janela em foco",
                    variable=v_ativa).grid(row=3, column=0, columnspan=3,
                                           sticky="w", **pad)
    ttk.Label(ger, text="Intervalo (ms):").grid(row=1, column=0,
                                                sticky="w", **pad)
    ttk.Spinbox(ger, from_=10, to=1000, increment=10, width=6,
                textvariable=v_int).grid(row=1, column=1, sticky="w", **pad)
    fr_ap = ttk.Frame(ger)
    fr_ap.grid(row=1, column=2, sticky="w", **pad)
    ttk.Label(fr_ap, text="Aperto (ms):").pack(side="left")
    ttk.Spinbox(fr_ap, from_=20, to=500, increment=10, width=5,
                textvariable=v_ap).pack(side="left")
    ttk.Label(ger, text="Barra de título:").grid(row=2, column=0,
                                                 sticky="w", **pad)
    ttk.Combobox(ger, values=list(barras), textvariable=v_barra, width=20,
                 state="readonly").grid(row=2, column=1, columnspan=2,
                                        sticky="w", **pad)

    log = tk.Text(root, height=8, width=64, state="disabled")
    log.grid(row=4, column=0, columnspan=2, **pad)

    def escrever(msg):
        fila.put(("log", f"[{time.strftime('%H:%M:%S')}] {msg}"))

    def status(vida, mana, txt):
        fila.put(("status", vida, mana, txt))

    def ler_form():
        try:
            for nome in ("vida", "mana"):
                v = vars_[nome]
                tecla = v["tecla"].get().strip().lower()
                if tecla not in KEYCODES:
                    raise ValueError(f"Tecla inválida: {tecla}")
                cfg[nome] = {
                    "ativo": v["ativo"].get(),
                    "limite": float(v["limite"].get().replace(",", ".")),
                    "tecla": tecla,
                    "cooldown": float(v["cooldown"].get().replace(",", ".")),
                }
            cfg["janela"] = v_jan.get().strip() or "chiaki"
            cfg["intervalo_ms"] = int(float(v_int.get()))
            cfg["aperto_ms"] = int(float(v_ap.get()))
            cfg["so_janela_ativa"] = v_ativa.get()
            cfg["barra_titulo"] = barras[v_barra.get()]
        except ValueError as e:
            messagebox.showerror("Erro", f"Valor inválido.\n{e}")
            return False
        return True

    def checar_permissoes():
        ok = True
        if not gravacao_tela_ok():
            gravacao_tela_ok(pedir=True)
            if messagebox.askyesno(
                    "Permissão: Gravação de Tela",
                    "O programa precisa de Gravação de Tela para ler os "
                    "orbes.\n\nAbrir os Ajustes agora? Ative o "
                    "PoE2AutoFlask, feche e abra o programa de novo."):
                abrir_ajuste("tela")
            ok = False
        if not acessibilidade_ok():
            acessibilidade_ok(perguntar=True)
            if messagebox.askyesno(
                    "Permissão: Acessibilidade",
                    "O programa precisa de Acessibilidade para apertar as "
                    "teclas.\n\nAbrir os Ajustes agora? Ative o "
                    "PoE2AutoFlask e abra o programa de novo."):
                abrir_ajuste("acess")
            ok = False
        return ok

    bts = ttk.Frame(root)
    bts.grid(row=3, column=0, columnspan=2, sticky="ew", **pad)

    def iniciar_parar():
        m = estado["monitor"]
        if m and m.is_alive():
            m.parar.set()
            return
        if not ler_form():
            return
        salvar_config(cfg)
        if not checar_permissoes():
            return
        estado["monitor"] = Monitor(dict(cfg), status, escrever)
        estado["monitor"].start()

    def salvar():
        if ler_form():
            salvar_config(cfg)
            escrever("Configuração salva.")

    def capturar_agora():
        """Salva o que o programa está vendo, com as faixas de leitura."""
        if not ler_form():
            return
        import mss
        from PIL import Image, ImageDraw
        jan = achar_janela(cfg["janela"])
        if not jan:
            escrever("Janela não encontrada: " + cfg["janela"])
            return
        with mss.mss() as sct:
            bruta = capturar(sct, jan)
        tirar = {"sim": True, "nao": False}.get(cfg["barra_titulo"],
                                                not tela_cheia(jan))
        img = area_16_9(bruta, tirar, bruta.shape[1] / jan[3])
        vida, mana = medir(img)
        im = Image.fromarray(img.copy())
        d = ImageDraw.Draw(im)
        h, w = img.shape[:2]
        for cx in (ORBE_VIDA_X, ORBE_MANA_X):
            x = int(cx * w)
            d.rectangle([x - 5, int(ORBE_TOPO * h), x + 5,
                         int(ORBE_BASE * h)], outline=(0, 255, 0), width=3)
        destino = os.path.join(os.path.expanduser("~"), "Desktop",
                               "autoflask_captura.png")
        im.save(destino)
        escrever(f"Vida {vida:.0f}% | Mana {mana:.0f}% — imagem salva em "
                 f"{destino}")

    def testar_print():
        p = filedialog.askopenfilename(
            filetypes=[("Imagens", "*.png *.jpg *.jpeg")])
        if not p:
            return
        import numpy as np
        from PIL import Image
        img = area_16_9(np.asarray(Image.open(p).convert("RGB")), False)
        vida, mana = medir(img)
        escrever(f"Teste {os.path.basename(p)}: vida {vida:.0f}% | "
                 f"mana {mana:.0f}%")

    btn = ttk.Button(bts, text="▶ Iniciar", command=iniciar_parar)
    btn.pack(side="left", padx=4)
    ttk.Button(bts, text="Salvar", command=salvar).pack(side="left", padx=4)
    ttk.Button(bts, text="Ver o que ele lê",
               command=capturar_agora).pack(side="left", padx=4)
    ttk.Button(bts, text="Testar com print...",
               command=testar_print).pack(side="left", padx=4)

    v_atraso = tk.StringVar(value="3")

    def testar_tecla(nome):
        if not ler_form():
            return
        if not acessibilidade_ok():
            checar_permissoes()
            return
        tecla, ap = cfg[nome]["tecla"], cfg["aperto_ms"]
        try:
            atraso = max(0, int(float(v_atraso.get())))
        except ValueError:
            atraso = 3

        def trabalho():
            try:
                tec = Teclado(ap)
                for i in range(atraso, 0, -1):
                    escrever(f"Teste {nome}: enviando '{tecla}' em {i}...")
                    time.sleep(1)
                tec.apertar(tecla)
                escrever(f"Teste {nome}: tecla '{tecla}' enviada.")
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
    ttk.Label(root, text="F10 pausa · F12 para (pode precisar do fn) · "
              "mapeie as teclas no chiaki-ng para o D-pad",
              foreground="gray").grid(row=6, column=0, columnspan=2,
                                      sticky="w", **pad)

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
                if vida is not None:
                    lbl_vida.config(text=f"Vida: {vida:.0f}%")
                    lbl_mana.config(text=f"Mana: {mana:.0f}%")
                lbl_estado.config(text=txt)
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
    root.after(500, checar_permissoes)
    root.mainloop()


def testar_cli(caminho, titulo=False):
    import numpy as np
    from PIL import Image
    img = area_16_9(np.asarray(Image.open(caminho).convert("RGB")), titulo)
    vida, mana = medir(img)
    print(f"{img.shape[1]}x{img.shape[0]}  vida {vida:.1f}% | "
          f"mana {mana:.1f}%")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--testar":
        testar_cli(sys.argv[2], "--titulo" in sys.argv)
    else:
        abrir_gui()
