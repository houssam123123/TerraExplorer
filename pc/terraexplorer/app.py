"""Tk UI: it publishes local command intent only; never reads/writes the serial port."""
import math
import queue
import tkinter as tk
from tkinter import ttk
from .mapping import Mapper, project

KEYS = {"w": "F", "s": "B", "a": "L", "d": "R", "up": "F", "down": "B", "left": "L", "right": "R",
      "g": "G", "h": "H", "j": "J", "i": "I"}
NAMES = {"F": "AVANT", "B": "ARRIÈRE", "L": "GAUCHE", "R": "DROITE", "G": "AVANT GAUCHE",
       "H": "AVANT DROITE", "J": "ARRIÈRE GAUCHE", "I": "ARRIÈRE DROITE"}

class App:

    def __init__(self, ui, deadman, link_halt, port, simulate, cloud_enabled):
        self.ui = ui
        self.deadman = deadman
        self.halt = link_halt
        self.sim = simulate
        self.mapper = Mapper()
        self.held = None
        self.pressed = set()
        self.connected = False
        self.root = tk.Tk()
        self.root.title("TerraExplorer | Mission locale")
        self.root.geometry("1100x740")
        self.root.minsize(750, 520)
        self.root.configure(bg="#eef2f5")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#eef2f5")
        style.configure("Panel.TFrame", background="white")
        style.configure("TLabel", background="#eef2f5", foreground="#183247")
        style.configure("Panel.TLabel", background="white", foreground="#183247")
        style.configure("Title.TLabel", font=("Segoe UI", 21, "bold"), foreground="#183247")
        style.configure("Metric.TLabel", font=("Segoe UI", 17, "bold"), background="white", foreground="#087f76")
        self.status = tk.StringVar(value=f"{port} | Connexion...")
        self.delivery = {}
        self.cloud = tk.StringVar(value="MQTT : démarrage" if cloud_enabled else "MQTT : désactivé")
        self.motion = tk.StringVar(value="ARRÊT")
        self.climate = tk.StringVar(value="Température : --     Humidité : --")
        self.scan_info = tk.StringVar(value="Aucune mesure reçue")
        self.alert = tk.StringVar(value="Aucune alerte reçue")
        self.storage = tk.StringVar(value="")
        self.mode = tk.StringVar(value="map")
        header = ttk.Frame(self.root, padding=(16, 12))
        header.pack(fill="x")
        ttk.Label(header, text="TerraExplorer", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="SIMULATION - données fictives" if simulate else "Pilotage local", foreground="#b45309" if simulate else "#087f76").pack(side="right")
        info = ttk.Frame(self.root, padding=(16, 0))
        info.pack(fill="x")
        ttk.Label(info, textvariable=self.status).pack(side="left")
        ttk.Label(info, textvariable=self.cloud).pack(side="right")
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        left = ttk.Frame(main)
        left.pack(side="left", fill="both", expand=True)
        nav = ttk.Frame(left)
        nav.pack(fill="x", pady=(0, 7))
        ttk.Radiobutton(nav, text="Carte 2D", value="map", variable=self.mode, command=self.draw).pack(side="left")
        ttk.Radiobutton(nav, text="Radar local", value="radar", variable=self.mode, command=self.draw).pack(side="left", padx=12)
        ttk.Button(nav, text="Effacer carte", command=self.reset).pack(side="right")
        self.canvas = tk.Canvas(left, bg="white", highlightthickness=1, highlightbackground="#b9c7d0")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self.draw)
        ttk.Label(left, textvariable=self.scan_info, wraplength=650).pack(fill="x", pady=5)
        right = ttk.Frame(main, style="Panel.TFrame", padding=15, width=265)
        right.pack(side="right", fill="y", padx=(12, 0))
        ttk.Label(right, text="État du rover", style="Panel.TLabel", font=("Segoe UI", 12, "bold")).pack(anchor="w")
        ttk.Label(right, textvariable=self.motion, style="Metric.TLabel").pack(anchor="w", pady=(4, 16))
        ttk.Label(right, textvariable=self.climate, style="Panel.TLabel", wraplength=245).pack(anchor="w", pady=(0, 15))
        pad = ttk.Frame(right, style="Panel.TFrame")
        pad.pack(pady=12)
        for value, label, row, col in [("F", "↑ W", 0, 1), ("L", "← A", 1, 0), ("R", "→ D", 1, 2), ("B", "↓ S", 2, 1)]:
            b = ttk.Button(pad, text=label, width=6, takefocus=False)
            b.grid(row=row, column=col, padx=2, pady=2)
            b.bind("<ButtonPress-1>", lambda e, v=value: self.start(v, ("mouse", v)))
            b.bind("<Leave>", lambda e, v=value: self.stop() if self.held == ("mouse", v) else None)
        ttk.Button(pad, text="STOP", width=6, command=self.stop, takefocus=False).grid(row=1, column=1)
        ttk.Button(right, text="Klaxon Y", command=self.deadman.request_horn, takefocus=False).pack(fill="x", pady=5)
        ttk.Label(right, text="Maintenir W/A/S/D ou les flèches. Relâcher = arrêt. Espace/Échap = STOP.", style="Panel.TLabel", wraplength=245).pack(pady=9, anchor="w")
        ttk.Separator(right).pack(fill="x", pady=8)
        ttk.Label(right, text="Dernière alerte", style="Panel.TLabel", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(right, textvariable=self.alert, style="Panel.TLabel", wraplength=245).pack(anchor="w", pady=5)
        ttk.Label(right, text="Scanner à l’arrêt : attendre deux balayages (~5-7 s) pour confirmer.", style="Panel.TLabel", wraplength=245).pack(anchor="w", pady=10)
        ttk.Label(right, textvariable=self.storage, style="Panel.TLabel", foreground="#b91c1c", wraplength=245).pack(anchor="w")
        self.root.bind("<KeyPress>", self.key_down)
        self.root.bind("<KeyRelease>", self.key_up)
        self.root.bind_all("<ButtonRelease-1>", self.mouse_up, add="+")
        self.root.bind("<FocusOut>", lambda e: self.root.after_idle(self.check_focus))
        self.root.bind("<Unmap>", lambda e: self.stop() if e.widget is self.root else None)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(30, self.pump)

    def start(self, cmd, source):
        if not self.connected:
            return
        if self.deadman.set(cmd):
            self.held = source
            self.mapper.moved()
            self.motion.set(NAMES.get(cmd, cmd))

    def stop(self, event=None):
        self.held = None
        self.deadman.set("S")
        self.motion.set("ARRÊT")

    def key_down(self, e):
        k = e.keysym.lower()
        if k in KEYS:
            if k not in self.pressed:
                self.pressed.add(k)
                self.start(KEYS[k], ("key", k))
            return "break"
        if k in ("space", "escape"):
            self.stop()
            return "break"
        if k == "y":
            if k not in self.pressed:
                self.deadman.request_horn()
                self.pressed.add(k)
            return "break"

    def key_up(self, e):
        k = e.keysym.lower()
        self.pressed.discard(k)
        if self.held == ("key", k):
            self.stop()
            return "break"

    def mouse_up(self, e):
        if self.held and self.held[0] == "mouse":
            self.stop()

    def check_focus(self):
        if self.root.focus_displayof() is None:
            self.stop()

    def reset(self):
        self.stop()
        self.mapper.clear()
        self.draw()

    def close(self):
        self.stop()
        self.halt.set()
        self.root.destroy()

    def pump(self):
        redraw = False
        for _ in range(250):
            try:
                kind, value = self.ui.get_nowait()
            except queue.Empty:
                break
            if kind == "link":
                if value["connected"] and not self.connected:
                    self.mapper.clear()
                    redraw = True
                self.connected = value["connected"]
                self.status.set("Bluetooth : "+value["state"] if not self.sim else "Simulation : "+value["state"])
                if not self.connected:
                    self.stop()
            elif kind == "scan":
                self.mapper.update(value)
                redraw = True
                t = "--" if value.temperature is None else f"{value.temperature:.1f} °C"
                h = "--" if value.humidity is None else f"{value.humidity:.1f} %"
                self.climate.set(f"Température : {t}\nHumidité : {h}")
                self.scan_info.set(f"{len(value.readings)} directions | {len(self.mapper.cells)} cellules | X {value.x:.2f} m, Y {value.y:.2f} m | Cap {value.heading:.0f}° | position estimée")
            elif kind == "delivery":
                self.delivery[value[0]] = value[1]
                self.cloud.set(" | ".join(k+": "+v for k, v in self.delivery.items()))
            elif kind == "alert":
                self.alert.set(value["state"]+" : "+value["message"])
            elif kind == "storage_error":
                self.storage.set("Stockage : "+value)
        # A frozen UI stops refreshing its lease. Reconnect clears the worker intent.
        if self.held and self.connected:
            source, key = self.held
            self.deadman.set(KEYS[key] if source == "key" else key)
        if redraw:
            self.draw()
        self.root.after(30, self.pump)

    def draw(self, event=None):
        c = self.canvas
        c.delete("all")
        w, h = max(c.winfo_width(), 10), max(c.winfo_height(), 10)
        m = self.mapper
        radar = self.mode.get() == "radar"
        if radar:
            center = (0, 1.5)
            extent = 2.7
            pose = (0, 0, 90)
        else:
            positions = [(a*m.cell_size, b*m.cell_size) for a, b in m.cells]+list(m.trail)
            if m.pose:
                positions.append(m.pose[: 2])
                if m.latest:
                    positions += [project(*m.pose, r.angle, r.distance_cm) for r in m.latest.readings if r.distance_cm is not None]
            positions = positions or [(0, 0)]
            lox, hix = min(p[0] for p in positions), max(p[0] for p in positions)
            loy, hiy = min(p[1] for p in positions), max(p[1] for p in positions)
            center = ((lox+hix)/2, (loy+hiy)/2)
            extent = max(1.25, (hix-lox)/2+.35, (hiy-loy)/2+.35)
            pose = m.pose or (0, 0, 0)
        scale = min(w, h)/(2*extent)
        cx, cy = center
        step = max(.25, math.ceil(extent/5*4)/4)
        def screen(x, y):
            return w/2+(x-cx)*scale, h/2-(y-cy)*scale
        for i in range(math.floor((cx-w/(2*scale))/step), math.ceil((cx+w/(2*scale))/step)+1):
            xx, _ = screen(i*step, 0)
            c.create_line(xx, 0, xx, h, fill="#9eb5c3" if not i else "#e7edf1")
        for i in range(math.floor((cy-h/(2*scale))/step), math.ceil((cy+h/(2*scale))/step)+1):
            _, yy = screen(0, i*step)
            c.create_line(0, yy, w, yy, fill="#9eb5c3" if not i else "#e7edf1")
        if not radar:
            for (a, b), confidence in m.cells.items():
                sx, sy = screen(a*m.cell_size, b*m.cell_size)
                r = max(2, m.cell_size*scale/2)
                c.create_rectangle(sx-r, sy-r, sx+r, sy+r, fill="#294859" if confidence > 1 else "#8ba5b3", outline="")
            if len(m.trail) > 1:
                c.create_line(*[v for p in m.trail for v in screen(*p)], fill="#2878c8", width=2)
        if m.latest:
            sx, sy = screen(*pose[: 2])
            for reading in m.latest.readings:
                if reading.distance_cm is None:
                    continue
                confirmed = reading.angle in m.confirmed
                d = m.confirmed.get(reading.angle, reading.distance_cm)
                ex, ey = screen(*project(*pose, reading.angle, d))
                color = "#0b8979" if confirmed else "#d69b32"
                c.create_line(sx, sy, ex, ey, fill=color, dash=() if confirmed else (4, 3), width=1)
                c.create_oval(ex-4, ey-4, ex+4, ey+4, fill=color, outline="")
            a = math.radians(pose[2])
            tri = [q for off in (0, 2.55, -2.55) for q in (sx+13*math.cos(a+off), sy-13*math.sin(a+off))]
            c.create_polygon(*tri, fill="#0f9d8c", outline="#075d54", width=2)
        else:
            c.create_text(w/2, h/2, text="En attente de mesures", fill="#8296a4")
        c.create_text(10, 10, anchor="nw", text=f"{'Radar local' if radar else 'Carte estimée'} | grille {step:g} m", fill="#324b5a", font=("Segoe UI", 10, "bold"))
        c.create_text(10, h-12, anchor="sw", text="Vert : confirmé | Orange : provisoire | Bleu : trajet estimé", fill="#526979")

    def run(self):
        self.root.mainloop()
