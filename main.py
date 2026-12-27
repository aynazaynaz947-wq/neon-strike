"""Neon Strike (Android): AR drone shooter made with Kivy."""
import os
os.environ["KIVY_ORIENTATION"] = "LandscapeLeft"   # must be set before Kivy loads
import colorsys, math, random
import json, os, socket
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.camera import Camera
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.gridlayout import GridLayout
from kivy.uix.textinput import TextInput
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.filechooser import FileChooserIconView
from kivy.core.image import Image as CoreImage
from kivy.utils import platform

#          name      damage delay mag reload aim-help
WEAPONS = [("PISTOL",    2, 0.25, 12, 1.0, 20),
           ("RIFLE",     1, 0.10, 30, 1.6, 30),
           ("SHOTGUN",   5, 0.80,  6, 2.0, 80)]

PORT = 50555


class Net:
    def __init__(self):
        self.id = random.getrandbits(32)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.bind(("", PORT))
        self.sock.setblocking(False)
        self.peers, self.seen = set(), set()

    def _raw(self, data):
        for ip in {"255.255.255.255", *self.peers}:
            try:
                self.sock.sendto(data, (ip, PORT))
            except OSError:
                pass

    def send(self, **msg):
        msg.update(sender=self.id, n=random.getrandbits(32))
        self.seen.add(msg["n"])
        data = json.dumps(msg).encode()
        for _ in range(2):          # UDP can drop packets
            self._raw(data)

    def receive(self):
        out = []
        while True:
            try:
                data, (ip, _) = self.sock.recvfrom(1024)
                msg = json.loads(data)
                if msg["sender"] == self.id:
                    continue
                self.peers.add(ip)
                if msg["n"] in self.seen:
                    continue
                self.seen.add(msg["n"])
                self._raw(data)     # relay once (hotspot owner reaches everyone)
                out.append(msg)
            except BlockingIOError:
                return out
            except (OSError, ValueError, KeyError):
                return out

SAVE = "settings.json"
DEFAULTS = {"name": "Player", "color": "RED", "hp": 100, "damage": 1.0, "fire_delay": 1.0,
            "magazine": 1.0, "reload": 1.0, "bombs": 3, "drones": 1.0, "drone_speed": 1.0,
            "crosshair": 18}
LABELS = {"name": "Name tag", "hp": "Max HP", "damage": "Damage x", "fire_delay": "Fire delay x",
          "magazine": "Magazine x", "reload": "Reload time x", "bombs": "Bombs",
          "drones": "Drone count x", "drone_speed": "Drone speed x", "crosshair": "Crosshair size"}

# name: hue range center (0..1)
COLORS = {"RED": 0.0, "GREEN": 0.36, "BLUE": 0.61, "YELLOW": 0.15}


class Game(FloatLayout):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.camera = None
        self.gyro = None
        self.playing = self.firing = False
        self.drones = []
        self.weapon = 0
        self.hud = Label(pos_hint={"center_x": .5, "top": 1}, size_hint=(1, .12), font_size="20sp")
        self.add_widget(self.hud)
        self.fire = self.button("FIRE", .82, .05, .16, .28)
        self.fire.bind(on_press=lambda *_: self.trigger(True),
                       on_release=lambda *_: self.trigger(False))
        self.button("GUN", .02, .05).bind(on_press=lambda *_: self.switch())
        self.button("RELOAD", .16, .05).bind(on_press=lambda *_: self.reload())
        self.button("BOMB", .30, .05).bind(on_press=lambda *_: self.bomb())
        self.start = self.button("START", .35, .4, .3, .2)
        self.start.bind(on_press=lambda *_: self.new_game())
        self.hud.text = "NEON STRIKE"
        self.net, self.pvp, self.timer = None, False, 0
        self.cfg = dict(DEFAULTS)
        if os.path.exists(SAVE):
            try:
                with open(SAVE) as f:
                    self.cfg.update(json.load(f))
            except (OSError, ValueError):
                pass
        self.color = self.cfg["color"]
        self.friend_names, self.aimed, self.scan = {}, None, 0
        self.tag = Label(pos_hint={"center_x": .5, "center_y": .62}, size_hint=(.5, .1),
                         font_size="26sp", bold=True)
        self.add_widget(self.tag)
        self.gear = self.button("SETTINGS", .02, .65, .2, .14)
        self.gear.bind(on_press=lambda *_: self.settings())
        self.cfg.setdefault("skins", {})
        self.textures, self.boom = {}, 0
        self.skin_button = self.button("SKINS", .78, .65, .2, .14)
        self.skin_button.bind(on_press=lambda *_: self.skins())
        self.friends = self.button("FRIENDS", .35, .65, .3, .14)
        self.friends.bind(on_press=lambda *_: self.join())
        self.pick = self.button("MY COLOR: " + self.color, .35, .22, .3, .14)
        self.pick.bind(on_press=lambda *_: self.next_color())
        Clock.schedule_interval(self.update, 1 / 30)

    def button(self, text, x, y, w=.12, h=.14):
        b = Button(text=text, pos_hint={"x": x, "y": y}, size_hint=(w, h),
                   background_color=(.1, .6, .9, .7))
        self.add_widget(b)
        return b

    def setup_hardware(self):
        try:
            self.camera = Camera(play=True, resolution=(640, 480), opacity=0)
            self.add_widget(self.camera)
        except Exception as e:
            print("camera:", e)
        try:
            from plyer import gyroscope
            gyroscope.enable()
            self.gyro = gyroscope
        except Exception as e:
            print("gyro:", e)

    def next_color(self):
        names = list(COLORS)
        self.color = names[(names.index(self.color) + 1) % len(names)]
        self.pick.text = "MY COLOR: " + self.color
        self.cfg["color"] = self.color
        self.save()

    def save(self):
        try:
            with open(SAVE, "w") as f:
                json.dump(self.cfg, f)
        except OSError:
            pass

    def settings(self):
        grid = GridLayout(cols=4, spacing=dp(4), padding=dp(4))
        boxes = {}
        for key, label in LABELS.items():
            grid.add_widget(Label(text=label))
            boxes[key] = TextInput(text=str(self.cfg[key]), multiline=False)
            grid.add_widget(boxes[key])
        ok = Button(text="SAVE")
        reset = Button(text="RESET")
        grid.add_widget(ok)
        grid.add_widget(reset)
        popup = Popup(title="Settings", content=grid, size_hint=(.95, .9))

        def apply(*_):
            for key, box in boxes.items():
                if key == "name":
                    self.cfg[key] = box.text.strip()[:12] or "Player"
                    continue
                try:
                    value = max(.1, min(1000, float(box.text)))
                except ValueError:
                    continue
                self.cfg[key] = int(value) if isinstance(DEFAULTS[key], int) else value
            self.save()
            popup.dismiss()

        def defaults(*_):
            for key, box in boxes.items():
                box.text = str(DEFAULTS[key])

        ok.bind(on_press=apply)
        reset.bind(on_press=defaults)
        popup.open()

    def skin(self, slot):
        """Texture chosen for a slot, or None."""
        path = self.cfg["skins"].get(slot)
        if not path:
            return None
        if path not in self.textures:
            try:
                self.textures[path] = CoreImage(path).texture
            except Exception:
                self.textures[path] = None
        return self.textures[path]

    def skins(self):
        box = GridLayout(cols=2, spacing=dp(6), padding=dp(6))
        popup = Popup(title="Choose what to skin", content=box, size_hint=(.9, .9))
        for slot in ("PISTOL", "RIFLE", "SHOTGUN", "BOMB", "DRONE", "BOSS"):
            b = Button(text=slot + (" *" if slot in self.cfg["skins"] else ""))
            b.bind(on_press=lambda _, slot=slot: (popup.dismiss(), self.choose(slot)))
            box.add_widget(b)
        close = Button(text="CLOSE")
        close.bind(on_press=popup.dismiss)
        box.add_widget(close)
        popup.open()

    def choose(self, slot):
        root = "/storage/emulated/0"
        root = root if os.path.isdir(root) else os.path.expanduser("~")
        layout = BoxLayout(orientation="vertical")
        chooser = FileChooserIconView(rootpath=root, path=root,
                                      filters=["*.png", "*.jpg", "*.jpeg", "*.PNG", "*.JPG", "*.JPEG"])
        row = BoxLayout(size_hint_y=.15)
        layout.add_widget(chooser)
        layout.add_widget(row)
        popup = Popup(title=f"Image for {slot}", content=layout)

        def done(action):
            if action == "USE":
                if not chooser.selection:
                    return
                self.cfg["skins"][slot] = chooser.selection[0]
            elif action == "DEFAULT":
                self.cfg["skins"].pop(slot, None)
            self.save()
            popup.dismiss()

        for action in ("USE", "DEFAULT", "CANCEL"):
            b = Button(text=action)
            b.bind(on_press=lambda _, a=action: done(a))
            row.add_widget(b)
        popup.open()

    def mag(self):
        return max(1, int(WEAPONS[self.weapon][3] * self.cfg["magazine"]))

    def join(self):
        try:
            self.net = self.net or Net()
        except OSError as e:
            self.hud.text = f"Network error: {e}"
            return
        self.new_game(pvp=True)

    def target_color(self):
        """Which player color is under the crosshair, or None."""
        tex = self.camera.texture if self.camera else None
        if not tex:
            return None
        px = tex.get_region(tex.width // 2 - 5, tex.height // 2 - 5, 10, 10).pixels
        votes = {}
        for i in range(0, len(px), 4):
            h, sat, val = colorsys.rgb_to_hsv(px[i] / 255, px[i + 1] / 255, px[i + 2] / 255)
            if sat < .5 or val < .3:
                continue
            for name, hue in COLORS.items():
                if min(abs(h - hue), 1 - abs(h - hue)) < .06:
                    votes[name] = votes.get(name, 0) + 1
        best = max(votes, key=votes.get, default=None)
        return best if best and votes[best] > 40 else None

    def network(self, dt):
        self.timer -= dt
        if self.timer <= 0:
            self.net.send(type="hello", name=self.cfg["name"], color=self.color)
            self.timer = 1
        for m in self.net.receive():
            if m.get("type") == "hello":
                self.friend_names[m.get("color")] = str(m.get("name"))[:12]
            if m.get("type") == "hit" and m.get("target") == self.color and self.playing:
                self.hp -= m["damage"]
            elif m.get("type") == "out" and self.playing:
                self.score += 1

    def new_game(self, pvp=False):
        self.hp, self.score, self.wave, self.bombs = self.cfg["hp"], 0, 0, self.cfg["bombs"]
        self.ammo = [max(1, int(w[3] * self.cfg["magazine"])) for w in WEAPONS]
        self.cooldown = self.reloading = self.beam = 0
        self.playing = True
        self.pvp = pvp
        for b in (self.start, self.friends, self.pick, self.gear, self.skin_button):
            self.remove_widget(b)
        self.drones = []
        if not pvp:
            self.next_wave()

    def next_wave(self):
        self.wave += 1
        self.bombs = min(self.cfg["bombs"], self.bombs + 1)
        boss = self.wave % 5 == 0
        self.drones = [self.drone() for _ in range(max(1, int((1 + self.wave) * self.cfg["drones"])))]
        if boss:
            self.drones.append(self.drone(True))

    def drone(self, boss=False):
        hp = 40 if boss else 2 + self.wave // 2
        return {"x": random.uniform(-.4, 1.4) * self.width,
                "y": random.uniform(.3, .8) * self.height,
                "hp": hp, "max": hp, "boss": boss, "depth": 0,
                "t": random.uniform(0, 6),
                "speed": (.04 if boss else .07 + self.wave * .006) * self.cfg["drone_speed"]}

    def radius(self, d):
        return dp(60 if d["boss"] else 25) * (.6 + d["depth"])

    def trigger(self, down):
        self.firing = down
        if down:
            self.shoot()

    def switch(self):
        self.weapon = (self.weapon + 1) % 3
        if self.playing:
            self.reloading = 0

    def reload(self):
        if self.playing and not self.reloading and self.ammo[self.weapon] < self.mag():
            self.reloading = WEAPONS[self.weapon][4] * self.cfg["reload"]

    def hit(self, d, damage):
        d["hp"] -= damage * self.cfg["damage"]
        if d["hp"] <= 0:
            self.drones.remove(d)
            self.score += 500 if d["boss"] else 100

    def shoot(self):
        if not self.playing or self.cooldown > 0 or self.reloading:
            return
        if self.ammo[self.weapon] == 0:
            return self.reload()
        _, damage, delay, _, _, help_ = WEAPONS[self.weapon]
        self.ammo[self.weapon] -= 1
        self.cooldown, self.beam = delay * self.cfg["fire_delay"], .07
        if self.pvp:
            target = self.target_color()
            if target and target != self.color:
                self.net.send(type="hit", target=target, damage=round(damage * 5 * self.cfg["damage"]))
            return
        for d in sorted(self.drones, key=lambda d: -d["depth"]):
            if math.dist((d["x"], d["y"]), self.center) <= self.radius(d) + dp(help_):
                self.hit(d, damage)
                break

    def bomb(self):
        if self.playing and self.bombs:
            self.bombs -= 1
            self.boom = .6
            for d in self.drones[:]:
                self.hit(d, 6)

    def motion(self, dt):
        try:
            wx, wy, _ = self.gyro.rotation
            k = self.width * .9 * dt   # flip the sign here if aiming feels reversed
            return wx * k, wy * k
        except Exception:
            return 0, 0

    def update(self, dt):
        self.boom = max(0, self.boom - dt)
        if self.net:
            self.network(dt)
        if self.playing:
            sx, sy = self.motion(dt)
            self.cooldown = max(0, self.cooldown - dt)
            self.beam = max(0, self.beam - dt)
            if self.reloading:
                self.reloading = max(0, self.reloading - dt)
                if not self.reloading:
                    self.ammo[self.weapon] = self.mag()
            self.scan -= dt
            if self.pvp and self.scan <= 0:
                self.scan, self.aimed = .15, self.target_color()
            aimed = self.aimed if self.pvp and self.aimed != self.color else None
            self.tag.text = self.friend_names.get(aimed, "")
            if self.firing and self.weapon == 1:
                self.shoot()
            for d in self.drones[:]:
                d["t"] += dt
                d["depth"] += d["speed"] * dt
                d["x"] += sx + math.sin(d["t"] * 2) * dp(40) * dt
                d["y"] += sy + math.cos(d["t"] * 3) * dp(30) * dt
                d["x"] = max(-self.width * .5, min(self.width * 1.5, d["x"]))
                d["y"] = max(self.height * .15, min(self.height * .95, d["y"]))
                if d["depth"] >= 1:
                    self.hp -= 40 if d["boss"] else 12
                    if d["boss"]:
                        d["depth"] = .2
                    else:
                        self.drones.remove(d)
            if self.hp <= 0:
                self.playing = self.firing = False
                self.tag.text = ""
                self.drones = []
                self.hud.text = f"GAME OVER   Score {self.score}"
                for b in (self.start, self.friends, self.pick, self.gear, self.skin_button):
                    self.add_widget(b)
                if self.pvp:
                    self.net.send(type="out")
            else:
                if not self.drones and not self.pvp:
                    self.next_wave()
                ammo = "RELOADING" if self.reloading else self.ammo[self.weapon]
                left = sum(d["x"] < 0 for d in self.drones)
                right = sum(d["x"] > self.width for d in self.drones)
                self.hud.text = (f"<{left}   HP {self.hp}  Wave {self.wave}  Score {self.score}  "
                                 f"{WEAPONS[self.weapon][0]} {ammo}  Bombs {self.bombs}   {right}>")
                if self.pvp:
                    self.hud.text = (f"{self.cfg['name']} [{self.color}]  HP {self.hp}  {WEAPONS[self.weapon][0]} {ammo}  "
                                     f"Outs {self.score}  Peers {len(self.net.peers)}")
        self.draw()

    def draw(self):
        self.canvas.before.clear()
        with self.canvas.before:
            tex = self.camera.texture if self.camera else None
            Color(1, 1, 1) if tex else Color(.05, .06, .12)
            Rectangle(texture=tex, pos=self.pos, size=self.size)
            for d in sorted(self.drones, key=lambda d: d["depth"]):
                x, y, r = d["x"], d["y"], self.radius(d)
                image = self.skin("BOSS" if d["boss"] else "DRONE")
                if image:
                    Color(1, 1, 1)
                    Rectangle(texture=image, pos=(x - r, y - r), size=(r * 2, r * 2))
                    Color(.1, 1, .4)
                    Rectangle(pos=(x - r, y + r * 1.1), size=(r * 2 * max(0, d["hp"]) / d["max"], dp(5)))
                    continue
                Color(.75, .25, 1) if d["boss"] else Color(.2, .85, 1)
                Ellipse(pos=(x - r, y - r / 2), size=(r * 2, r))
                Color(1, .2, .2)
                Ellipse(pos=(x - r / 4, y - r / 4), size=(r / 2, r / 2))
                Color(.1, 1, .4)
                Rectangle(pos=(x - r, y + r * .7), size=(r * 2 * max(0, d["hp"]) / d["max"], dp(5)))
            cx, cy = self.center
            gun = self.skin(WEAPONS[self.weapon][0]) if self.playing else None
            if gun:
                height = self.height * .42
                width = min(self.width * .4, height * gun.width / gun.height)
                Color(1, 1, 1)
                kick = dp(14) if self.beam else 0
                Rectangle(texture=gun, pos=(self.width * .52, -kick), size=(width, height))
            if self.boom > 0:
                size = self.height * (.15 + self.boom)
                image = self.skin("BOMB")
                Color(1, 1, 1) if image else Color(1, .5, .1, .7)
                shape = Rectangle if image else Ellipse
                args = {"texture": image} if image else {}
                shape(pos=(cx - size / 2, cy - size / 2), size=(size, size), **args)
            if self.playing and self.beam:
                Color(.1, 1, .8)
                Line(points=[cx, 0, cx, cy], width=dp(3))
            Color(1, 1, 1)
            Line(circle=(cx, cy, dp(self.cfg["crosshair"])), width=dp(1.5))


class NeonStrikeApp(App):
    def build(self):
        Window.clearcolor = (0, 0, 0, 1)
        self.game = Game()
        return self.game

    def on_start(self):
        try:
            from android.permissions import request_permissions, Permission
            from kivy.clock import mainthread
        except ImportError:
            self.game.setup_hardware()
            return

        @mainthread
        def done(permissions, results):
            granted = dict(zip(permissions, results))
            if granted.get(Permission.CAMERA):
                self.game.setup_hardware()

        request_permissions([Permission.CAMERA,
                             "android.permission.READ_MEDIA_IMAGES",
                             "android.permission.READ_EXTERNAL_STORAGE"], done)


NeonStrikeApp().run()
