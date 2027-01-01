"""Le Chemin des Rois - interface Kivy (jalon 0.1).

Tout est dessine directement avec des instructions graphiques (canvas), a partir de la taille de l'ecran.
Les touchers sont captes au niveau de la fenetre (Window.bind) pour que les boutons reagissent toujours.
Le moteur (corridor.py) ne depend pas de Kivy.
"""
import base64
import io
import json
import math
import os
import random
import time
import traceback

from kivy.app import App
from kivy.base import ExceptionHandler, ExceptionManager
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.text import Label as CoreLabel
from kivy.core.window import Window
from kivy.graphics import (Color, Ellipse, Line, PopMatrix, PushMatrix, Rectangle, Rotate, RoundedRectangle, Scale, Translate,
                           Triangle)
from kivy.graphics.texture import Texture
from kivy.metrics import dp
from kivy.uix.widget import Widget

import campaign as K
import corridor as C
import savegame as S
import scenes as SC
import netplay as N
from assets_data import DATA
from factions_data import FACTION_DATA
from items_data import ITEMS_DATA
from sounds_data import SND
from sounds_faction_data import SND_FAC
import prefs as P

DATA.update(ITEMS_DATA)
DATA.update(FACTION_DATA)
from title_art_data import ART_DATA
DATA.update(ART_DATA)

try:
    from kivy.core.audio import SoundLoader
except Exception:
    SoundLoader = None

APP = None
_ERR = set()
ERRS = []          # dernieres erreurs (affichees dans le journal du jeu)
VIEW_W = 900.0     # largeur du couloir visible a l'ecran (unites du moteur)
LANE_DY = 16.0     # decalage vertical entre files (dp)


# ------------------------------------------------------------------ journal d'erreurs
def log_error(tag='?'):
    try:
        msg = traceback.format_exc()
        key = (tag, msg[-160:])
        if key in _ERR or len(_ERR) > 60:
            return
        _ERR.add(key)
        line = '[%s] %s | %s' % (time.strftime('%d/%m %H:%M:%S'), tag, msg.strip().splitlines()[-1][:140])
        ERRS.append(line)
        del ERRS[:-12]
        base = APP.user_data_dir if APP else '.'
        with open(os.path.join(base, 'crash.log'), 'a') as f:
            f.write('[%s] %s\n%s\n' % (time.strftime('%d/%m %H:%M:%S'), tag, msg))
        if APP:
            APP.last_error = line
    except Exception:
        pass


class _Handler(ExceptionHandler):
    def handle_exception(self, inst):
        log_error('kivy')
        return ExceptionManager.PASS


# ------------------------------------------------------------------ textures et textes
_T = {}
_missing = set()


def blank_tex():
    t = Texture.create(size=(2, 2), colorfmt='rgba')
    t.blit_buffer(b'\x00' * 16, colorfmt='rgba', bufferfmt='ubyte')
    return t


def tex(name):
    t = _T.get(name)
    if t is None:
        try:
            t = CoreImage(io.BytesIO(base64.b64decode(DATA[name])), ext='png').texture
            t.mag_filter = 'linear'
            t.min_filter = 'linear'
        except Exception:
            if name not in _missing:
                _missing.add(name)
                log_error('texture ' + name)
            t = blank_tex()
        _T[name] = t
    return t


def hflip_coords(t):
    """Coordonnees de texture en miroir horizontal, valables quelle que soit l'orientation native de la texture."""
    c = t.tex_coords
    return (c[2], c[3], c[0], c[1], c[6], c[7], c[4], c[5])


_TXT = {}
_MIRROR = [False]            # vrai pendant le dessin du terrain inversé (invité en réseau) : les textes sont alors retournés une 2e fois


def ctext(s, fs, col=(1, 1, 1, 1), bold=True, wrap=None, halign='center'):
    """Texture de texte avec contour (mise en cache)."""
    key = (s, round(fs, 1), col, bold, int(wrap) if wrap else 0, halign)
    t = _TXT.get(key)
    if t is None:
        kw = dict(text=s, font_size=fs, bold=bold, color=col, outline_width=max(1, int(dp(1))),
                  outline_color=(0, 0, 0, 1))
        if wrap:
            kw['text_size'] = (wrap, None)
            kw['halign'] = halign
        cl = CoreLabel(**kw)
        cl.refresh()
        t = cl.texture
        if len(_TXT) > 500:
            _TXT.clear()
        _TXT[key] = t
    return t


def text(s, x, y, fs, col=(1, 1, 1, 1), anchor='c', bold=True, wrap=None, halign='center', alpha=1.0):
    """Dessine un texte centre sur (x, y) ; anchor : 'c' centre, 'l' bord gauche en x, 'r' bord droit en x."""
    t = ctext(s, fs, col, bold, wrap, halign)
    w, h = t.size
    px = x - w / 2 if anchor == 'c' else (x if anchor == 'l' else x - w)
    Color(1, 1, 1, alpha)
    if _MIRROR[0]:
        Rectangle(texture=t, pos=(px, y - h / 2), size=(w, h), tex_coords=hflip_coords(t))
    else:
        Rectangle(texture=t, pos=(px, y - h / 2), size=(w, h))
    return w, h


def pic(name, x, y, w, h, flip=False, col=(1, 1, 1, 1)):
    t = tex(name)
    Color(*col)
    if flip:
        Rectangle(texture=t, pos=(x, y), size=(w, h), tex_coords=hflip_coords(t))
    else:
        Rectangle(texture=t, pos=(x, y), size=(w, h))


def rrect(x, y, w, h, col, r=None):
    Color(*col)
    RoundedRectangle(pos=(x, y), size=(w, h), radius=[r if r is not None else dp(8)])


GOLD = (1.0, 0.86, 0.45)


def shade(c, f, a=None):
    """Éclaircit (f > 1) ou assombrit (f < 1) une couleur ; a remplace l'opacité."""
    return (min(1.0, c[0] * f), min(1.0, c[1] * f), min(1.0, c[2] * f), (c[3] if len(c) > 3 else 1.0) if a is None else a)


def icon(kind, cx, cy, s, col=(1, 0.9, 0.6, 1)):
    """Petites icônes vectorielles pour les menus (centrées en cx, cy ; s = taille)."""
    Color(*col)
    if kind == 'crown':
        Rectangle(pos=(cx - s * 0.42, cy - s * 0.34), size=(s * 0.84, s * 0.2))
        for dx in (-0.3, 0.0, 0.3):
            Triangle(points=[cx + s * (dx - 0.14), cy - s * 0.14, cx + s * (dx + 0.14), cy - s * 0.14, cx + s * dx, cy + s * 0.34])
    elif kind == 'swords':
        for sg in (-1, 1):
            Line(points=[cx - sg * s * 0.4, cy - s * 0.4, cx + sg * s * 0.34, cy + s * 0.4], width=max(1.2, s * 0.09))
            Line(points=[cx - sg * s * 0.1, cy - s * 0.18, cx - sg * s * 0.34, cy - s * 0.06], width=max(1.2, s * 0.08))
    elif kind == 'book':
        for sg in (-1, 1):
            RoundedRectangle(pos=(cx + (0 if sg > 0 else -s * 0.44) + sg * s * 0.02, cy - s * 0.32), size=(s * 0.42, s * 0.64), radius=[s * 0.06])
        Color(0, 0, 0, 0.45)
        Rectangle(pos=(cx - s * 0.015, cy - s * 0.32), size=(s * 0.03, s * 0.64))
    elif kind == 'folder':
        RoundedRectangle(pos=(cx - s * 0.44, cy - s * 0.3), size=(s * 0.88, s * 0.56), radius=[s * 0.07])
        Rectangle(pos=(cx - s * 0.44, cy + s * 0.2), size=(s * 0.34, s * 0.14))
    elif kind == 'gear':
        for k in range(8):
            a = k * math.pi / 4
            Ellipse(pos=(cx + math.cos(a) * s * 0.34 - s * 0.09, cy + math.sin(a) * s * 0.34 - s * 0.09), size=(s * 0.18, s * 0.18))
        Line(circle=(cx, cy, s * 0.22), width=max(1.5, s * 0.12))
    elif kind == 'back':
        Line(points=[cx + s * 0.18, cy + s * 0.34, cx - s * 0.18, cy, cx + s * 0.18, cy - s * 0.34], width=max(1.5, s * 0.12))
    elif kind == 'play':
        Triangle(points=[cx - s * 0.22, cy - s * 0.34, cx - s * 0.22, cy + s * 0.34, cx + s * 0.38, cy])
    elif kind == 'phone':
        Line(rounded_rectangle=(cx - s * 0.2, cy - s * 0.4, s * 0.4, s * 0.8, s * 0.07), width=max(1.2, s * 0.07))
        Ellipse(pos=(cx - s * 0.04, cy - s * 0.33), size=(s * 0.08, s * 0.08))
    elif kind == 'wifi':
        for k in (1, 2, 3):
            Line(ellipse=(cx - s * 0.14 * k, cy - s * 0.3 - s * 0.14 * k + s * 0.1, s * 0.28 * k, s * 0.28 * k, -45, 45), width=max(1.2, s * 0.07))
        Ellipse(pos=(cx - s * 0.05, cy - s * 0.3), size=(s * 0.1, s * 0.1))
    elif kind == 'trash':
        Rectangle(pos=(cx - s * 0.26, cy - s * 0.34), size=(s * 0.52, s * 0.56))
        Rectangle(pos=(cx - s * 0.34, cy + s * 0.24), size=(s * 0.68, s * 0.08))
        Rectangle(pos=(cx - s * 0.12, cy + s * 0.32), size=(s * 0.24, s * 0.08))
    elif kind == 'plus':
        Rectangle(pos=(cx - s * 0.36, cy - s * 0.06), size=(s * 0.72, s * 0.12))
        Rectangle(pos=(cx - s * 0.06, cy - s * 0.36), size=(s * 0.12, s * 0.72))
    elif kind == 'music':
        Ellipse(pos=(cx - s * 0.36, cy - s * 0.38), size=(s * 0.34, s * 0.26))
        Rectangle(pos=(cx - s * 0.06, cy - s * 0.26), size=(s * 0.09, s * 0.66))
        Triangle(points=[cx + s * 0.03, cy + s * 0.4, cx + s * 0.38, cy + s * 0.18, cx + s * 0.03, cy + s * 0.14])
    elif kind == 'speaker':
        Rectangle(pos=(cx - s * 0.4, cy - s * 0.14), size=(s * 0.2, s * 0.28))
        Triangle(points=[cx - s * 0.2, cy - s * 0.14, cx - s * 0.2, cy + s * 0.14, cx + s * 0.06, cy + s * 0.38])
        Triangle(points=[cx - s * 0.2, cy - s * 0.14, cx + s * 0.06, cy - s * 0.38, cx + s * 0.06, cy + s * 0.38])
        Line(ellipse=(cx - s * 0.1, cy - s * 0.22, s * 0.44, s * 0.44, 30, 150), width=max(1.2, s * 0.07))
    elif kind == 'help':
        text('?', cx, cy, s * 0.95, col)
    elif kind == 'log':
        Line(rounded_rectangle=(cx - s * 0.3, cy - s * 0.4, s * 0.6, s * 0.8, s * 0.06), width=max(1.2, s * 0.07))
        for k in (-0.2, 0.0, 0.2):
            Rectangle(pos=(cx - s * 0.18, cy + s * k - s * 0.03), size=(s * 0.36, s * 0.06))


def bar(x, y, w, h, frac, col, bg=(0, 0, 0, 0.6)):
    Color(*bg)
    Rectangle(pos=(x, y), size=(w, h))
    frac = max(0.0, min(1.0, frac))
    if frac > 0:
        Color(*col)
        Rectangle(pos=(x, y), size=(w * frac, h))


# ------------------------------------------------------------------ sons
class Snd:
    def __init__(self, folder):
        self.dir = folder
        self.sound, self.music_on = True, True
        self.music_gain, self.sfx_gain, self.cur_vol = 0.7, 0.8, 0.45
        self.cache, self.last = {}, {}
        self.cur, self.cur_name = None, None
        try:
            os.makedirs(folder, exist_ok=True)
            for k, v in SND.items():
                p = os.path.join(folder, k + '.ogg')
                data = base64.b64decode(v)
                if not os.path.exists(p) or os.path.getsize(p) != len(data):
                    with open(p, 'wb') as f:
                        f.write(data)
        except Exception:
            log_error('sons')

    def get(self, name):
        if SoundLoader is None:
            return None
        s = self.cache.get(name)
        if s is None:
            try:
                s = SoundLoader.load(os.path.join(self.dir, name + '.ogg'))
            except Exception:
                s = None
            self.cache[name] = s
        return s

    def play(self, name, vol=0.7):
        if not self.sound:
            return
        now = time.time()
        if now - self.last.get(name, 0) < 0.09:
            return
        self.last[name] = now
        try:
            s = self.get(name)
            if s:
                s.volume = min(1.0, vol * self.sfx_gain * 1.25)
                s.play()
        except Exception:
            log_error('play ' + name)

    def music(self, name, vol=0.45):
        try:
            if self.cur_name == name and self.cur and self.cur.state == 'play':
                return
            self.stop_music()
            self.cur_name = name
            if not self.music_on:
                return
            s = self.get(name)
            if s:
                s.loop = True
                self.cur_vol = vol
                s.volume = vol * self.music_gain
                s.play()
                self.cur = s
        except Exception:
            log_error('musique ' + name)

    def set_gains(self, music, sfx):
        """Volumes réglés par le joueur (0 à 1) ; appliqués tout de suite à la musique en cours."""
        self.music_gain, self.sfx_gain = music, sfx
        try:
            if self.cur:
                self.cur.volume = self.cur_vol * music
        except Exception:
            pass

    def stop_music(self):
        try:
            if self.cur:
                self.cur.stop()
        except Exception:
            pass
        self.cur, self.cur_name = None, None

    def toggle(self):
        on = not (self.sound or self.music_on)
        self.sound = self.music_on = on
        if on:
            self.cur_name = None
        else:
            self.stop_music()


# ------------------------------------------------------------------ vue principale
STANCE_ICON = {'hold': 'i_stop', 'advance': 'i_amove', 'retreat': 'i_home', 'follow': 'i_pop'}
PROJ = {'kingdom': 'arrow', 'horde': 'proj_bolt', 'nightelf': 'proj_orb', 'undead': 'proj_bolt'}
RING_COL = {'hit': (1.0, 0.55, 0.25), 'buff': (1.0, 0.9, 0.3), 'heal': (0.4, 1.0, 0.5)}
SND.update(SND_FAC)           # musiques et effets propres à chaque peuple
SFX_BY_FACTION = ('sfx_hit', 'sfx_arrow', 'sfx_ability', 'sfx_death')
DIFF_NAMES = ('Facile', 'Normal', 'Difficile')
SPARK = {'kingdom': (0.72, 0.88, 1.0), 'horde': (1.0, 0.62, 0.28), 'nightelf': (0.82, 0.62, 1.0),
         'undead': (0.55, 1.0, 0.62), 'neutral': (1.0, 0.85, 0.4), 'spell': (1.0, 1.0, 0.65)}
CREST = {'kingdom': 'ab_k', 'horde': 'ab_h', 'nightelf': 'ab_n', 'undead': 'ab_u'}


class GameView(Widget):
    def __init__(self, app, **kw):
        super().__init__(**kw)
        self.app = app
        self.state = 'menu'
        self.diff = 1
        self.g = None
        self.hit = []
        self.roles = {}
        self.stick = None
        self.move = 0.0
        self.my = 0.0
        self.atk = False
        self.hold = None
        self.fxs = []
        self.cam = 0.0
        self.t = 0.0
        self.end_t = 0.0
        self.game_t = 0.0
        self.dbg = 'aucun toucher reçu'
        self.tpos = {}
        self.kb = {}
        self.shake = 0.0
        self.fx_full = True
        self.prefs = getattr(self.app, 'prefs', None)
        if self.prefs is None:
            self.prefs = P.Prefs(os.path.join(getattr(self.app, 'user_data_dir', '.'), 'reglages.json'))
            self.app.prefs = self.prefs
        self.apply_prefs()
        self.mission = None
        self.dlg = []
        self.dlg_i = 0
        self.after_dlg = 'game'
        self.brief_id = '1.1'
        self.store = S.SaveStore(os.path.join(self.app.user_data_dir, 'saves'))
        self.slot = None          # emplacement de la campagne en cours (0 a 2)
        self.camp = None          # sa sauvegarde (difficulté, missions accomplies)
        self.confirm = None       # demande de confirmation en cours
        Window.bind(on_touch_down=self.t_down, on_touch_move=self.t_move, on_touch_up=self.t_up,
                    on_keyboard=self.on_key)
        Clock.schedule_interval(self.frame, 1 / 30.)
        self.app.snd.music('music_menu', 0.4)

    # -------------------------------------------------------------- campagne : sauvegardes
    def enter_campaign(self, slot):
        self.slot = slot
        self.camp = self.store.load(slot)
        self.card_t0 = self.t
        self.state = ('recap' if self.camp['done'] else 'campaign') if self.camp else 'menu'
        if self.state == 'recap':
            self.app.snd.music('music_story', 0.4)

    def new_campaign(self, slot):
        self.camp = self.store.new(slot, self.new_diff)
        self.slot = slot
        self.state = 'campaign'

    # -------------------------------------------------------------- partie
    def start_mission(self, mid):
        self.mission = K.Mission(mid, self.camp['diff'] if self.camp else 0)
        self.g = self.mission.create_game()
        self.roles, self.stick, self.move, self.atk, self.hold = {}, None, 0.0, False, None
        self.fxs = []
        self.kb = {}
        self.shake = 0.0
        self.end_t = 0.0
        self.game_t = 0.0
        self.me = 0
        self.cam = self.g.heroes[0].x - VIEW_W * 0.3
        self.state = 'game'
        self.app.snd.music(self.battle_music(), 0.4)

    # -------------------------------------------------------------- scénettes
    def start_scene(self, name, intro=None):
        """intro : None pour une scène de fin de mission ; sinon la liste des dialogues à afficher après une scène d'ouverture."""
        self.roles, self.stick, self.move, self.atk, self.hold = {}, None, 0.0, False, None
        if intro is not None:                      # le terrain sera rétabli à l'identique à la fin de la scène
            h = self.g.heroes[0]
            self.scene_intro = dict(lines=intro, units=list(self.g.units), mobs=list(self.g.mobs), hx=h.x, face=h.face, villages=[], marks=[])
        else:
            self.scene_intro = None
        self.scene = SC.SceneRunner(SC.SCENES[name], self.g, VIEW_W, self.cam)
        self.state = 'scene'

    def update_scene(self, dt):
        r = self.scene
        r.update(dt)
        if r.music:
            self.app.snd.music(r.music, 0.4)
            r.music = None
        for n, v in r.take_snd():
            self.app.snd.play(n, v)
        for f in r.take_fx():
            self.on_fx(f)
        self.shake = max(self.shake, 0.72 * r.shake)
        self.cam = r.cam
        for f in self.fxs:
            f['age'] += dt
        self.fxs = [f for f in self.fxs if f['age'] < f['dur']][-220:]
        self.shake = max(0.0, self.shake - dt)
        say = r.take_say()
        if say:
            self.dlg, self.dlg_i, self.dlg_t0, self.after_dlg = [say], 0, self.t, 'scene'
            self.state = 'dialog'
        elif r.done:
            self.end_scene()

    def skip_scene(self):
        if self.scene:
            self.scene.skip()
        self.dlg = []
        self.end_scene()

    def end_scene(self):
        self.scene = None
        self.shake = 0.0
        si, self.scene_intro = self.scene_intro, None
        if si is None:
            self.finish_mission()
            return
        g = self.g                                   # fin d'une scène d'ouverture : le terrain redevient celui de la mission
        g.units, g.mobs = si['units'], si['mobs']
        h = g.heroes[0]
        h.x, h.face, h.dead, h.moving = si['hx'], si['face'], False, False
        self.cam = h.x - VIEW_W * 0.3
        self.fxs = []
        self.fade_in = 1.0
        self.app.snd.music(self.battle_music(), 0.4)
        if si['lines']:
            self.open_dialog(si['lines'])
        else:
            self.state = 'game'

    def open_dialog(self, lines):
        self.dlg = list(lines)
        self.dlg_i = 0
        self.dlg_t0 = self.t
        self.after_dlg = 'mend' if (self.mission and self.mission.finished) else 'game'
        self.roles, self.stick, self.move, self.atk = {}, None, 0.0, False
        self.state = 'dialog'

    def finish_mission(self):
        m = self.mission
        if m and m.won:
            try:
                self.camp = self.store.mark_done(self.slot, m.mid) or self.camp
            except Exception:
                log_error('sauvegarde')
        self.card_t0 = self.t
        self.state = 'actend' if (m and m.won and K.last_of_act(m.mid)) else 'mend'
        if self.state == 'actend':
            self.app.snd.music('music_fin' if not K.next_id(m.mid) else 'music_story', 0.4)
        self.app.snd.play('sfx_win' if (m and m.won) else 'sfx_lose', 0.9)

    def start(self):
        self.mission = None
        enemy = random.choice([f for f in C.FACTION_ORDER if f != self.sel_fac])
        self.g = C.Game(self.sel_fac, enemy, diff=self.diff, hero0=self.sel_hero)
        self.g.set_stance(0, 'follow')
        self.begin_game(0)

    def begin_game(self, me):
        """Remet à zéro l'interface de jeu ; me = camp du joueur sur ce téléphone."""
        self.me = me
        self.roles, self.stick, self.move, self.atk, self.hold = {}, None, 0.0, False, None
        self.obj_key = None
        self.fxs = []
        self.kb = {}
        self.shake = 0.0
        self.end_t = 0.0
        self.game_t = 0.0
        self.cam = self.g.heroes[me].x - VIEW_W * 0.3
        self.state = 'game'
        self.app.snd.music(self.battle_music(), 0.4)

    # -------------------------------------------------------------- partie à deux téléphones
    def act(self, cmd, *args):
        """Action du joueur sur son camp : exécutée ici (solo ou hôte), ou envoyée à l'hôte (invité)."""
        g = self.g
        if self.net and self.net.role == 'guest':
            self.net.send_cmd(cmd, args)
            return True
        fn = dict(q=g.queue_unit, b=g.buy, u=g.use_item, s=g.set_stance, l=g.learn, c=g.cast)[cmd]
        return fn(self.me, *args)

    def mp_close(self):
        for o in (self.net, getattr(self, 'mp_listener', None), getattr(self, 'mp_beacon', None),
                  getattr(self, 'mp_finder', None), getattr(self, 'mp_conn', None)):
            try:
                if o:
                    o.close()
            except Exception:
                pass
        self.net = self.mp_listener = self.mp_beacon = self.mp_finder = self.mp_conn = None
        self.mp_role = None

    def mp_picked(self):
        """Le joueur a choisi son peuple et son héros : l'hôte ouvre la partie, l'invité cherche une partie."""
        self.mp_msg = ''
        try:
            if self.mp_role == 'host':
                self.mp_listener = N.Listener(N.PORT)
                self.mp_beacon = N.Beacon('Chemin des Rois', N.PORT)
                self.mp_ips = N.local_ips()
                self.state = 'mphost'
            else:
                self.mp_finder = N.Finder(N.PORT)
                self.state = 'mpjoin'
        except OSError as e:
            self.mp_close()
            self.mp_msg = 'Réseau indisponible : %s' % (e.strerror or e)
            self.state = 'mp'

    def mp_connect(self, ip):
        self.mp_ip = ip
        if self.mp_conn:
            self.mp_conn.close()
        self.mp_conn = N.Connector(ip, N.PORT)
        self.mp_msg = ''
        self.state = 'mpconn'

    def mp_tick(self, dt):
        """Préparation de la partie (attente, connexion, accueil) et surveillance de la liaison en jeu."""
        try:
            st = self.state
            if st == 'mphost':
                self.mp_beacon.tick(dt)
                link = self.mp_listener.accept()
                if link:
                    self.net = N.Session('host', link)
                if self.net:
                    self.net.pump(dt)
                    if self.net.peer is not None:
                        self.mp_host_start()
                    elif self.net.lost:
                        self.net = None
            elif st == 'mpjoin' and self.mp_finder:
                self.mp_finder.tick()
            elif st == 'mpconn':
                if self.net is None:
                    link = self.mp_conn.poll()
                    if link:
                        self.net = N.Session('guest', link)
                        self.net.hello((self.sel_fac, self.sel_hero), 'Invité')
                    elif self.mp_conn.err:
                        self.mp_msg = 'Connexion impossible : %s' % self.mp_conn.err
                        self.mp_conn.close()
                        self.mp_conn = None
                        self.state = 'mpjoin'
                else:
                    self.net.pump(dt)
                    if self.net.reply is not None and not self.net.reply.get('ok'):
                        self.mp_msg = self.net.reply.get('msg') or 'Partie refusée'
                        self.net.close(False)
                        self.net = None
                        self.state = 'mpjoin'
                    elif self.net.snap is not None:
                        self.guest_start()
                    elif self.net.lost:
                        self.mp_msg = self.net.lost
                        self.net = None
                        self.state = 'mpjoin'
            elif self.net and self.state == 'end':
                self.net.pump(dt)
                if self.net.role == 'host' and self.net.rematch_me and self.net.rematch_peer and not self.net.link.closed:
                    self.mp_rematch_host()
                elif self.net.role == 'guest' and self.net.go and self.net.snap is not None:
                    self.guest_receive()
                    self.net.reset_rematch()
                    self.begin_game(1)
            elif self.net and self.state in ('game', 'shop', 'pause', 'confirm'):
                if self.net.role == 'host':
                    self.net.pump(dt)
                if self.net.lost and self.state != 'end':
                    self.notice = self.net.lost
                    self.net.close(False)
                    self.net = None
                    self.g = None
                    self.state = 'mpend'
        except Exception:
            log_error('mp_tick')

    def mp_host_start(self):
        peer = self.net.peer
        try:
            fac, hero = peer['pick']
            if peer.get('v') != N.PROTO or peer.get('ver') != C.VERSION:
                raise ValueError("versions différentes du jeu (%s / %s)" % (C.VERSION, peer.get('ver')))
            self.g = C.Game(self.sel_fac, fac, diff=1, hero0=self.sel_hero, hero1=int(hero), pvp=True)
        except Exception as e:
            self.net.accept_peer(False, 'Partie refusée : %s' % e)
            self.net.peer = None
            return
        self.mission = None
        self.g.set_stance(0, 'follow')
        self.g.set_stance(1, 'follow')
        self.net.accept_peer(True)
        for o in (self.mp_listener, self.mp_beacon):
            o.close()
        self.mp_listener = self.mp_beacon = None
        self.mp_role = None
        self.net.send_state(self.g, 1.0)
        self.begin_game(0)

    def mp_rematch_host(self):
        """Hôte : les deux joueurs ont demandé la revanche. Nouvelle partie, mêmes peuples et mêmes héros."""
        try:
            fac, hero = self.net.peer['pick']
            self.g = C.Game(self.sel_fac, fac, diff=1, hero0=self.sel_hero, hero1=int(hero), pvp=True)
        except Exception:
            log_error('revanche')
            return
        self.g.set_stance(0, 'follow')
        self.g.set_stance(1, 'follow')
        self.net.start_rematch()
        self.net.pending_fx = []
        self.net.send_state(self.g, 1.0)
        self.begin_game(0)

    def host_inputs(self):
        """Hôte : applique les commandes et le déplacement reçus de l'invité à son camp (le 1)."""
        net = self.net
        for cmd, args in net.cmds:
            N.apply_command(self.g, 1, cmd, args)
        net.cmds = []
        mv, at, my = net.inp
        self.g.set_input(1, mv, at, my)

    def guest_start(self):
        self.guest_receive()
        if self.g is None:
            return
        self.mission = None
        self.mp_conn = None
        self.mp_role = None
        self.begin_game(1)

    def guest_receive(self):
        net = self.net
        if net.snap is None:
            return
        blob, net.snap = net.snap, None
        try:
            g, fx = N.decode_state(blob)
        except Exception:
            log_error('etat reseau')
            return
        self.g = g
        net.winner = g.winner
        for f in fx:
            self.on_fx(f)

    def guest_step(self, dt):
        """Invité : applique le dernier état de l'hôte, puis prolonge la simulation entre deux états."""
        net = self.net
        net.pump(dt)
        self.guest_receive()
        g = self.g
        g.set_input(self.me, self.move, self.atk, self.my)
        g.update(dt)
        g.pop_fx()                       # les effets de cette prolongation sont ignorés : ceux de l'hôte font foi
        g.winner = net.winner
        net.send_input(self.move, self.atk, self.my, dt)

    def apply_prefs(self):
        self.fx_full = self.prefs.d['fx_full']
        try:
            self.app.snd.set_gains(self.prefs.music_gain, self.prefs.sfx_gain)
        except Exception:
            pass

    @property
    def dlg_wps(self):
        return self.prefs.dialog_wps

    def battle_music(self):
        fac = self.g.facs[self.me] if self.g else None
        name = 'music_battle_%s' % fac
        return name if name in SND else 'music_battle'

    def to_menu(self):
        self.scene = None
        self.mp_close()
        self.state = 'campaign' if self.mission else 'menu'
        self.g = None
        self.roles, self.stick, self.move, self.atk, self.hold = {}, None, 0.0, False, None
        self.app.snd.music('music_menu', 0.4)

    # -------------------------------------------------------------- boucle
    def frame(self, dt):
        try:
            dt = min(dt, 0.1)
            self.t += dt
            if self.net or self.mp_role:
                self.mp_tick(dt)
            if self.g and (self.state == 'game' or (self.net and self.state in ('shop', 'pause', 'confirm'))):
                self.update_game(dt)
            elif self.state == 'scene' and self.scene and self.g:
                self.update_scene(dt)
            self.draw()
        except Exception:
            log_error('frame')

    def update_game(self, dt):
        g = self.g
        self.game_t += dt
        W = Window.width
        # appui long sur une carte : cinq unites d'un coup
        if self.hold:
            uid, kind, t0, done = self.hold
            if not done and self.t - t0 > 0.45:
                self.act('q', kind, 4)
                self.hold = (uid, kind, t0, True)
        if self.stick is None:
            self.my = 0.0
        if self.net and self.net.role == 'guest':
            self.guest_step(dt)
            g = self.g
        else:
            if self.net:
                self.host_inputs()
            g.set_input(self.me, self.move, self.atk, self.my)
            g.update(dt)
            fx = g.pop_fx()
            for f in fx:
                self.on_fx(f)
            if self.net:
                self.net.pending_fx += fx
                self.net.send_state(g, dt)
        h = g.heroes[self.me]
        target = h.x - VIEW_W / 2 + h.face * VIEW_W * 0.08
        target = max(-60.0, min(C.LENGTH - VIEW_W + 60.0, target))
        self.cam += (target - self.cam) * min(1.0, dt * 5.0)
        for f in self.fxs:
            f['age'] += dt
        self.fxs = [f for f in self.fxs if f['age'] < f['dur']][-220:]
        for u in list(self.kb):
            self.kb[u][2] += dt
            if self.kb[u][2] > 0.2:
                del self.kb[u]
        self.shake = max(0.0, self.shake - dt)
        if self.mission:
            lines = self.mission.update(g, dt)
            if self.mission.pending_scene:
                name, self.mission.pending_scene = self.mission.pending_scene, None
                self.start_scene(name, intro=lines)                          # scène d'ouverture, puis les consignes
            elif lines and self.mission.finished and self.mission.won and self.mission.d.get('scene'):
                self.start_scene(self.mission.d['scene'])                 # scénette de fin de mission
            elif lines:
                self.open_dialog(lines)
                if self.mission.finished and not self.mission.won:
                    self.after_dlg = 'mend'
            elif self.mission.finished:
                self.end_t += dt
                if self.end_t > 1.2:
                    self.finish_mission()
            return
        if g.winner is not None:
            self.end_t += dt
            if self.end_t > 1.6:
                self.state = 'end'
                self.roles, self.stick, self.move, self.atk = {}, None, 0.0, False
                self.app.snd.play('sfx_win' if g.winner == self.me else 'sfx_lose', 0.9)

    def on_fx(self, f):
        k = f[0]
        g = self.g
        if k == 'snd':
            name = f[1]
            if len(f) > 2 and name in SFX_BY_FACTION and '%s_%s' % (name, f[2]) in SND:
                name = '%s_%s' % (name, f[2])                # effet propre au peuple qui agit
            self.app.snd.play(name, 0.5)
        elif k == 'proj':
            _, x0, x1, team, kind = f
            name = 'proj_rock' if kind == 'heavy' and g.facs[team] == 'kingdom' else PROJ.get(g.facs[team], 'arrow')
            self.fxs.append(dict(k='proj', x0=x0, x1=x1, team=team, tex=name, age=0.0,
                                 dur=max(0.12, abs(x1 - x0) / 650.0)))
        elif k == 'hit':
            _, tx, ty, uid, ateam, akind, dealt, ax = f
            spell = akind == 'spell'
            dist = abs(tx - ax)
            melee = dist <= 60 or spell
            big = akind in ('heavy', 'hero', 'spell', 'brute') or dealt >= 40
            fac = 'neutral' if ateam == 2 else g.facs[ateam]
            if spell:
                fac = 'spell'
            delay = 0.0 if melee else max(0.12, dist / 650.0)
            self.fxs.append(dict(k='hit', x=tx, y=ty, fac=fac, big=big, seed=(abs(uid) * 0.7) % 6.28, age=0.0,
                                 delay=delay, dur=delay + 0.24))
            if uid > 0 and (melee or big):
                self.kb[uid] = [(1 if tx >= ax else -1), dp(10) if big else dp(5.5), 0.0]
            hero_ids = (g.heroes[0].uid, g.heroes[1].uid)
            if (self.fx_full and uid > 0 and dealt >= 8 and akind not in ('hero', 'spell') and uid not in hero_ids
                    and sum(1 for q in self.fxs if q['k'] == 'num') < 12):
                self.fxs.append(dict(k='num', x=tx, y=ty, amt=dealt, team=ateam, age=0.0, delay=delay, dur=delay + 0.7))
        elif k == 'dodge':
            self.fxs.append(dict(k='dodge', x=f[1], y=f[2], team=f[3], age=0.0, dur=0.7))
        elif k == 'dmg':
            self.fxs.append(dict(k='dmg', x=f[1], y=f[2], amt=f[3], team=f[4], hero=f[5], age=0.0, dur=0.85))
        elif k == 'death':
            _, x, team, kind, y, face = f
            if kind == 'hero':
                hh = g.heroes[team]
                name, r = 'ic_%s_%s_%d' % (hh.fac, hh.icon_kind, team), hh.r * hh.scale
            elif team == 2:
                name, r = C.MOBS[kind]['icon'], C.MOBS[kind]['r']
            else:
                name, r = 'ic_%s_%s_%d' % (g.facs[team], kind, team), g.stats[team][kind]['r']
            self.fxs.append(dict(k='death', x=x, y=y, team=team, name=name, r=r, face=face, age=0.0, dur=0.85))
        elif k == 'ring':
            self.fxs.append(dict(k='ring', x=f[1], r=f[2], team=f[3], style=f[4], age=0.0, dur=0.55))
            if f[4] == 'hit' and f[2] >= 200:
                self.shake = 0.3
        elif k == 'cast':
            self.fxs.append(dict(k='label', x=f[1], text=f[2], team=f[3], age=0.0, dur=1.3))
        elif k == 'zap':
            self.fxs.append(dict(k='zap', x0=f[1], y0=f[2], x1=f[3], y1=f[4], age=0.0, dur=0.3))

    # -------------------------------------------------------------- mise en page
    def reg(self, name, kind, a, b, c, d=0):
        self.hit.append((name, kind, a, b, c, d))

    def hit_at(self, x, y):
        for name, kind, a, b, c, d in reversed(self.hit):
            if kind == 'r':
                if a <= x <= a + c and b <= y <= b + d:
                    return name
            elif (x - a) ** 2 + (y - b) ** 2 <= c * c:
                return name
        return None

    # -------------------------------------------------------------- dessin
    def draw(self):
        self.canvas.clear()
        self.hit = []
        W, H = Window.width, Window.height
        with self.canvas:
            if self.state == 'menu':
                self.safe(self.draw_menu, W, H)
            elif self.state == 'select':
                self.safe(self.draw_select, W, H)
            elif self.state == 'actcard':
                self.safe(self.draw_actcard, W, H)
            elif self.state == 'actend':
                self.safe(self.draw_actend, W, H)
            elif self.state == 'recap':
                self.safe(self.draw_recap, W, H)
            elif self.state == 'settings':
                self.safe(self.draw_settings, W, H)
            elif self.state == 'pvp':
                self.safe(self.draw_pvp, W, H)
            elif self.state == 'mp':
                self.safe(self.draw_mp, W, H)
            elif self.state == 'mphost':
                self.safe(self.draw_mphost, W, H)
            elif self.state == 'mpjoin':
                self.safe(self.draw_mpjoin, W, H)
            elif self.state == 'mpconn':
                self.safe(self.draw_mpconn, W, H)
            elif self.state == 'mpend':
                self.safe(self.draw_mpend, W, H)
            elif self.state == 'newcamp':
                self.safe(self.draw_newcamp, W, H)
            elif self.state == 'loadcamp':
                self.safe(self.draw_loadcamp, W, H)
            elif self.state == 'confirm':
                self.safe(self.draw_confirm, W, H)
            elif self.state == 'campaign':
                self.safe(self.draw_campaign, W, H)
            elif self.state == 'brief':
                self.safe(self.draw_brief, W, H)
            elif self.state == 'log':
                self.safe(self.draw_log, W, H)
            elif self.state == 'help':
                self.safe(self.draw_help, W, H)
            elif self.scene and self.g and self.state in ('scene', 'dialog'):
                self.safe(self.draw_world, W, H)
                self.safe(self.draw_scene_overlay, W, H)
                if self.state == 'dialog':
                    self.safe(self.draw_dialog, W, H)
            elif self.g:
                self.safe(self.draw_world, W, H)
                self.safe(self.draw_hud, W, H, self.state == 'game')
                if self.fade_in > 0:
                    self.safe(self.draw_fade_in, W, H)
                if self.state == 'shop':
                    self.safe(self.draw_shop, W, H)
                elif self.state == 'dialog':
                    self.safe(self.draw_dialog, W, H)
                elif self.state == 'mend':
                    self.safe(self.draw_mend, W, H)
                elif self.state == 'pause':
                    self.safe(self.draw_pause, W, H)
                elif self.state == 'end':
                    self.safe(self.draw_end, W, H)
            err = getattr(self.app, 'last_error', '')
            if err:
                text(err[:110], W / 2, dp(8), dp(9), (1, 0.45, 0.4, 1), bold=False)

    def safe(self, fn, *a):
        try:
            fn(*a)
        except Exception:
            log_error(fn.__name__)

    # ---- fond (ciel, montagnes, collines, herbe, route)
    def backdrop(self, W, H, cam, gy, hy):
        S = W / VIEW_W
        Color(0.36, 0.62, 0.92, 1)
        Rectangle(pos=(0, hy), size=(W, H - hy))
        Color(0.55, 0.78, 0.96, 1)
        Rectangle(pos=(0, hy), size=(W, (H - hy) * 0.5))
        Color(0.72, 0.88, 0.98, 1)
        Rectangle(pos=(0, hy), size=(W, (H - hy) * 0.18))
        for name, fac, hh, dy in (('mtn_far', 0.10, H * 0.30, -0.10), ('hills', 0.25, H * 0.20, -0.30)):
            t = tex(name)
            tw = t.width * (hh / t.height)
            off = -((cam * S * fac) % tw)
            n = int(W / tw) + 2
            for i in range(n):
                pic(name, off + i * tw, hy + hh * dy, tw + 1, hh)
        ts = dp(128)
        off = -((cam * S) % ts)
        rows = int(hy / ts) + 1
        for r in range(rows):
            for c in range(int(W / ts) + 2):
                pic('grass', off + c * ts, r * ts, ts + 1, ts + 1)
        rh = dp(130)
        rs = rh
        off = -((cam * S) % rs)
        for c in range(int(W / rs) + 2):
            pic('dirt', off + c * rs, gy - dp(68), rs + 1, rh, col=(1, 1, 1, 0.9))

    @property
    def mirror(self):
        """Vrai pour l'invité d'une partie en réseau : son camp est à droite, on lui montre le terrain en miroir."""
        return bool(self.net and self.net.role == 'guest')

    def draw_world(self, W, H):
        if not self.mirror:
            self.draw_world_raw(W, H)
            return
        PushMatrix()
        Translate(W, 0, 0)
        Scale(-1, 1, 1)
        _MIRROR[0] = True
        try:
            self.draw_world_raw(W, H)
        finally:
            _MIRROR[0] = False
            PopMatrix()

    def draw_world_raw(self, W, H):
        g = self.g
        S = W / VIEW_W
        cam = self.cam
        if self.shake > 0:
            cam += random.uniform(-1, 1) * dp(5) * (self.shake / 0.3) / S
        hy = H * 0.50
        gy = H * 0.285
        self.backdrop(W, H, cam, gy, hy)
        self.draw_theme(W, H, gy)
        # bases
        for t in (0, 1):
            b = g.bases[t]
            name = 'b_%s_hq_%d' % (g.facs[t], t)
            tt = tex(name)
            bw = C.BASE_R * 2.7 * S
            bh = bw * tt.height / float(tt.width)
            bx = (b.x - cam) * S
            if -bw < bx < W + bw:
                col = (1, 0.65, 0.65, 1) if b.flash > 0 else (1, 1, 1, 1)
                Color(0, 0, 0, 0.25)
                Ellipse(pos=(bx - bw * 0.45, gy - dp(14)), size=(bw * 0.9, dp(14)))
                pic(name, bx - bw / 2, gy - dp(10), bw, bh, col=col)
                bar(bx - bw * 0.4, gy - dp(10) + bh + dp(4), bw * 0.8, dp(7), b.hp / b.maxhp,
                    (0.3, 0.9, 0.4, 1) if t == self.me else (0.95, 0.35, 0.3, 1))
        self.draw_mission_items(W, H, S, cam, gy)
        # unites (fond d'abord)
        ents = list(g.units) + list(g.mobs) + [h for h in g.heroes if not h.dead]
        ents.sort(key=lambda e: -e.y)
        for e in ents:
            self.draw_unit(e, S, cam, gy)
        h0 = g.heroes[self.me]
        tg = h0.tgt
        if tg is not None and not h0.dead and tg.hp > 0:
            tx = (tg.x - cam) * S
            tfoot = gy + tg.y * dp(LANE_DY)
            tsz = tg.r * 3.4 * S * (tg.scale if tg.hero else 1.0)
            if h0.tgt_in:
                Color(1, 0.25, 0.2, 0.9)
                Line(ellipse=(tx - tsz * 0.34, tfoot - dp(5), tsz * 0.68, dp(11)), width=dp(2))
                Color(1, 0.25, 0.2, 0.95)
            else:
                Color(1, 0.9, 0.4, 0.45)
            my = tfoot + tsz * 0.86 + dp(22) + dp(3) * math.sin(self.t * 8)
            Triangle(points=[tx, my, tx - dp(6), my + dp(10), tx + dp(6), my + dp(10)])
        for f in self.fxs:
            self.draw_fx(f, S, cam, gy)

    def draw_mission_items(self, W, H, S, cam, gy):
        """Éléments propres aux missions de campagne : drapeaux de destination, zones à tenir, villages à défendre."""
        g = self.g
        if self.scene:
            self.draw_scene_props(S, cam, gy)
        for x, label in g.marks:                              # drapeau doré
            fx = (x - cam) * S
            if -dp(80) < fx < W + dp(80):
                Color(0, 0, 0, 0.25)
                Ellipse(pos=(fx - dp(14), gy - dp(8)), size=(dp(28), dp(9)))
                Color(0.65, 0.5, 0.25, 1)
                Rectangle(pos=(fx - dp(1.5), gy - dp(4)), size=(dp(3), dp(52)))
                w = dp(5) * math.sin(self.t * 3)
                Color(1, 0.85, 0.25, 1)
                Triangle(points=[fx + dp(1.5), gy + dp(46), fx + dp(1.5), gy + dp(28), fx + dp(26) + w, gy + dp(37)])
                text(label, fx, gy + dp(60), dp(10.5), (1, 0.92, 0.55, 1))
        for z in g.zones:                                     # cercle à tenir : se remplit avec la progression
            zx = (z['x'] - cam) * S
            zr = z['r'] * S
            if -zr < zx < W + zr:
                frac = z['p'] / z['need'] if z['need'] else 0.0
                Color(1.0, 0.9, 0.4, 0.07 + 0.16 * frac)
                Ellipse(pos=(zx - zr, gy - dp(18)), size=(2 * zr, dp(40)))
                Color(1.0, 0.9, 0.4, 0.5 + 0.3 * math.sin(self.t * 3))
                Line(ellipse=(zx - zr, gy - dp(18), 2 * zr, dp(40)), width=dp(1.6))
                Color(1.0, 0.9, 0.4, 0.9)
                Line(ellipse=(zx - zr, gy - dp(18), 2 * zr, dp(40), 90, 90 - 360 * frac), width=dp(3)) if frac > 0 else None
                text('%d / %d s' % (int(z['p']), int(z['need'])), zx, gy + dp(32), dp(10.5), (1, 0.95, 0.6, 1))
        for v in g.villages:
            vx = (v.x - cam) * S
            if v.hp > 0 and -dp(100) < vx < W + dp(100):
                bw = v.r * 2.4 * S
                Color(0, 0, 0, 0.25)
                Ellipse(pos=(vx - bw * 0.6, gy - dp(10)), size=(bw * 1.2, dp(12)))
                Color(*((1, 0.7, 0.7) if v.flash > 0 else (0.55, 0.38, 0.22)), 1)
                Rectangle(pos=(vx - bw * 0.45, gy - dp(4)), size=(bw * 0.9, bw * 0.55))
                Color(*((1, 0.6, 0.6) if v.flash > 0 else (0.75, 0.3, 0.2)), 1)
                Triangle(points=[vx - bw * 0.58, gy - dp(4) + bw * 0.55, vx + bw * 0.58, gy - dp(4) + bw * 0.55, vx, gy - dp(4) + bw * 1.0])
                Color(0.2, 0.12, 0.08, 1)
                Rectangle(pos=(vx - bw * 0.1, gy - dp(4)), size=(bw * 0.2, bw * 0.3))
                bar(vx - bw * 0.5, gy - dp(4) + bw * 1.0 + dp(5), bw, dp(7), v.hp / v.maxhp, (0.3, 0.9, 0.4, 1))
                text(v.name, vx, gy - dp(4) + bw * 1.0 + dp(20), dp(10), (1, 1, 1, 1))

    def draw_unit(self, e, S, cam, gy):
        g = self.g
        cx = (e.x - cam) * S
        W = Window.width
        if cx < -dp(120) or cx > W + dp(120):
            return
        scale = e.scale if e.hero else 1.0
        sz = e.r * 3.4 * S * scale
        kind = e.icon_kind if e.hero else e.kind
        fac = getattr(e, 'fac', None) or (g.facs[e.team] if e.team != 2 else None)      # figurant de scène : apparence d'un autre peuple
        name = e.icon if e.team == 2 else 'ic_%s_%s_%d' % (fac, kind, e.team)
        if e.civil:                                  # villageois d'un convoi : paysan (Royaume) ou ancien du peuple, teinté d'or
            name = 'ic_kingdom_worker_%d' % e.team if g.facs[e.team] == 'kingdom' else 'ic_%s_soldier_%d' % (g.facs[e.team], e.team)
        foot = gy + e.y * dp(LANE_DY)
        bob = abs(math.sin(self.t * 9 + e.uid)) * dp(3) if e.moving else 0.0
        q = e.atk_t / 0.18 if e.atk_t > 0 else 0.0
        melee = e.st['rng'] <= 60
        if q > 0:
            lunge = e.face * dp(9) * math.sin(math.pi * (1 - q)) if melee else -e.face * dp(3.5) * q
        else:
            lunge = 0.0
        kb = self.kb.get(e.uid)
        if kb:
            lunge += kb[0] * kb[1] * (1 - kb[2] / 0.2) ** 2
        Color(0, 0, 0, 0.28)
        Ellipse(pos=(cx - sz * 0.30, foot - dp(3)), size=(sz * 0.6, dp(7)))
        if e.team != 2:
            gcol = SPARK.get(fac, (1, 1, 1))
            Color(gcol[0], gcol[1], gcol[2], 0.22 if e.hero else 0.13)          # lueur de la couleur du peuple sous l'unité
            Ellipse(pos=(cx - sz * 0.42, foot - dp(6)), size=(sz * 0.84, dp(13)))
            if e.hero:
                Color(gcol[0], gcol[1], gcol[2], 0.4 + 0.25 * math.sin(self.t * 4 + e.uid))
                Line(ellipse=(cx - sz * 0.5, foot - dp(7), sz, dp(15)), width=dp(1.3))
        if e.buff or getattr(e, 'invuln', 0) > 0:
            Color(1.0, 0.9, 0.3, 0.7)
            Line(ellipse=(cx - sz * 0.32, foot - dp(4), sz * 0.64, dp(9)), width=dp(1.5))
        col = (1, 0.6, 0.6, 1) if e.flash > 0 else ((0.85, 1, 0.7, 1) if e.team == 2 else ((1, 0.92, 0.65, 1) if e.civil else (1, 1, 1, 1)))
        pic(name, cx - sz / 2 + lunge, foot - sz * 0.12 + bob, sz, sz, flip=e.face < 0, col=col)
        if self.fx_full and e.team != 2:
            self.draw_ambient(e, fac, cx, foot, sz)
        if q > 0 and self.fx_full:
            if melee:
                tt = min(1.0, (1 - q) * 1.6)
                a0, a1 = (30, 30 + 120 * tt) if e.face > 0 else (330 - 120 * tt, 330)
                Color(1, 0.9, 0.45, 0.95 * q) if e.hero else Color(1, 0.98, 0.8, 0.85 * q)
                Line(circle=(cx + e.face * sz * 0.38, foot + sz * 0.46, sz * (0.38 if e.hero else 0.32), a0, a1),
                     width=dp(2.6 if e.hero else 1.7))
            else:
                Color(1, 0.9, 0.5, q)
                Ellipse(pos=(cx + e.face * sz * 0.42 - dp(4), foot + sz * 0.5 - dp(4)), size=(dp(8), dp(8)))
        if e.hero or e.hp < e.maxhp:
            bw = sz * (0.8 if e.hero else 0.55)
            bh = dp(6) if e.hero else dp(4)
            by = foot + sz * 0.86
            bar(cx - bw / 2, by, bw, bh, e.hp / e.maxhp,
                (0.3, 0.9, 0.4, 1) if e.team == self.me else ((1, 0.65, 0.2, 1) if e.team == 2 else (0.95, 0.35, 0.3, 1)))
            if e.hero:
                pic(CREST[e.fac], cx - dp(10), by + bh + dp(1), dp(20), dp(20))

    def draw_ambient(self, e, fac, cx, foot, sz):
        """Petits effets qui donnent son ambiance à chaque peuple : volutes des morts, étincelles lunaires, poussière, éclats d'or."""
        t = self.t
        ph = (t * 0.55 + e.uid * 0.37) % 1.0
        if fac == 'undead':                       # volutes vertes qui montent
            for k in range(2 if e.hero else 1):
                p = (ph + k * 0.5) % 1.0
                Color(0.45, 1.0, 0.6, 0.45 * (1 - p))
                Ellipse(pos=(cx + math.sin(t * 2 + e.uid + k * 3) * sz * 0.16 - dp(2), foot + sz * (0.25 + 0.6 * p)), size=(dp(4), dp(5)))
        elif fac == 'nightelf':                   # étincelles lunaires qui scintillent
            tw = abs(math.sin(t * 3 + e.uid * 1.7))
            Color(0.85, 0.75, 1.0, 0.55 * tw)
            Ellipse(pos=(cx + math.sin(e.uid * 2.3) * sz * 0.22 - dp(2), foot + sz * (0.35 + 0.35 * ((e.uid * 0.173) % 1.0))), size=(dp(4), dp(4)))
        elif fac == 'horde':                      # poussière soulevée à la marche
            if e.hp < e.maxhp * 0.5:                 # fureur : halo rouge qui pulse
                Color(1.0, 0.2, 0.1, 0.16 + 0.1 * math.sin(t * 7 + e.uid))
                Ellipse(pos=(cx - sz * 0.3, foot - dp(2)), size=(sz * 0.6, sz * 0.2))
            if e.moving:
                Color(0.62, 0.5, 0.38, 0.3)
                Ellipse(pos=(cx - e.face * sz * 0.34 - dp(5), foot - dp(2)), size=(dp(11), dp(6)))
        else:                                     # royaume : éclat doré sur l'armure
            if e.team in (0, 1) and self.g._ranked(e):   # rang serré : lueur dorée au sol
                Color(1.0, 0.85, 0.3, 0.18)
                Ellipse(pos=(cx - sz * 0.3, foot - dp(2)), size=(sz * 0.6, sz * 0.2))
            tw = abs(math.sin(t * 2.2 + e.uid))
            Color(1.0, 0.92, 0.55, 0.45 * tw * tw)
            Ellipse(pos=(cx + e.face * sz * 0.12 - dp(2), foot + sz * 0.55), size=(dp(4), dp(4)))

    def draw_theme(self, W, H, gy):
        """Teinte et brume propres à chaque acte de la campagne (aucun effet en partie libre)."""
        if not self.mission:
            return
        act = self.mission.d['chapter']
        tint = {1: None, 2: (0.12, 0.30, 0.18, 0.26), 3: (0.55, 0.22, 0.05, 0.20), 4: (0.10, 0.07, 0.34, 0.34)}[act]
        if tint:
            Color(*tint)
            Rectangle(pos=(0, 0), size=(W, H))
        fog = {2: (0.55, 1.0, 0.7), 4: (0.8, 0.8, 1.0)}.get(act)
        if fog and self.fx_full:
            for i in range(7):
                fx = ((i * 197 + self.t * (9 + i)) % (W + dp(300))) - dp(150)
                Color(fog[0], fog[1], fog[2], 0.06)
                Ellipse(pos=(fx - dp(110), gy - dp(10) + (i % 3) * dp(14)), size=(dp(220), dp(46)))

    def draw_fx(self, f, S, cam, gy):
        k = f['k']
        p = f['age'] / f['dur']
        x = (f.get('x', f.get('x0', 0)) - cam) * S
        if k == 'proj':
            x0, x1 = f['x0'], f['x1']
            arc = min(dp(40), abs(x1 - x0) * S * 0.12)
            px = (x0 + (x1 - x0) * p - cam) * S
            py = gy + dp(24) + math.sin(math.pi * p) * arc
            ang = math.degrees(math.atan2(arc * math.pi * math.cos(math.pi * p), (x1 - x0) * S))
            PushMatrix()
            Rotate(angle=ang, origin=(px, py + dp(3)))
            pic(f['tex'], px - dp(16), py, dp(32), dp(7))
            PopMatrix()
        elif k == 'hit':
            qh = (f['age'] - f['delay']) / 0.24
            if qh < 0 or qh > 1:
                return
            hy = gy + f['y'] * dp(LANE_DY) + dp(26)
            col = SPARK.get(f['fac'], (1, 0.9, 0.6))
            if self.fx_full:
                n = 8 if f['big'] else 5
                for i in range(n):
                    a = i * 6.2832 / n + f['seed']
                    r0 = dp(3) + dp(5) * qh
                    r1 = (dp(9) if not f['big'] else dp(14)) + (dp(13) if not f['big'] else dp(20)) * qh
                    Color(col[0], col[1], col[2], 1 - qh)
                    Line(points=[x + math.cos(a) * r0, hy + math.sin(a) * r0, x + math.cos(a) * r1, hy + math.sin(a) * r1],
                         width=dp(2.6 if f['big'] else 2))
            r = dp(7 if f['big'] else 5) * (1 - qh) + dp(2)
            Color(1, 1, 1, 1 - qh)
            Ellipse(pos=(x - r, hy - r), size=(r * 2, r * 2))
        elif k == 'num':
            qn = (f['age'] - f['delay']) / 0.7
            if qn < 0:
                return
            col = (1, 0.4, 0.35) if f['team'] == 1 else ((1, 0.8, 0.4) if f['team'] == 2 else (1, 1, 0.8))
            text('%d' % f['amt'], x, gy + f['y'] * dp(LANE_DY) + dp(50) + dp(20) * qn, dp(9.5),
                 (col[0], col[1], col[2], 1 - max(0.0, qn - 0.5) * 2))
        elif k == 'dodge':
            text('Esquive', x, gy + f['y'] * dp(LANE_DY) + dp(50) + dp(20) * p, dp(11), (0.82, 0.7, 1, 1 - max(0.0, p - 0.5) * 2))
        elif k == 'dmg':
            col = (1, 0.35, 0.3) if f['team'] == self.me else ((1, 0.75, 0.3) if f['hero'] else (1, 0.95, 0.6))
            text('-%d' % f['amt'], x, gy + f['y'] * dp(LANE_DY) + dp(52) + dp(26) * p, dp(13),
                 (col[0], col[1], col[2], 1 - max(0.0, p - 0.55) * 2.2))
        elif k == 'death':
            sz = f['r'] * 3.4 * S
            foot = gy + f['y'] * dp(LANE_DY)
            ang = f['face'] * 90 * min(1.0, p * 2.4)
            al = 1 - max(0.0, p - 0.45) * 1.8
            PushMatrix()
            Rotate(angle=ang, origin=(x, foot))
            pic(f['name'], x - sz / 2, foot - sz * 0.12, sz, sz, flip=f['face'] < 0, col=(1, 0.75, 0.75, max(0.0, al)))
            PopMatrix()
            Color(0.85, 0.85, 0.85, 0.45 * (1 - p))
            rr = dp(8) + dp(16) * p
            Ellipse(pos=(x - rr, foot + dp(6) + dp(10) * p - rr * 0.6), size=(rr * 2, rr * 1.2))
        elif k == 'ring':
            c = RING_COL.get(f['style'], (1, 1, 1))
            Color(c[0], c[1], c[2], 0.9 * (1 - p))
            r = f['r'] * S * (0.35 + 0.65 * p)
            Line(circle=(x, gy + dp(8), r), width=dp(2.5))
            Color(c[0], c[1], c[2], 0.18 * (1 - p))
            Ellipse(pos=(x - r, gy + dp(8) - r), size=(r * 2, r * 2))
        elif k == 'zap':
            xa, xb = (f['x0'] - cam) * S, (f['x1'] - cam) * S
            ya = gy + f['y0'] * dp(LANE_DY) + dp(34)
            yb = gy + f['y1'] * dp(LANE_DY) + dp(34)
            pts = []
            for i in range(7):
                u = i / 6.0
                jit = 0.0 if i in (0, 6) else (dp(7) if i % 2 else -dp(7))
                pts += [xa + (xb - xa) * u, ya + (yb - ya) * u + jit]
            al = 1 - p
            Color(0.5, 0.7, 1, 0.5 * al)
            Line(points=pts, width=dp(5))
            Color(1, 1, 0.75, al)
            Line(points=pts, width=dp(2))
        elif k == 'label':
            text(f['text'], x, gy + dp(112) + dp(26) * p, dp(13), (1, 0.95, 0.5, 1 - max(0.0, p - 0.6) * 2.5))

    # ---- interface de jeu
    def draw_hud(self, W, H, live):
        g = self.g
        me = self.me
        h = g.heroes[me]
        sd = g.side[me]
        sl, sr = dp(54), dp(14)
        topH = dp(58)
        # barre du haut
        Color(0.04, 0.06, 0.12, 0.78)
        Rectangle(pos=(0, H - topH), size=(W, topH))
        text('Or', sl, H - dp(20), dp(12), (0.9, 0.8, 0.4, 1), anchor='l')
        text(str(int(sd.gold)), sl, H - dp(40), dp(20), (1, 0.9, 0.35, 1), anchor='l')
        pop = g.pop(me)
        text('%d/%d' % (pop, C.POP_MAX), sl + dp(62), H - dp(40), dp(12), (0.8, 0.85, 0.95, 1), anchor='l', bold=False)
        # cartes d'unites
        cw, ch, gap = dp(64), dp(50), dp(5)
        x = sl + dp(104)
        y = H - topH + (topH - ch) / 2
        for kind in C.KINDS:
            st = g.stats[me][kind]
            afford = sd.gold >= st['cost'] and pop < C.POP_MAX
            rrect(x, y, cw, ch, (0.12, 0.16, 0.28, 0.95) if afford else (0.10, 0.11, 0.16, 0.95), dp(7))
            pic('ic_%s_%s_%d' % (g.facs[me], kind, me), x + (cw - dp(34)) / 2, y + dp(15), dp(34), dp(34))
            text(str(st['cost']), x + cw / 2, y + dp(8), dp(11), (1, 0.9, 0.35, 1) if afford else (0.7, 0.5, 0.4, 1))
            n = sd.queue.count(kind)
            if n:
                Color(0.9, 0.3, 0.2, 1)
                Ellipse(pos=(x + cw - dp(14), y + ch - dp(14)), size=(dp(16), dp(16)))
                text(str(n), x + cw - dp(6), y + ch - dp(6), dp(10))
            if sd.queue and sd.queue[0] == kind:
                bar(x + dp(4), y + dp(2), cw - dp(8), dp(3), sd.prod_t / st['time'], (0.4, 0.8, 1, 1))
            if live:
                self.reg('card_' + kind, 'r', x, y, cw, ch)
            x += cw + gap
        # pause
        pw = dp(42)
        px = W - sr - pw
        py = H - topH + (topH - pw) / 2
        rrect(px, py, pw, pw, (0.12, 0.16, 0.28, 0.95), dp(7))
        pic('i_pause', px + dp(7), py + dp(7), pw - dp(14), pw - dp(14))
        if live:
            self.reg('pause', 'r', px - dp(6), py - dp(6), pw + dp(12), pw + dp(12))
        # etat du heros
        hx = x + dp(8)
        hw = px - dp(14) - hx
        if hw > dp(90):
            bw_ = min(hw, dp(170))
            text('%s  Niv. %d' % (h.name, h.level), hx, H - dp(15), dp(12), (1, 0.95, 0.6, 1), anchor='l')
            bar(hx, H - dp(31), bw_, dp(9), h.hp / h.maxhp, (0.3, 0.9, 0.4, 1))
            bar(hx, H - dp(42), bw_, dp(5), C.hero_xp_frac(h), (0.35, 0.6, 1, 1))
            if h.dead:
                text('Retour dans %d s (%d or)' % (max(0, int(h.dead_t) + 1), C.HERO_REVIVE_COST), hx, H - dp(53),
                     dp(10), (1, 0.6, 0.5, 1), anchor='l')
            elif h.points > 0:
                text('%d point%s : touchez un +' % (h.points, 's' if h.points > 1 else ''), hx, H - dp(53), dp(10),
                     (1, 0.9, 0.35, 1), anchor='l')
        # objets du heros
        pw_ = min(hw, dp(170)) if hw > dp(90) else 0
        ix0 = hx + pw_ + dp(14)
        n_sl = len(h.items)
        sz_ = min(dp(40), (px - dp(10) - ix0 - dp(5) * (n_sl - 1)) / n_sl)
        if sz_ > dp(24):
            for i, key in enumerate(h.items):
                sx = ix0 + i * (sz_ + dp(5))
                sy = H - topH + (topH - sz_) / 2
                rrect(sx, sy, sz_, sz_, (0.12, 0.16, 0.28, 0.95), dp(6))
                if key:
                    it = C.ITEMS[key]
                    pic(it['icon'], sx + dp(3), sy + dp(3), sz_ - dp(6), sz_ - dp(6))
                    Color(0.5, 1, 0.5, 1) if it['use'] else Color(1, 0.85, 0.3, 1)
                    Line(rounded_rectangle=(sx, sy, sz_, sz_, dp(6)), width=dp(1.5))
                    if live and it['use']:
                        self.reg('slot_%d' % i, 'r', sx, sy, sz_, sz_)
                else:
                    Color(1, 1, 1, 0.14)
                    Line(rounded_rectangle=(sx, sy, sz_, sz_, dp(6)), width=dp(1))
        # mini-barre du couloir
        mw = min(dp(380), W * 0.42)
        mx = W / 2 - mw / 2
        my = H - topH - dp(14)
        Color(0, 0, 0, 0.5)
        Rectangle(pos=(mx - dp(3), my - dp(3)), size=(mw + dp(6), dp(12)))
        Color(0.3, 0.45, 0.3, 0.9)
        Rectangle(pos=(mx, my), size=(mw, dp(6)))
        if self.net:
            self.draw_net_badge(W, H, mx + mw + dp(10), my)
        mmx = (lambda x: mx + mw * (C.LENGTH - x) / C.LENGTH) if self.mirror else (lambda x: mx + mw * x / C.LENGTH)
        for u in g.units:
            Color(0.4, 0.8, 1, 1) if u.team == self.me else Color(1, 0.45, 0.4, 1)
            Rectangle(pos=(mmx(u.x) - dp(1.5), my), size=(dp(3), dp(6)))
        Color(1, 0.7, 0.2, 1)
        for m in g.mobs:
            Rectangle(pos=(mmx(m.x) - dp(1.5), my + dp(6)), size=(dp(3), dp(3)))
        for t in (0, 1):
            Color(0.2, 0.6, 1, 1) if t == self.me else Color(1, 0.3, 0.25, 1)
            Rectangle(pos=(mmx(g.bases[t].x) - dp(3), my - dp(2)), size=(dp(6), dp(10)))
            hh = g.heroes[t]
            if not hh.dead:
                Color(1, 0.9, 0.3, 1)
                Ellipse(pos=(mmx(hh.x) - dp(3.5), my - dp(0.5)), size=(dp(7), dp(7)))
        Color(1, 1, 1, 0.8)
        vx = (C.LENGTH - (max(0.0, self.cam) + VIEW_W)) if self.mirror else max(0.0, self.cam)
        Line(rectangle=(mx + mw * max(0.0, vx) / C.LENGTH, my - dp(2), mw * VIEW_W / C.LENGTH, dp(10)),
             width=dp(1))
        if g.time > C.SUDDEN_T and g.winner is None:
            text('Épuisement : les bases s\'affaiblissent', W / 2, my - dp(18), dp(11), (1, 0.55, 0.4, 1))
        # aide de depart
        if self.game_t < 12 and live and not self.mission:
            a = 1.0 if self.game_t < 8 else max(0.0, (12 - self.game_t) / 4)
            text('Pouce gauche : déplace le héros (haut, bas, gauche, droite)', W / 2, H * 0.60, dp(13), (1, 1, 1, a))
            text('Bouton rouge : attaque - cercles dorés : sorts (voir Aide)', W / 2, H * 0.60 - dp(20), dp(13),
                 (1, 1, 1, a))
            text('En haut : touche une unité pour la produire (appui long = 5)', W / 2, H * 0.60 - dp(40), dp(13),
                 (1, 1, 1, a))
            text('Touchez un + doré pour apprendre votre premier sort', W / 2, H * 0.60 - dp(60), dp(13), (1, 0.9, 0.4, a))
            text('Adversaire : %s' % C.FACTIONS[g.facs[1]]['name'], W / 2, H * 0.60 - dp(82), dp(13), (1, 0.6, 0.5, a))
        # attitudes
        ar = dp(46)
        ax = W - sr - ar
        ay = dp(14) + ar
        D = dp(100)
        sr_ = dp(35)
        xr = ax - D - sr_ - dp(10)
        xl = sl + dp(250)
        if live:
            self.reg('stickzone', 'r', 0, 0, xl, H * 0.5)
        n = len(C.STANCES)
        gp = dp(8)
        bw = max(dp(50), min(dp(104), (xr - xl - gp * (n - 1)) / n))
        bh = dp(42)
        x = xl + max(0.0, (xr - xl - (bw * n + gp * (n - 1))) / 2)
        for s in C.STANCES:
            on = sd.stance == s
            rrect(x, dp(12), bw, bh, (0.25, 0.32, 0.55, 0.95) if on else (0.08, 0.10, 0.18, 0.55), dp(8))
            if on:
                Color(1, 0.85, 0.3, 1)
                Line(rounded_rectangle=(x, dp(12), bw, bh, dp(8)), width=dp(1.8))
            pic(STANCE_ICON[s], x + (bw - dp(22)) / 2, dp(12) + bh - dp(25), dp(22), dp(22),
                col=(1, 1, 1, 1) if on else (1, 1, 1, 0.7))
            text(C.STANCE_NAMES[s], x + bw / 2, dp(12) + dp(9), dp(10), (1, 1, 1, 1) if on else (0.8, 0.85, 0.95, 1))
            if live:
                self.reg('stance_' + s, 'r', x, dp(8), bw, bh + dp(8))
            x += bw + gp
        if live and g.near_shop(0):
            self.button('shop', 'Boutique', (xl + xr) / 2, dp(12) + bh + dp(26), dp(130), dp(32), (0.55, 0.42, 0.1, 0.95), dp(13))
        # bouton d'attaque et sorts
        held = self.atk
        Color(0.75, 0.2, 0.15, 0.95) if held else Color(0.55, 0.14, 0.12, 0.85)
        Ellipse(pos=(ax - ar, ay - ar), size=(ar * 2, ar * 2))
        Color(1, 0.8, 0.5, 0.9)
        Line(circle=(ax, ay, ar), width=dp(2))
        pic('i_army', ax - ar * 0.42, ay - ar * 0.30, ar * 0.84, ar * 0.84)
        text('ATTAQUE', ax, ay - ar * 0.56, dp(11))
        if live:
            self.reg('atk', 'c', ax, ay, ar * 1.08)
        sp_pos = [(ax + D * math.cos(math.radians(an)), ay + D * math.sin(math.radians(an))) for an in (174, 127, 82)]
        sp_pos.append((ax - dp(166), ay + dp(96)))
        for i, (scx, scy) in enumerate(sp_pos):
            sp = h.spells[i]
            learned = sp['lv'] > 0
            ready = learned and sp['cdt'] <= 0 and not h.dead
            Color(0.10, 0.13, 0.24, 0.92)
            Ellipse(pos=(scx - sr_, scy - sr_), size=(sr_ * 2, sr_ * 2))
            pic(sp['icon'], scx - sr_ * 0.5, scy - sr_ * 0.30, sr_ * 1.0, sr_ * 1.0,
                col=(1, 1, 1, 1) if learned else (0.55, 0.55, 0.6, 0.85))
            if not learned:
                Color(0, 0, 0, 0.45)
                Ellipse(pos=(scx - sr_, scy - sr_), size=(sr_ * 2, sr_ * 2))
                if sp['ult'] and h.level < C.ULT_LEVEL:
                    text('Niv. %d' % C.ULT_LEVEL, scx, scy + sr_ * 0.2, dp(11), (1, 0.8, 0.5, 1))
            elif sp['cdt'] > 0 and sp['cd'] > 0:
                Color(0, 0, 0, 0.62)
                Ellipse(pos=(scx - sr_, scy - sr_), size=(sr_ * 2, sr_ * 2), angle_start=0,
                        angle_end=360.0 * sp['cdt'] / sp['cd'])
                text(str(int(sp['cdt']) + 1), scx, scy + sr_ * 0.18, dp(16))
            elif h.dead:
                Color(0, 0, 0, 0.5)
                Ellipse(pos=(scx - sr_, scy - sr_), size=(sr_ * 2, sr_ * 2))
            text(sp['short'], scx, scy - sr_ * 0.62, dp(8.5), (1, 1, 1, 1) if ready else (0.7, 0.75, 0.85, 1))
            for q in range(sp['maxlv']):
                px_ = scx + (q - (sp['maxlv'] - 1) / 2.0) * dp(9)
                Color(1, 0.85, 0.3, 1) if q < sp['lv'] else Color(0.3, 0.33, 0.42, 1)
                Ellipse(pos=(px_ - dp(2.6), scy + sr_ * 0.82 - dp(2.6)), size=(dp(5.2), dp(5.2)))
            if ready:
                Color(1, 0.85, 0.3, 1)
            elif learned:
                Color(0.5, 0.55, 0.65, 1)
            else:
                Color(0.28, 0.30, 0.38, 1)
            Line(circle=(scx, scy, sr_), width=dp(1.8))
            if live and learned:
                self.reg('spell_%d' % i, 'c', scx, scy, sr_ * 1.12)
            if g.can_learn(self.me, i):
                bx, by = scx + sr_ * 0.74, scy + sr_ * 0.74
                br = dp(13) + dp(2) * math.sin(self.t * 6)
                Color(0.95, 0.75, 0.15, 1)
                Ellipse(pos=(bx - br, by - br), size=(br * 2, br * 2))
                Color(0.2, 0.12, 0, 1)
                Line(circle=(bx, by, br), width=dp(1.4))
                text('+', bx, by, dp(18), (0.2, 0.1, 0, 1))
                if live:
                    self.reg('learn_%d' % i, 'c', bx, by, dp(21))
        # manette (deplacement dans toutes les directions)
        if self.stick:
            _, ox, oy = self.stick
            vx, vy = self.move, self.my
        else:
            ox, oy, vx, vy = sl + dp(110), dp(100), 0.0, 0.0
        Color(1, 1, 1, 0.16 if self.stick else 0.06)
        Ellipse(pos=(ox - dp(56), oy - dp(56)), size=(dp(112), dp(112)))
        Color(1, 1, 1, 0.35 if self.stick else 0.2)
        Line(circle=(ox, oy, dp(56)), width=dp(1.5))
        Color(1, 1, 1, 0.45 if self.stick else 0.22)
        Triangle(points=[ox - dp(46), oy, ox - dp(34), oy + dp(8), ox - dp(34), oy - dp(8)])
        Triangle(points=[ox + dp(46), oy, ox + dp(34), oy + dp(8), ox + dp(34), oy - dp(8)])
        Triangle(points=[ox, oy + dp(46), ox - dp(8), oy + dp(34), ox + dp(8), oy + dp(34)])
        Triangle(points=[ox, oy - dp(46), ox - dp(8), oy - dp(34), ox + dp(8), oy - dp(34)])
        Color(1, 1, 1, 0.55 if self.stick else 0.3)
        Ellipse(pos=(ox + vx * dp(34) - dp(22), oy + vy * dp(34) - dp(22)), size=(dp(44), dp(44)))
        if self.mission:
            self.draw_objectives(W, H)

    def draw_objectives(self, W, H):
        """Liste des objectifs, avec un rappel visuel léger : bannière à chaque nouvel objectif, lueur douce toutes les 30 s,
        éclair vert quand la progression change, et flèches au bord de l'écran vers les cibles hors de vue."""
        g, m = self.g, self.mission
        st = m.status(g)
        if not st:
            return
        base = lambda t: t.split(' [')[0]
        key = tuple(base(t.split(' (')[0]) for t, _ in st)
        if key != getattr(self, 'obj_key', None):                  # nouvel objectif : on repart de zéro
            self.obj_key, self.obj_new_t, self.obj_last, self.obj_flash = key, self.t, {}, {}
        for i, (txt, done) in enumerate(st):
            prev = self.obj_last.get(i)
            if prev is not None and base(prev) != base(txt):       # la progression (ou l'état) a changé
                self.obj_flash[i] = self.t
            self.obj_last[i] = txt
        age = self.t - self.obj_new_t
        cyc = (self.game_t - 10.0) % 30.0 if self.game_t > 10.0 else 99.0
        glow = max(1.0 - age / 4.0 if age < 4.0 else 0.0, math.sin(math.pi * cyc / 2.5) if cyc < 2.5 else 0.0)
        x = dp(54)
        y = H - dp(98)
        n = len(st)
        top, bottom = y + dp(24), y - dp(21) * (n - 1) - dp(11)
        Color(1, 0.85, 0.3, 0.04 + 0.2 * glow)                       # fond doré qui respire
        RoundedRectangle(pos=(x - dp(8), bottom), size=(dp(278), top - bottom), radius=[dp(7)])
        if glow > 0.03:
            Color(1, 0.85, 0.3, 0.15 + 0.7 * glow)
            Line(rounded_rectangle=(x - dp(8), bottom, dp(278), top - bottom, dp(7)), width=dp(1.4))
        text('Chapitre %s - %s' % (m.d['chapter'], m.d['title']), x, y + dp(14), dp(10), (1, 0.9, 0.5, 1), anchor='l')
        first_open = next((i for i, (_, d) in enumerate(st) if not d), None)
        for i, (txt, done) in enumerate(st):
            ry = y - dp(21) * i
            Color(0, 0, 0, 0.35)
            Rectangle(pos=(x - dp(4), ry - dp(8)), size=(dp(262), dp(18)))
            ft = self.obj_flash.get(i)
            if ft is not None and self.t - ft < 0.9:                  # éclair vert : progression
                Color(0.4, 1, 0.5, 0.5 * (1 - (self.t - ft) / 0.9))
                Rectangle(pos=(x - dp(4), ry - dp(8)), size=(dp(262), dp(18)))
            if i == first_open and glow > 0.05:                       # reflet qui balaie le premier objectif à faire
                sweep = (cyc / 2.5) if cyc < 2.5 else (age / 4.0) % 1.0
                Color(1, 1, 1, 0.2 * glow)
                Rectangle(pos=(x - dp(4) + (dp(262) - dp(50)) * sweep, ry - dp(8)), size=(dp(50), dp(18)))
            Color(0.4, 1, 0.5, 1) if done else Color(1, 1, 1, 0.9)
            Line(rectangle=(x, ry - dp(5), dp(11), dp(11)), width=dp(1.3))
            if done:
                Line(points=[x + dp(2), ry, x + dp(5), ry - dp(3), x + dp(10), ry + dp(5)], width=dp(1.6))
            big = (not done) and glow > 0.6
            text(txt, x + dp(17), ry, dp(11) if big else dp(10), (0.6, 1, 0.65, 1) if done else (1, 1, 0.8, 1) if big else (1, 1, 1, 1),
                 anchor='l', bold=False)
        # bannière « objectif » au début de chaque étape
        if first_open is not None and 0.4 < age < 3.4 and self.game_t > 0.3:
            a = min(1.0, (age - 0.4) / 0.4, (3.4 - age) / 0.6)
            text('OBJECTIF', W / 2, H * 0.70 + dp(16), dp(10), (1, 0.85, 0.3, 1), alpha=a)
            text(base(st[first_open][0].split(' (')[0]), W / 2, H * 0.70, dp(15), (1, 1, 1, 1), alpha=a, wrap=W * 0.7)
        self.draw_target_arrows(W, H)

    def draw_scene_props(self, S, cam, gy):
        """Décors des scénettes : flammes d'un village qui brûle, Couronne fêlée qui rayonne."""
        t = self.t
        for name, p in self.scene.props.items():
            px = (p['x'] - cam) * S
            glow = p['glow']
            if name == 'flames' and glow > 0.02:
                for i in range(11):
                    fx = px + (i - 5) * dp(15)
                    h = dp(26 + 22 * abs(math.sin(t * 7 + i * 1.7))) * glow * (1.0 - abs(i - 5) / 8.0)
                    Color(0.15, 0.12, 0.1, 0.30 * glow)                      # fumée
                    Ellipse(pos=(fx - dp(12), gy + h + dp(10) + (t * 18 + i * 9) % dp(40)), size=(dp(24), dp(16)))
                    Color(1.0, 0.35 + 0.3 * abs(math.sin(t * 9 + i)), 0.08, 0.85 * glow)
                    Triangle(points=[fx - dp(9), gy - dp(2), fx + dp(9), gy - dp(2), fx + dp(3) * math.sin(t * 6 + i), gy + h])
                    Color(1.0, 0.9, 0.4, 0.8 * glow)
                    Triangle(points=[fx - dp(4), gy - dp(2), fx + dp(4), gy - dp(2), fx, gy + h * 0.55])
            elif name == 'crown':
                h = self.g.heroes[0]
                up = dp(88) if p.get('follow') else dp(34) + dp(4) * math.sin(t * 2.2)
                cy = gy + up
                if not p.get('follow'):
                    Color(0.35, 0.33, 0.38, 1)                               # socle de pierre
                    Rectangle(pos=(px - dp(16), gy - dp(4)), size=(dp(32), dp(22)))
                for k in range(5):                                           # halo doré
                    Color(1, 0.85, 0.3, (0.05 + 0.18 * glow) * (1 - k / 5.0))
                    Ellipse(pos=(px - dp(18 + 16 * k) * (0.6 + glow), cy - dp(8 + 12 * k) * (0.6 + glow)),
                            size=(dp(36 + 32 * k) * (0.6 + glow), dp(24 + 24 * k) * (0.6 + glow)))
                Color(1, 0.82, 0.25, 1)
                Rectangle(pos=(px - dp(13), cy - dp(5)), size=(dp(26), dp(8)))
                for dx in (-12, 0, 12):
                    Triangle(points=[px + dp(dx) - dp(5), cy + dp(3), px + dp(dx) + dp(5), cy + dp(3), px + dp(dx), cy + dp(15)])
                Color(0.9, 0.2, 0.2, 1)
                Ellipse(pos=(px - dp(2.5), cy - dp(3)), size=(dp(5), dp(5)))
                Color(0.12, 0.08, 0.05, 1)                                   # la fêlure
                Line(points=[px + dp(4), cy + dp(14), px + dp(1), cy + dp(7), px + dp(5), cy + dp(1), px + dp(2), cy - dp(5)], width=dp(1.1))

    def draw_fade_in(self, W, H):
        Color(0, 0, 0, min(1.0, self.fade_in))
        Rectangle(pos=(0, 0), size=(W, H))
        self.fade_in = max(0.0, self.fade_in - 1 / 40.0)

    def draw_scene_overlay(self, W, H):
        """Bandes de cinéma, teinte, éclair, fondu au noir, légende et bouton Passer."""
        r = self.scene
        if r.tint[3] > 0.01:
            Color(*r.tint)
            Rectangle(pos=(0, 0), size=(W, H))
        if r.flash > 0.01:
            Color(1, 1, 1, min(1.0, r.flash))
            Rectangle(pos=(0, 0), size=(W, H))
        bh = dp(54) * r.bars
        if bh > 0.5:
            Color(0, 0, 0, 1)
            Rectangle(pos=(0, 0), size=(W, bh))
            Rectangle(pos=(0, H - bh), size=(W, bh))
        if r.fade > 0.01:
            Color(0, 0, 0, min(1.0, r.fade))
            Rectangle(pos=(0, 0), size=(W, H))
        if r.caption:
            txt, dur, age = r.caption
            a = max(0.0, min(1.0, age / 0.7, (dur - age) / 0.7))
            text(txt, W / 2, H * 0.5, dp(20), (1, 0.93, 0.65, 1), alpha=a)
        if self.state == 'scene':
            self.button('sskip', 'Passer', W - dp(52), dp(28), dp(84), dp(28), (0.14, 0.18, 0.32, 0.85), dp(11))

    def draw_target_arrows(self, W, H):
        """Flèche discrète au bord de l'écran quand la cible d'un objectif (drapeau, cercle, village, base) est hors de vue."""
        g = self.g
        S = W / VIEW_W
        hx = g.heroes[self.me].x
        k = 0
        for tx, label in self.mission.world_targets(g):
            sx = (tx - self.cam) * S
            if 0 <= sx <= W:
                continue
            left = sx < 0
            ay = H * 0.40 - k * dp(26)
            k += 1
            pulse = 0.55 + 0.3 * math.sin(self.t * 4)
            Color(1, 0.85, 0.3, pulse)
            if left:
                Triangle(points=[dp(6), ay, dp(22), ay + dp(9), dp(22), ay - dp(9)])
                text('%s  %d m' % (label, abs(tx - hx) / 8), dp(28), ay, dp(9.5), (1, 0.92, 0.55, 1), anchor='l', alpha=pulse + 0.2)
            else:
                Triangle(points=[W - dp(6), ay, W - dp(22), ay + dp(9), W - dp(22), ay - dp(9)])
                text('%s  %d m' % (label, abs(tx - hx) / 8), W - dp(28), ay, dp(9.5), (1, 0.92, 0.55, 1), anchor='r', alpha=pulse + 0.2)

    # ---- ecrans
    def panel(self, W, H, w, h):
        Color(0, 0, 0, 0.55)
        Rectangle(pos=(0, 0), size=(W, H))
        x, y = (W - w) / 2, (H - h) / 2
        self.card(x, y, w, h, hot=True)
        return x, y

    def button(self, name, label, cx, cy, w, h, col=(0.16, 0.24, 0.46, 1), fs=None, on=False, icon_name=None, sub=None):
        x, y = cx - w / 2, cy - h / 2
        r = min(dp(12), h * 0.3)
        lp = getattr(self, 'last_press', None)
        pressed = bool(lp and lp[0] == name and self.t - lp[1] < 0.16)
        if pressed:
            y -= dp(1.5)
        Color(0, 0, 0, 0.38)                                         # ombre portée
        RoundedRectangle(pos=(x + dp(1), y - dp(3)), size=(w, h), radius=[r])
        Color(*shade(col, 0.62 if not pressed else 0.8))              # corps
        RoundedRectangle(pos=(x, y), size=(w, h), radius=[r])
        Color(*shade(col, 1.12 if not pressed else 1.35))             # reflet vitré sur la moitié haute
        RoundedRectangle(pos=(x + dp(1.5), y + h * 0.48), size=(w - dp(3), h * 0.5 - dp(1.5)), radius=[r * 0.85])
        Color(*shade(col, 0.9))
        RoundedRectangle(pos=(x + dp(1.5), y + dp(1.5)), size=(w - dp(3), h * 0.46 - dp(1.5)), radius=[r * 0.85])
        if on:
            Color(1, 0.88, 0.35, 0.25)
            Line(rounded_rectangle=(x - dp(2), y - dp(2), w + dp(4), h + dp(4), r + dp(2)), width=dp(4))
            Color(1, 0.9, 0.4, 1)
            Line(rounded_rectangle=(x, y, w, h, r), width=dp(2.2))
        else:
            Color(1, 0.86, 0.45, 0.42)
            Line(rounded_rectangle=(x, y, w, h, r), width=dp(1.1))
        ts = fs or min(dp(16), h * 0.38)
        lx = cx
        if icon_name:
            isz = min(h * 0.5, dp(26))
            icon(icon_name, x + h * 0.55, y + h / 2, isz, (1, 0.93, 0.7, 1))
            lx = x + h * 1.05 + (w - h * 1.05) / 2
        if sub:
            text(label, lx, y + h * 0.60, ts)
            text(sub, lx, y + h * 0.26, ts * 0.62, (0.88, 0.93, 1, 1), bold=False)
        else:
            text(label, lx, y + h / 2, ts)
        self.reg(name, 'r', cx - w / 2, cy - h / 2, w, h)

    def round_button(self, name, icon_name, cx, cy, r, label=None):
        """Bouton rond avec une icône (aide, réglages, journal)."""
        lp = getattr(self, 'last_press', None)
        pressed = bool(lp and lp[0] == name and self.t - lp[1] < 0.16)
        Color(0, 0, 0, 0.4)
        Ellipse(pos=(cx - r + dp(1), cy - r - dp(3)), size=(2 * r, 2 * r))
        Color(0.10, 0.13, 0.28, 0.96) if not pressed else Color(0.22, 0.28, 0.5, 1)
        Ellipse(pos=(cx - r, cy - r), size=(2 * r, 2 * r))
        Color(0.2, 0.26, 0.5, 0.9)
        Ellipse(pos=(cx - r + dp(2), cy - dp(1)), size=(2 * r - dp(4), r - dp(1)))
        Color(1, 0.86, 0.45, 0.6)
        Line(circle=(cx, cy, r), width=dp(1.2))
        icon(icon_name, cx, cy, r * 1.05, (1, 0.92, 0.65, 1))
        if label:
            text(label, cx, cy - r - dp(9), dp(9), (0.85, 0.9, 1, 1), bold=False)
        self.reg(name, 'r', cx - r, cy - r, 2 * r, 2 * r)

    def card(self, x, y, w, h, hot=False, accent=None):
        """Panneau de verre sombre à bordure dorée (accent : couleur d'un liseré en haut)."""
        r = dp(14)
        Color(0, 0, 0, 0.4)
        RoundedRectangle(pos=(x + dp(2), y - dp(4)), size=(w, h), radius=[r])
        Color(0.04, 0.05, 0.13, 0.90)
        RoundedRectangle(pos=(x, y), size=(w, h), radius=[r])
        for k in range(9):                                           # reflet doux en haut du panneau (dégradé)
            Color(0.22, 0.26, 0.5, 0.20 * (1 - k / 9.0))
            Rectangle(pos=(x + dp(3), y + h - dp(4) - (k + 1) * h * 0.045), size=(w - dp(6), h * 0.045))
        if accent:
            Color(accent[0], accent[1], accent[2], 0.9)
            RoundedRectangle(pos=(x + dp(14), y + h - dp(4)), size=(w - dp(28), dp(3)), radius=[dp(1.5)])
        if hot:
            Color(1, 0.88, 0.35, 0.22)
            Line(rounded_rectangle=(x - dp(2), y - dp(2), w + dp(4), h + dp(4), r + dp(2)), width=dp(4))
        Color(1, 0.86, 0.45, 0.95 if hot else 0.45)
        Line(rounded_rectangle=(x, y, w, h, r), width=dp(2.0 if hot else 1.2))

    def header(self, W, H, title, sub=None):
        """Bandeau de titre commun à tous les menus."""
        hh = dp(56)
        top = H - hh
        Color(0.02, 0.03, 0.08, 0.82)
        Rectangle(pos=(0, top), size=(W, hh))
        for k in range(5):
            Color(0.02, 0.03, 0.08, 0.28 - k * 0.055)
            Rectangle(pos=(0, top - dp(2) * (k + 1)), size=(W, dp(2)))
        Color(*GOLD, 0.7)
        Rectangle(pos=(0, top - dp(1)), size=(W, dp(1.6)))
        ty = H - hh / 2 + (dp(6) if sub else 0)
        tw, _ = text(title, W / 2, ty, dp(22), GOLD)
        if sub:
            text(sub, W / 2, H - hh / 2 - dp(14), dp(10.5), (0.82, 0.88, 1, 1), bold=False)
        for sg in (-1, 1):
            ox = W / 2 + sg * (tw / 2 + dp(22))
            Color(*GOLD, 0.9)
            Triangle(points=[ox - dp(5), ty, ox, ty + dp(5), ox + dp(5), ty, ox, ty - dp(5)][:0] or [ox - dp(5), ty, ox, ty + dp(5), ox, ty - dp(5)])
            Triangle(points=[ox + dp(5), ty, ox, ty + dp(5), ox, ty - dp(5)])
            Color(*GOLD, 0.45)
            Rectangle(pos=(ox + (dp(10) if sg > 0 else -dp(110)), ty - dp(0.7)), size=(dp(100), dp(1.4)))

    def back_button(self, name, label='Retour'):
        self.button(name, label, dp(54) + dp(52), self.H_now - dp(28), dp(104), dp(34), (0.14, 0.18, 0.34, 1), dp(12), icon_name='back')

    def menu_backdrop(self, W, H, dim=0.0):
        """Décor des menus : la route des rois de nuit, qui respire doucement, avec lucioles et vignette."""
        t = self.t
        self.H_now = H
        sc = max(W / 1612.0, H / 720.0) * (1.04 + 0.014 * math.sin(t * 0.13))
        w, h = 1612.0 * sc, 720.0 * sc
        pic('title_art', (W - w) / 2 + math.sin(t * 0.09) * dp(9), -(h - H) * 0.4, w, h)
        pulse = 0.5 + 0.5 * math.sin(t * 1.4)                       # la Couronne respire
        for k in range(4):
            Color(1, 0.85, 0.4, (0.05 + 0.05 * pulse) * (1 - k / 4.0))
            rr = dp(40 + 34 * k) * (0.9 + 0.2 * pulse)
            Ellipse(pos=(W / 2 - rr, H * 0.585 - rr * 0.8), size=(2 * rr, 1.6 * rr))
        for i in range(30):                                          # lucioles
            ph = (t * 0.045 + i * 0.137) % 1.0
            fx = (i * 97.3) % W + math.sin(t * 0.7 + i * 1.9) * dp(16)
            fy = H * (0.04 + 0.7 * ph)
            Color(1, 0.9, 0.5, math.sin(math.pi * ph) * 0.8)
            sz = dp(2 + (i % 3))
            Ellipse(pos=(fx, fy), size=(sz, sz))
        if dim > 0:
            Color(0.02, 0.02, 0.07, dim)
            Rectangle(pos=(0, 0), size=(W, H))
        for k in range(7):                                           # vignette
            a = 0.30 * (1 - k / 7.0)
            Color(0, 0, 0, a)
            Rectangle(pos=(0, k * dp(8)), size=(W, dp(8)))
            Rectangle(pos=(0, H - (k + 1) * dp(8)), size=(W, dp(8)))
            Rectangle(pos=(k * dp(8), 0), size=(dp(8), H))
            Rectangle(pos=(W - (k + 1) * dp(8), 0), size=(dp(8), H))

    def draw_menu(self, W, H):
        t = self.t
        self.menu_backdrop(W, H, dim=0.05)
        lw = min(W * 0.46, dp(470))
        lh = lw * 202.0 / 928.0
        pic('title_logo', W / 2 - lw / 2, H - lh - dp(12) + math.sin(t * 0.8) * dp(2), lw, lh)
        # colonne de boutons à gauche : le décor reste visible à droite
        bw, bh, gap = dp(246), dp(48), dp(11)
        cx = dp(54) + bw / 2 + dp(14)
        saves = [(i, sv) for i, sv in enumerate(self.store.list()) if sv]
        items = []
        if saves:
            i, sv = max(saves, key=lambda p: p[1].get('updated', 0))
            nxt = S.next_mission(sv)
            sub = 'Campagne terminée' if nxt is None else 'Emplacement %d : mission %s' % (i + 1, nxt)
            items.append(('cont', 'Continuer', 'play', (0.15, 0.5, 0.28, 1), sub))
        items += [('newcamp', 'Nouvelle campagne', 'crown', (0.62, 0.42, 0.1, 1), None),
                  ('loadcamp', 'Charger campagne', 'folder', (0.18, 0.32, 0.58, 1), None),
                  ('pvp', 'Partie PVP', 'swords', (0.5, 0.18, 0.2, 1), None)]
        y = H - lh - dp(34) - bh / 2
        for name, label, ic, col, sub in items:
            self.button(name, label, cx, y, bw, bh, col, dp(15.5), icon_name=ic, sub=sub)
            y -= bh + gap
        # petits boutons ronds en bas à droite
        r = dp(21)
        x0 = W - dp(30) - r
        for k, (nm, ic, lab) in enumerate((('log', 'log', 'Journal'), ('settings', 'gear', 'Réglages'), ('help', 'help', 'Aide'))):
            self.round_button(nm, ic, x0 - k * (2 * r + dp(18)), dp(52), r, lab)
        text('Jalon %s' % C.VERSION, dp(54) + dp(10), dp(18), dp(9), (0.8, 0.85, 1, 0.8), anchor='l', bold=False)

    def draw_select(self, W, H):
        self.menu_backdrop(W, H, dim=0.5)
        self.header(W, H, 'Choisissez votre peuple', 'Puis touchez un héros pour %s' % ('préparer la partie à deux' if self.mp_role else 'lancer la partie'))
        self.back_button('sback')
        M = dp(54)
        nf = len(C.FACTION_ORDER)
        fw, fg, fh = min(dp(190), (W - M - dp(40) - dp(10) * (nf - 1)) / nf), dp(10), dp(46)
        fx0 = M + (W - M - (nf * fw + (nf - 1) * fg)) / 2
        fy = H - dp(56) - dp(14) - fh
        for i, fac in enumerate(C.FACTION_ORDER):
            x = fx0 + i * (fw + fg)
            on = self.sel_fac == fac
            self.card(x, fy, fw, fh, hot=on, accent=SPARK.get(fac) if on else None)
            pic('em_' + fac, x + dp(8), fy + dp(6), dp(34), dp(34))
            text(C.FACTIONS[fac]['name'], x + dp(48), fy + fh / 2, dp(12.5), GOLD if on else (0.85, 0.9, 1, 1), anchor='l')
            self.reg('fac_' + fac, 'r', x, fy, fw, fh)
        heroes = C.HEROES[self.sel_fac]
        gap = dp(14)
        cw = min(dp(300), (W - M - dp(40) - 2 * gap) / 3)
        x0 = M + (W - M - (3 * cw + 2 * gap)) / 2
        y0 = dp(16)
        tr = C.FACTIONS[self.sel_fac]['trait']
        bh = dp(26)
        by = fy - dp(8) - bh
        Color(0, 0, 0, 0.35)
        Rectangle(pos=(fx0, by), size=(W - M - 2 * (fx0 - M), bh))
        text('Don : %s' % tr['name'], fx0 + dp(10), by + bh / 2, dp(11.5), SPARK.get(self.sel_fac, GOLD), anchor='l')
        text(tr['desc'], fx0 + dp(150), by + bh / 2, dp(9.5), (0.9, 0.95, 1, 1), anchor='l', bold=False)
        ch = by - dp(10) - y0
        acc = SPARK.get(self.sel_fac, (1, 0.85, 0.4))
        for i, hd in enumerate(heroes):
            x = x0 + i * (cw + gap)
            self.card(x, y0, cw, ch, accent=acc)
            pic('ic_%s_%s_0' % (self.sel_fac, hd['icon']), x + dp(8), y0 + ch - dp(96), dp(88), dp(88))
            text(hd['name'], x + dp(104), y0 + ch - dp(30), dp(18), GOLD, anchor='l')
            text(hd['role'], x + dp(104), y0 + ch - dp(52), dp(11), (0.8, 0.9, 1, 1), anchor='l', bold=False)
            text('%s - %d PV' % ('mêlée' if hd['rng'] <= 60 else 'à distance', hd['hp']), x + dp(104), y0 + ch - dp(70), dp(10.5), (0.7, 0.9, 0.7, 1), anchor='l', bold=False)
            text(hd['blurb'], x + dp(14), y0 + ch - dp(112), dp(9.5), (0.9, 0.93, 1, 1), anchor='l', bold=False, wrap=cw - dp(28), halign='left')
            yy = y0 + dp(100)
            for sp in list(hd['spells']) + [hd['ultimate']]:
                pic(sp['icon'], x + dp(14), yy - dp(10), dp(20), dp(20))
                ult = sp is hd['ultimate']
                text(sp['name'] + (' (ultime)' if ult else ''), x + dp(42), yy, dp(9.5), (1, 0.85, 0.4, 1) if ult else (1, 1, 1, 1), anchor='l', bold=False)
                yy -= dp(19)
            pulse = 0.55 + 0.35 * math.sin(self.t * 3 + i)
            Color(1, 0.86, 0.45, 0.25)
            Rectangle(pos=(x + dp(14), y0 + dp(34)), size=(cw - dp(28), dp(1)))
            icon('play', x + cw / 2 - dp(52), y0 + dp(17), dp(13), (0.7, 1, 0.75, pulse))
            text('Choisir ce héros', x + cw / 2 + dp(6), y0 + dp(17), dp(11.5), (0.7, 1, 0.75, pulse))
            self.reg('pick_%d' % i, 'r', x, y0, cw, ch)

    # ---- réglages
    def draw_settings(self, W, H):
        self.menu_backdrop(W, H, dim=0.5)
        self.header(W, H, 'Réglages', 'Enregistrés automatiquement')
        self.back_button('setback')
        pr = self.prefs
        M = dp(54)
        cw, ch = min(dp(680), W - M - dp(60)), dp(300)
        x = M + (W - M - cw) / 2
        y = (H - dp(56) - ch) / 2 + dp(6)
        self.card(x, y, cw, ch, accent=GOLD)
        lx = x + dp(28)
        rx = x + cw * 0.46

        def row(label, ic, yy):
            icon(ic, lx + dp(10), yy, dp(20), (1, 0.86, 0.45, 0.9))
            text(label, lx + dp(34), yy, dp(14), (0.92, 0.96, 1, 1), anchor='l')

        def vol(name, label, ic, value, yy):
            row(label, ic, yy)
            self.button(name + '-', '-', rx + dp(18), yy, dp(36), dp(32), (0.16, 0.24, 0.46, 1), dp(18))
            for i in range(10):
                rrect(rx + dp(44) + i * dp(16), yy - dp(11), dp(12), dp(22), (0.95, 0.8, 0.3, 1) if i < value else (0.13, 0.16, 0.28, 1), dp(3))
            self.button(name + '+', '+', rx + dp(44) + 10 * dp(16) + dp(26), yy, dp(36), dp(32), (0.16, 0.24, 0.46, 1), dp(18))

        vol('mus', 'Musique', 'music', pr.d['music'], y + ch - dp(52))
        vol('sfx', 'Effets sonores', 'speaker', pr.d['sfx'], y + ch - dp(112))
        row('Vitesse des dialogues', 'log', y + ch - dp(172))
        for i, nm in enumerate(('Lent', 'Normal', 'Rapide')):
            self.button('dl%d' % i, nm, rx + dp(48) + i * dp(98), y + ch - dp(172), dp(90), dp(32), (0.16, 0.24, 0.46, 1), dp(12.5), on=pr.d['dialog'] == i)
        row('Effets visuels', 'gear', y + ch - dp(232))
        for i, (nm, nmv) in enumerate((('Complets', 'fxf'), ('Réduits', 'fxr'))):
            self.button(nmv, nm, rx + dp(63) + i * dp(128), y + ch - dp(232), dp(120), dp(32), (0.16, 0.24, 0.46, 1), dp(12.5), on=pr.d['fx_full'] == (nmv == 'fxf'))

    def draw_net_badge(self, W, H, x, y):
        label, lvl, rtt = self.net.quality()
        col = ((1, 0.3, 0.25), (1, 0.55, 0.25), (1, 0.85, 0.3), (0.4, 0.95, 0.45))[lvl]
        Color(*col, 1)
        Ellipse(pos=(x, y - dp(1)), size=(dp(8), dp(8)))
        text('%s%s' % (label, '' if rtt is None else ' %d ms' % int(rtt)), x + dp(12), y + dp(3), dp(9.5), (*col, 1), anchor='l',
             bold=False)
        if lvl == 0:
            text('Connexion instable...', W / 2, H * 0.58, dp(20), (1, 0.45, 0.35, 0.6 + 0.4 * abs(math.sin(self.t * 4))))
            text('La partie reprend dès que le réseau revient.', W / 2, H * 0.58 - dp(22), dp(11), (1, 0.85, 0.75, 1), bold=False)

    # ---- partie PVP
    def draw_pvp(self, W, H):
        self.menu_backdrop(W, H, dim=0.42)
        self.header(W, H, 'Partie PVP', 'Affrontez une intelligence artificielle ou un autre joueur')
        self.back_button('pback')
        cw, ch, gap = min(dp(330), (W - dp(190)) / 2), dp(262), dp(26)
        x0 = dp(54) + (W - dp(54) - (2 * cw + gap)) / 2
        y0 = (H - dp(56) - ch) / 2 + dp(4)
        for k in range(2):
            x = x0 + k * (cw + gap)
            self.card(x, y0, cw, ch, accent=(0.35, 0.8, 0.45) if k == 0 else (0.95, 0.7, 0.3))
            cx = x + cw / 2
            Color(0.1, 0.13, 0.28, 1)
            Ellipse(pos=(cx - dp(27), y0 + ch - dp(78)), size=(dp(54), dp(54)))
            Color(1, 0.86, 0.45, 0.7)
            Line(circle=(cx, y0 + ch - dp(51), dp(27)), width=dp(1.3))
            if k == 0:
                icon('crown', cx, y0 + ch - dp(51), dp(32))
                text("Contre l'ordinateur", cx, y0 + ch - dp(98), dp(17), GOLD)
                text("Un adversaire contrôlé par le jeu.\nChoisissez sa force :", cx, y0 + ch - dp(128), dp(10.5), (0.85, 0.9, 1, 1), bold=False, wrap=cw - dp(40))
                for i in range(3):
                    self.button('d%d' % i, DIFF_NAMES[i], cx + (i - 1) * dp(92), y0 + dp(96), dp(84), dp(30),
                                (0.16, 0.24, 0.46, 1), dp(11.5), on=self.diff == i)
                self.button('vscpu', 'Jouer', cx, y0 + dp(40), cw - dp(40), dp(44), (0.16, 0.5, 0.28, 1), dp(17), icon_name='play')
            else:
                icon('phone', cx - dp(7), y0 + ch - dp(51), dp(28))
                icon('wifi', cx + dp(9), y0 + ch - dp(51), dp(22))
                text('Contre un joueur', cx, y0 + ch - dp(98), dp(17), GOLD)
                text("Deux téléphones sur le même Wi-Fi (ou en partage de connexion). Parties à armes égales.", cx, y0 + ch - dp(138), dp(10.5),
                     (0.85, 0.9, 1, 1), bold=False, wrap=cw - dp(40))
                self.button('vsplayer', 'Créer ou rejoindre', cx, y0 + dp(40), cw - dp(40), dp(44), (0.62, 0.42, 0.1, 1), dp(15), icon_name='wifi')

    # ---- partie à deux téléphones
    def mp_backdrop(self, W, H, title):
        self.menu_backdrop(W, H)
        Color(0, 0, 0, 0.62)
        Rectangle(pos=(0, 0), size=(W, H))
        text(title, W / 2, H - dp(32), dp(24), (1, 0.92, 0.55, 1))

    def mp_back(self, name='mpback', label='Retour'):
        self.button(name, label, dp(54) + dp(80), dp(30), dp(150), dp(34), (0.14, 0.18, 0.32, 1), dp(13))

    def draw_mp(self, W, H):
        self.menu_backdrop(W, H, dim=0.42)
        self.header(W, H, 'Contre un joueur', 'Les deux téléphones sur le même Wi-Fi, ou l\'un en partage de connexion')
        self.back_button('mpback')
        cw, ch, gap = min(dp(330), (W - dp(190)) / 2), dp(230), dp(26)
        x0 = dp(54) + (W - dp(54) - (2 * cw + gap)) / 2
        y0 = (H - dp(56) - ch) / 2 + dp(10)
        data = (('Créer une partie', "Vous êtes l'hôte : votre adresse s'affiche et l'autre joueur vous rejoint.", 'crown', 'mphost', 'Créer', (0.16, 0.5, 0.28, 1), (0.35, 0.8, 0.45)),
                ('Rejoindre une partie', "Votre ami a créé une partie : elle apparaît dans la liste, ou tapez son adresse.", 'wifi', 'mpjoin', 'Rejoindre', (0.18, 0.32, 0.58, 1), (0.4, 0.6, 1.0)))
        for k, (title, desc, ic, name, lab, col, acc) in enumerate(data):
            x = x0 + k * (cw + gap)
            self.card(x, y0, cw, ch, accent=acc)
            cx = x + cw / 2
            Color(0.1, 0.13, 0.28, 1)
            Ellipse(pos=(cx - dp(25), y0 + ch - dp(72)), size=(dp(50), dp(50)))
            Color(1, 0.86, 0.45, 0.7)
            Line(circle=(cx, y0 + ch - dp(47), dp(25)), width=dp(1.3))
            icon(ic, cx, y0 + ch - dp(47), dp(30))
            text(title, cx, y0 + ch - dp(92), dp(17), GOLD)
            text(desc, cx, y0 + ch - dp(128), dp(10.5), (0.85, 0.9, 1, 1), bold=False, wrap=cw - dp(40))
            self.button(name, lab, cx, y0 + dp(38), cw - dp(40), dp(42), col, dp(16), icon_name='play')
        if self.mp_msg:
            text(self.mp_msg, W / 2 + dp(27), dp(26), dp(11), (1, 0.6, 0.5, 1), bold=False)

    def draw_mphost(self, W, H):
        self.menu_backdrop(W, H, dim=0.45)
        self.header(W, H, 'Partie créée', "En attente de l'autre joueur")
        self.back_button('mpcancel', 'Annuler')
        cw, ch = min(dp(560), W - dp(190)), dp(250)
        x = dp(54) + (W - dp(54) - cw) / 2
        y = (H - dp(56) - ch) / 2 + dp(4)
        self.card(x, y, cw, ch, hot=True, accent=(0.35, 0.8, 0.45))
        cx = x + cw / 2
        ips = getattr(self, 'mp_ips', None) or ['?']
        text('Votre adresse sur le réseau', cx, y + ch - dp(34), dp(12), (0.85, 0.9, 1, 1), bold=False)
        text('   '.join(ips[:2]), cx, y + ch - dp(78), dp(34), GOLD)
        text("L'autre joueur choisit « Rejoindre une partie » : votre partie apparaît toute seule. Sinon, il tape cette adresse.",
             cx, y + ch - dp(128), dp(10.5), (0.85, 0.9, 1, 1), bold=False, wrap=cw - dp(60))
        ph = (self.t * 1.2) % 1.0                                         # ondes qui rayonnent pendant l'attente
        for k in range(3):
            p = (ph + k / 3.0) % 1.0
            Color(0.5, 0.95, 0.6, (1 - p) * 0.7)
            Line(circle=(cx - dp(86), y + dp(46), dp(6) + dp(22) * p), width=dp(1.6))
        dots = '.' * (1 + int(self.t * 2) % 3)
        text("En attente d'un joueur" + dots, cx + dp(6), y + dp(46), dp(15), (0.7, 0.95, 0.7, 1), bold=False)
        text('Vous : %s' % C.FACTIONS[self.sel_fac]['name'], cx, y + dp(18), dp(10.5), (0.8, 0.88, 1, 1), bold=False)

    def draw_mpjoin(self, W, H):
        self.menu_backdrop(W, H, dim=0.45)
        self.header(W, H, 'Rejoindre une partie')
        self.back_button('mpcancel', 'Annuler')
        M = dp(54)
        top = H - dp(56) - dp(16)
        lw = (W - M - dp(44)) * 0.48
        rw = (W - M - dp(44)) * 0.52 - dp(14)
        ch = top - dp(16)
        lx, rx = M + dp(10), M + dp(10) + lw + dp(14)
        # parties trouvées
        self.card(lx, dp(16), lw, ch, accent=(0.4, 0.6, 1.0))
        text('Parties trouvées', lx + lw / 2, top - dp(24), dp(14), GOLD)
        hosts = self.mp_finder.hosts() if self.mp_finder else []
        if not hosts:
            ph = (self.t * 0.9) % 1.0
            for k in range(3):
                p = (ph + k / 3.0) % 1.0
                Color(0.5, 0.8, 1.0, (1 - p) * 0.6)
                Line(circle=(lx + lw / 2, top - dp(98), dp(8) + dp(26) * p), width=dp(1.5))
            icon('wifi', lx + lw / 2, top - dp(98), dp(26))
            text('Recherche en cours...', lx + lw / 2, top - dp(152), dp(13), (0.7, 0.95, 0.7, 1), bold=False)
            text("Si rien n'apparaît, tapez l'adresse affichée sur l'autre téléphone.", lx + lw / 2, top - dp(184), dp(10), (0.8, 0.85, 0.95, 1), bold=False, wrap=lw - dp(40))
        for i, (ip, name, _port) in enumerate(hosts[:3]):
            self.button('mpj_%d' % i, name, lx + lw / 2, top - dp(66) - i * dp(56), lw - dp(36), dp(48), (0.16, 0.5, 0.28, 1), dp(14),
                        icon_name='play', sub=ip)
        if self.mp_msg:
            text(self.mp_msg, lx + lw / 2, dp(46), dp(10.5), (1, 0.6, 0.5, 1), bold=False, wrap=lw - dp(30))
        # adresse tapée à la main
        self.card(rx, dp(16), rw, ch, accent=(0.95, 0.7, 0.3))
        kx = rx + rw / 2
        text('Adresse manuelle', kx, top - dp(24), dp(14), GOLD)
        fy = top - dp(66)
        rrect(kx - dp(112), fy - dp(18), dp(224), dp(36), (0.02, 0.03, 0.09, 1), dp(8))
        Color(1, 0.86, 0.45, 0.5)
        Line(rounded_rectangle=(kx - dp(112), fy - dp(18), dp(224), dp(36), dp(8)), width=dp(1.1))
        text(self.mp_ip or '192.168.0.12', kx, fy, dp(17), (1, 1, 1, 1) if self.mp_ip else (0.45, 0.5, 0.62, 1))
        keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '.', '0', 'del']
        kh = min(dp(40), (ch - dp(176)) / 4.0 - dp(5))
        for i, k in enumerate(keys):
            self.button('k_' + k, '<' if k == 'del' else k, kx + (i % 3 - 1) * dp(66), fy - dp(46) - (i // 3) * (kh + dp(5)), dp(60), kh,
                        (0.16, 0.24, 0.46, 1), dp(15))
        self.button('mpgo', 'Se connecter', kx, dp(16) + dp(30), rw - dp(40), dp(40), (0.16, 0.5, 0.28, 1), dp(15), icon_name='play')

    def draw_mpconn(self, W, H):
        self.menu_backdrop(W, H, dim=0.45)
        self.header(W, H, 'Connexion')
        self.back_button('mpcancel', 'Annuler')
        cw, ch = min(dp(520), W - dp(190)), dp(190)
        x = dp(54) + (W - dp(54) - cw) / 2
        y = (H - dp(56) - ch) / 2
        self.card(x, y, cw, ch, hot=True, accent=(0.4, 0.6, 1.0))
        cx = x + cw / 2
        dots = '.' * (1 + int(self.t * 2) % 3)
        ph = (self.t * 1.1) % 1.0
        for k in range(3):
            p = (ph + k / 3.0) % 1.0
            Color(0.5, 0.8, 1.0, (1 - p) * 0.6)
            Line(circle=(cx, y + ch - dp(52), dp(8) + dp(26) * p), width=dp(1.5))
        icon('wifi', cx, y + ch - dp(52), dp(26))
        text('Connexion à %s%s' % (self.mp_ip, dots), cx, y + ch - dp(108), dp(17), (0.85, 0.95, 1, 1), bold=False)
        text("Attente de l'hôte : la partie démarre toute seule.", cx, y + dp(34), dp(11.5), (0.8, 0.88, 1, 1), bold=False)

    def draw_mpend(self, W, H):
        self.menu_backdrop(W, H, dim=0.55)
        self.header(W, H, 'Partie interrompue')
        cw, ch = min(dp(520), W - dp(190)), dp(190)
        x = dp(54) + (W - dp(54) - cw) / 2
        y = (H - dp(56) - ch) / 2
        self.card(x, y, cw, ch, hot=True, accent=(1.0, 0.55, 0.3))
        text(self.notice or 'La partie est terminée.', x + cw / 2, y + ch - dp(62), dp(15), (1, 0.85, 0.5, 1), wrap=cw - dp(60))
        self.button('mpmenu', 'Retour au menu', x + cw / 2, y + dp(44), dp(240), dp(44), (0.16, 0.24, 0.5, 1), dp(15), icon_name='back')

    # ---- emplacements de sauvegarde (nouvelle campagne / charger campagne)
    def draw_slots(self, W, H, mode, y_top):
        saves = self.store.list()
        gap, M = dp(14), dp(54)
        cw = min(dp(290), (W - M - dp(34) - 2 * gap) / 3)
        ch = max(dp(170), min(dp(232), y_top - dp(24)))
        x0 = M + (W - M - (3 * cw + 2 * gap)) / 2
        y0 = max(dp(20), y_top - ch)
        for i, sv in enumerate(saves):
            x = x0 + i * (cw + gap)
            cx = x + cw / 2
            nxt = S.next_mission(sv) if sv else None
            fac = K.CHAPTERS[K.MISSION_BY_ID[nxt]['chapter'] - 1]['fac'] if nxt else 'kingdom'
            acc = SPARK.get(fac, (1, 0.85, 0.4)) if sv else None
            self.card(x, y0, cw, ch, hot=(mode == 'new' and sv is None), accent=acc)
            text('EMPLACEMENT %d' % (i + 1), x + dp(14), y0 + ch - dp(20), dp(10), (0.8, 0.85, 1, 1), anchor='l', bold=False)
            if sv is None:
                Color(1, 0.86, 0.45, 0.35)
                Line(rounded_rectangle=(x + dp(14), y0 + dp(14), cw - dp(28), ch - dp(48), dp(10)), width=dp(1.2), dash_length=dp(5), dash_offset=dp(4)) if False else None
                icon('plus', cx, y0 + ch / 2 + dp(6), dp(40), (1, 0.86, 0.45, 0.55))
                text('Emplacement libre', cx, y0 + ch / 2 - dp(28), dp(12), (0.8, 0.85, 1, 1), bold=False)
                if mode == 'new':
                    text('Toucher pour commencer', cx, y0 + dp(26), dp(11), (0.7, 0.95, 0.7, 1))
            else:
                pic('em_' + fac, x + dp(12), y0 + ch - dp(98), dp(66), dp(66))
                md = K.MISSION_BY_ID[nxt] if nxt else None
                text(('Mission %s' % nxt) if nxt else 'Campagne terminée', x + dp(86), y0 + ch - dp(52), dp(14), GOLD, anchor='l')
                text(md['title'] if md else 'Bravo !', x + dp(86), y0 + ch - dp(74), dp(11), (1, 1, 1, 1), anchor='l', bold=False, wrap=cw - dp(100), halign='left')
                n, tot = len(sv['done']), len(K.ORDER)
                bar(x + dp(14), y0 + dp(86), cw - dp(28), dp(9), n / float(tot), acc + (1,) if acc else (1, 0.8, 0.3, 1), (0.02, 0.03, 0.08, 0.9))
                text('%d / %d missions' % (n, tot), x + dp(14), y0 + dp(70), dp(10), (0.85, 0.9, 1, 1), anchor='l', bold=False)
                dcol = ((0.5, 0.95, 0.55), (1, 0.85, 0.4), (1, 0.5, 0.4))[sv['diff']]
                text(DIFF_NAMES[sv['diff']], x + cw - dp(14), y0 + dp(70), dp(10.5), (*dcol, 1), anchor='r')
                if sv.get('updated'):
                    text(time.strftime('%d/%m %H:%M', time.localtime(sv['updated'])), x + dp(14), y0 + dp(50), dp(9), (0.65, 0.72, 0.9, 1), anchor='l', bold=False)
                if mode == 'new':
                    text('Toucher pour écraser', cx, y0 + dp(22), dp(10.5), (1, 0.55, 0.5, 1), bold=False)
            self.reg('sv_%d' % i, 'r', x, y0, cw, ch)
            if mode == 'load' and sv:
                self.button('sd_%d' % i, 'Supprimer', cx, y0 + dp(26), cw - dp(40), dp(30), (0.5, 0.17, 0.17, 1), dp(11), icon_name='trash')

    def draw_newcamp(self, W, H):
        self.menu_backdrop(W, H, dim=0.45)
        self.header(W, H, 'Nouvelle campagne', '1. Difficulté      2. Emplacement')
        self.back_button('nback')
        M = dp(54)
        top = H - dp(56) - dp(12)
        cw = min(dp(640), W - M - dp(60))
        x = M + (W - M - cw) / 2
        self.card(x, top - dp(86), cw, dp(86))
        for i in range(3):
            self.button('nd%d' % i, DIFF_NAMES[i], x + cw / 2 + (i - 1) * dp(124), top - dp(26), dp(114), dp(34), (0.16, 0.24, 0.46, 1), dp(13), on=self.new_diff == i)
        desc = ("Un ennemi indulgent : idéal pour suivre l'histoire.",
                "Dès l'acte II : vagues plus nombreuses (+20 %) et héros adverse plus fort.",
                "Dès l'acte II : vagues +40 %, héros et économie adverses renforcés.")
        text(desc[self.new_diff], x + cw / 2, top - dp(66), dp(10.5), (0.75, 0.95, 0.75, 1), bold=False, wrap=cw - dp(30))
        self.draw_slots(W, H, 'new', top - dp(100))

    def draw_loadcamp(self, W, H):
        self.menu_backdrop(W, H, dim=0.45)
        self.header(W, H, 'Charger campagne', 'Choisissez la sauvegarde à reprendre')
        self.back_button('lcback')
        self.draw_slots(W, H, 'load', H - dp(56) - dp(26))
        if not any(self.store.list()):
            text("Aucune sauvegarde : commencez par « Nouvelle campagne ».", W / 2 + dp(27), dp(40), dp(12), (1, 0.85, 0.4, 1), bold=False)

    def draw_confirm(self, W, H):
        c = self.confirm or {}
        self.menu_backdrop(W, H, dim=0.6)
        cw, ch = min(dp(470), W - dp(100)), dp(210)
        x = dp(54) + (W - dp(54) - cw) / 2
        y = (H - ch) / 2
        self.card(x, y, cw, ch, hot=True, accent=(1.0, 0.45, 0.35))
        cx = x + cw / 2
        if c.get('kind') == 'delete':
            text('Supprimer la sauvegarde ?', cx, y + ch - dp(40), dp(19), (1, 0.6, 0.55, 1))
            text("Emplacement %d : la progression sera perdue." % (c.get('slot', 0) + 1), cx, y + ch - dp(86), dp(12), (0.9, 0.93, 1, 1), bold=False, wrap=cw - dp(50))
        else:
            text("Écraser la sauvegarde ?", cx, y + ch - dp(40), dp(19), (1, 0.6, 0.55, 1))
            text("L'emplacement %d sera remplacé par une nouvelle campagne (%s)." % (c.get('slot', 0) + 1, DIFF_NAMES[self.new_diff]),
                 cx, y + ch - dp(86), dp(12), (0.9, 0.93, 1, 1), bold=False, wrap=cw - dp(50))
        self.button('cfno', 'Annuler', cx - dp(105), y + dp(42), dp(180), dp(44), (0.14, 0.18, 0.34, 1), dp(15), icon_name='back')
        self.button('cfyes', 'Confirmer', cx + dp(105), y + dp(42), dp(180), dp(44), (0.6, 0.18, 0.18, 1), dp(15))

    # ---- campagne : progression linéaire (du premier au dernier chapitre)
    def draw_campaign(self, W, H):
        self.menu_backdrop(W, H, dim=0.55)
        sv = self.camp or dict(diff=0, done=[])
        nxt = S.next_mission(sv)
        self.header(W, H, 'La Couronne fêlée', 'Emplacement %d  -  %s  -  %d / %d missions' % ((self.slot or 0) + 1, DIFF_NAMES[sv['diff']], len(sv['done']), len(K.MISSIONS)))
        self.back_button('cback', 'Menu')
        n = len(K.CHAPTERS)
        gap, M = dp(10), dp(54)
        top = H - dp(56) - dp(10)
        bottom = dp(62)
        cw = (W - M - dp(24) - gap * (n - 1)) / n
        ch = top - bottom
        x0 = M + dp(8)
        for i, chap in enumerate(K.CHAPTERS):
            x = x0 + i * (cw + gap)
            acc = SPARK.get(chap['fac'], GOLD)
            self.card(x, bottom, cw, ch, accent=acc)
            pic('em_' + chap['fac'], x + dp(8), bottom + ch - dp(52), dp(40), dp(40))
            text(chap['era'].split(' - ')[0].upper(), x + dp(54), bottom + ch - dp(20), dp(9), (0.8, 0.85, 1, 1), anchor='l', bold=False)
            text(chap['title'], x + dp(54), bottom + ch - dp(38), dp(12.5), GOLD, anchor='l', wrap=cw - dp(62), halign='left')
            ids = [m['id'] for m in K.MISSIONS if m['chapter'] == chap['id']]
            area_top = bottom + ch - dp(64)
            rh = (area_top - bottom - dp(8)) / float(len(ids))
            for j, mid in enumerate(ids):
                md = K.MISSION_BY_ID[mid]
                done, cur = mid in sv['done'], mid == nxt
                cy = area_top - rh * (j + 0.5)
                nx = x + dp(20)
                if j < len(ids) - 1:                                   # fil qui relie les étapes
                    Color(*((0.4, 0.9, 0.5, 0.7) if done else (0.5, 0.55, 0.7, 0.35)))
                    Rectangle(pos=(nx - dp(1), cy - rh), size=(dp(2), rh))
                if cur:
                    Color(1, 0.86, 0.4, 0.14)
                    RoundedRectangle(pos=(x + dp(6), cy - rh * 0.46), size=(cw - dp(12), rh * 0.92), radius=[dp(8)])
                    Color(1, 0.86, 0.4, 0.85)
                    Line(rounded_rectangle=(x + dp(6), cy - rh * 0.46, cw - dp(12), rh * 0.92, dp(8)), width=dp(1.4))
                    self.reg('ccont', 'r', x + dp(6), cy - rh * 0.46, cw - dp(12), rh * 0.92)
                nr = dp(8.5)
                if done:
                    Color(0.3, 0.75, 0.42, 1)
                    Ellipse(pos=(nx - nr, cy - nr), size=(2 * nr, 2 * nr))
                    Color(1, 1, 1, 1)
                    Line(points=[nx - nr * 0.45, cy, nx - nr * 0.1, cy - nr * 0.38, nx + nr * 0.5, cy + nr * 0.4], width=dp(1.7))
                elif cur:
                    Color(1, 0.86, 0.4, 0.3 + 0.25 * math.sin(self.t * 4))
                    Ellipse(pos=(nx - nr * 1.5, cy - nr * 1.5), size=(nr * 3, nr * 3))
                    Color(1, 0.86, 0.4, 1)
                    Ellipse(pos=(nx - nr, cy - nr), size=(2 * nr, 2 * nr))
                    Color(0.15, 0.1, 0.02, 1)
                    Triangle(points=[nx - nr * 0.3, cy - nr * 0.45, nx - nr * 0.3, cy + nr * 0.45, nx + nr * 0.5, cy])
                else:
                    Color(0.35, 0.4, 0.55, 0.8)
                    Line(circle=(nx, cy, nr), width=dp(1.3))
                if done or cur:
                    text(md['title'], x + dp(36), cy + dp(7), dp(10.5), (1, 1, 1, 1) if cur else (0.85, 0.95, 0.88, 1), anchor='l', bold=cur,
                         wrap=cw - dp(46), halign='left')
                    text('%s  -  %s' % (mid, md['year']), x + dp(36), cy - dp(8), dp(8.5), (0.75, 0.82, 1, 1), anchor='l', bold=False, wrap=cw - dp(46), halign='left')
                else:
                    text('Mission %s' % mid, x + dp(36), cy, dp(10), (0.5, 0.55, 0.7, 1), anchor='l', bold=False)
        if nxt:
            self.button('ccont', 'Continuer' if sv['done'] else 'Commencer', W - dp(28) - dp(110), dp(31), dp(220), dp(44), (0.16, 0.5, 0.28, 1), dp(16), icon_name='play')
        else:
            text('Campagne terminée !', W - dp(28) - dp(110), dp(31), dp(16), GOLD)

    def draw_brief(self, W, H):
        md = K.MISSION_BY_ID[self.brief_id]
        ch = K.CHAPTERS[md['chapter'] - 1]
        self.menu_backdrop(W, H, dim=0.5)
        bw, bh = min(W - dp(120), dp(660)), dp(330)
        x, y = dp(54) + (W - dp(54) - bw) / 2, (H - bh) / 2
        self.card(x, y, bw, bh, hot=True, accent=SPARK.get(ch['fac'], GOLD))
        pic('em_' + ch['fac'], x + dp(18), y + bh - dp(84), dp(64), dp(64))
        text('%s - %s' % (md['id'], md['title']), x + dp(96), y + bh - dp(36), dp(21), GOLD, anchor='l')
        text('%s  -  Chapitre %d : %s' % (md['year'], ch['id'], ch['title']), x + dp(96), y + bh - dp(60), dp(11), (0.8, 0.88, 1, 1), anchor='l', bold=False)
        hero = C.HEROES[md['fac']][md['hero']]
        text('Vous jouez : %s (%s)  -  Adversaire : %s' % (hero['name'], C.FACTIONS[md['fac']]['name'], C.FACTIONS[md['enemy']]['name']),
             x + dp(22), y + bh - dp(108), dp(11.5), (1, 1, 1, 1), anchor='l')
        text(md['intro'][0][1], x + dp(22), y + bh - dp(176), dp(10.5), (0.9, 0.93, 1, 1), anchor='l', bold=False, wrap=bw - dp(44), halign='left')
        text('Vous allez apprendre :', x + dp(22), y + dp(108), dp(11), (1, 0.85, 0.4, 1), anchor='l')
        text(md['teach'], x + dp(22), y + dp(84), dp(13), (0.7, 1, 0.75, 1), anchor='l')
        self.button('bback', 'Retour', x + bw / 2 - dp(100), y + dp(36), dp(150), dp(42), (0.14, 0.18, 0.34, 1), dp(14), icon_name='back')
        self.button('bgo', 'Commencer', x + bw / 2 + dp(100), y + dp(36), dp(170), dp(42), (0.16, 0.5, 0.28, 1), dp(15), icon_name='play')

    def draw_dialog(self, W, H):
        if not self.dlg:
            return
        who, line = self.dlg[min(self.dlg_i, len(self.dlg) - 1)]
        Color(0, 0, 0, 0.35)
        Rectangle(pos=(0, 0), size=(W, H))
        bw = min(W - dp(110), dp(660))
        bh = dp(150)
        x, y = (W + dp(54) - bw) / 2, dp(16)
        rrect(x, y, bw, bh, (0.06, 0.08, 0.17, 0.97), dp(14))
        Color(0.9, 0.75, 0.3, 1)
        Line(rounded_rectangle=(x, y, bw, bh, dp(14)), width=dp(2))
        pic(K.SPEAKERS.get(who, 'i_star'), x + dp(14), y + bh - dp(76), dp(62), dp(62))
        text(who, x + dp(90), y + bh - dp(24), dp(15), K.SPEAKER_COLORS.get(who, (1, 0.9, 0.45, 1)), anchor='l')
        words = line.split(' ')
        shown = int((self.t - self.dlg_t0) * self.dlg_wps) + 1
        done = shown >= len(words)
        text(line if done else ' '.join(words[:shown]), x + dp(90), y + bh - dp(48), dp(11.5), (1, 1, 1, 1), anchor='l',
             bold=False, wrap=bw - dp(110), halign='left')
        text('%d/%d  -  %s' % (self.dlg_i + 1, len(self.dlg), 'Touchez pour continuer' if done else 'Touchez pour tout afficher'),
             x + bw - dp(14), y + dp(14), dp(9), (0.75, 0.85, 1, 1), anchor='r', bold=False)
        self.reg('dlg', 'r', 0, 0, W, H)
        if len(self.dlg) > 1:
            self.button('dskip', 'Passer', x + bw - dp(48), y + bh + dp(18), dp(84), dp(26), (0.14, 0.18, 0.32, 0.95), dp(11))

    def dialog_done(self):
        self.dlg = []
        if self.after_dlg == 'scene' and self.scene:
            self.scene.say_done()
            self.state = 'scene'
            return
        if self.after_dlg == 'mend':
            self.finish_mission()
        else:
            self.state = 'game'

    # ---- cartes d'acte, fin d'acte et résumé
    def draw_card_bg(self, W, H, fac):
        Color(0.02, 0.03, 0.08, 1)
        Rectangle(pos=(0, 0), size=(W, H))
        r, g, b = SPARK.get(fac, (1, 0.85, 0.4))
        for i in range(8):                       # halo de la couleur du peuple, derrière l'emblème
            Color(r, g, b, 0.035)
            d = dp(60) + i * dp(34)
            Ellipse(pos=(W / 2 - d, H * 0.74 - d * 0.7), size=(2 * d, 1.4 * d))
        return r, g, b

    def draw_actcard(self, W, H):
        md = K.MISSION_BY_ID[self.brief_id]
        ch = K.CHAPTERS[md['chapter'] - 1]
        k = self.t - self.card_t0
        fade = lambda d: max(0.0, min(1.0, (k - d) / 0.8))
        r, g, b = self.draw_card_bg(W, H, ch['fac'])
        pic('em_' + ch['fac'], W / 2 - dp(46), H * 0.74 - dp(46), dp(92), dp(92), col=(1, 1, 1, fade(0.0)))
        text('ACTE %s' % ('I', 'II', 'III', 'IV')[ch['id'] - 1], W / 2, H * 0.57, dp(14), (r, g, b, 1), alpha=fade(0.6))
        text(ch['title'], W / 2, H * 0.47, dp(34), (1, 0.92, 0.55, 1), alpha=fade(1.0))
        text(ch['era'].split(' - ')[-1], W / 2, H * 0.385, dp(13), (0.85, 0.9, 1, 1), bold=False, alpha=fade(1.4))
        text(ch['card'], W / 2, H * 0.27, dp(13), (0.9, 0.93, 1, 1), bold=False, wrap=min(W - dp(140), dp(560)), alpha=fade(2.0))
        text('Touchez pour continuer', W / 2, dp(26), dp(10), (0.7, 0.8, 1, 1), bold=False,
             alpha=fade(3.0) * (0.55 + 0.45 * abs(math.sin(self.t * 2.0))))
        self.reg('card', 'r', 0, 0, W, H)

    def draw_actend(self, W, H):
        mid = self.mission.mid
        ch = K.CHAPTERS[K.MISSION_BY_ID[mid]['chapter'] - 1]
        nxt = K.next_id(mid)
        k = self.t - self.card_t0
        fade = lambda d: max(0.0, min(1.0, (k - d) / 0.8))
        r, g, b = self.draw_card_bg(W, H, ch['fac'])
        pic('em_' + ch['fac'], W / 2 - dp(36), H * 0.78 - dp(36), dp(72), dp(72), col=(1, 1, 1, fade(0.0)))
        text("Fin de la campagne" if not nxt else "Fin de l'acte %s" % ('I', 'II', 'III', 'IV')[ch['id'] - 1],
             W / 2, H * 0.60, dp(26), (1, 0.92, 0.55, 1), alpha=fade(0.5))
        text(ch['epilogue'], W / 2, H * 0.43, dp(13), (0.9, 0.93, 1, 1), bold=False, wrap=min(W - dp(140), dp(580)), alpha=fade(1.2))
        if nxt:
            nch = K.CHAPTERS[K.MISSION_BY_ID[nxt]['chapter'] - 1]
            text('À suivre : acte %s, %s' % (('I', 'II', 'III', 'IV')[nch['id'] - 1], nch['title']), W / 2, H * 0.22, dp(14),
                 (r, g, b, 1), alpha=fade(2.4))
        else:
            sv = self.camp or dict(diff=0, done=[])
            text('Difficulté : %s  -  %d missions accomplies' % (DIFF_NAMES[sv['diff']], len(sv['done'])), W / 2, H * 0.25, dp(12),
                 (1, 0.85, 0.4, 1), bold=False, alpha=fade(2.2))
            text("Merci d'avoir parcouru le Chemin des Rois.", W / 2, H * 0.17, dp(13), (0.85, 0.95, 1, 1), alpha=fade(2.8))
        text('Touchez pour continuer', W / 2, dp(24), dp(10), (0.7, 0.8, 1, 1), bold=False,
             alpha=fade(3.2) * (0.55 + 0.45 * abs(math.sin(self.t * 2.0))))
        self.reg('card', 'r', 0, 0, W, H)

    def draw_recap(self, W, H):
        sv = self.camp or dict(diff=0, done=[])
        self.menu_backdrop(W, H, dim=0.5)
        cw, ch = min(dp(600), W - dp(120)), dp(280)
        x = dp(54) + (W - dp(54) - cw) / 2
        y = (H - ch) / 2
        nxt = S.next_mission(sv)
        fac = K.CHAPTERS[K.MISSION_BY_ID[nxt]['chapter'] - 1]['fac'] if nxt else 'kingdom'
        self.card(x, y, cw, ch, hot=True, accent=SPARK.get(fac, GOLD))
        cx = x + cw / 2
        text('Précédemment', cx, y + ch - dp(36), dp(24), GOLD)
        text('Emplacement %d  -  %s  -  %d / %d missions' % ((self.slot or 0) + 1, DIFF_NAMES[sv['diff']], len(sv['done']), len(K.MISSIONS)),
             cx, y + ch - dp(62), dp(10.5), (0.8, 0.88, 1, 1), bold=False)
        text(K.recap_of(sv) or '', cx, y + ch - dp(122), dp(13), (1, 1, 1, 1), bold=False, wrap=cw - dp(70))
        if nxt:
            self.button('rcont', 'Reprendre : mission %s' % nxt, cx - dp(70), y + dp(42), dp(250), dp(46), (0.16, 0.5, 0.28, 1), dp(14), icon_name='play')
            self.button('rprog', 'Progression', cx + dp(140), y + dp(42), dp(138), dp(46), (0.16, 0.24, 0.46, 1), dp(12.5))
        else:
            self.button('rcont', 'Voir la progression', cx, y + dp(42), dp(250), dp(46), (0.16, 0.24, 0.46, 1), dp(14))

    def draw_mend(self, W, H):
        m = self.mission
        win = bool(m and m.won)
        x, y = self.panel(W, H, dp(360), dp(280))
        text('Mission accomplie !' if win else 'Mission échouée', W / 2, y + dp(240), dp(24),
             (0.5, 1, 0.5, 1) if win else (1, 0.5, 0.45, 1))
        if m:
            text('%s - %s' % (m.mid, m.d['title']), W / 2, y + dp(206), dp(12), (0.85, 0.9, 1, 1), bold=False)
        if win:
            nxt = K.next_id(m.mid)
            if nxt:
                self.button('mnext', 'Mission suivante', W / 2, y + dp(145), dp(240), dp(46), (0.2, 0.5, 0.25, 1))
            else:
                text('La Couronne fêlée : fin de la campagne.', W / 2, y + dp(150), dp(12), (1, 0.9, 0.5, 1))
        else:
            self.button('mretry', 'Réessayer', W / 2, y + dp(145), dp(240), dp(46), (0.2, 0.5, 0.25, 1))
        self.button('mmenu', 'Campagne', W / 2, y + dp(82), dp(240), dp(42), (0.16, 0.24, 0.46, 1), dp(14))

    def draw_shop(self, W, H):
        g = self.g
        x, y = self.panel(W, H, dp(580), dp(400))
        text('Boutique', W / 2, y + dp(376), dp(20), (1, 0.92, 0.55, 1))
        text('Or : %d' % int(g.side[self.me].gold), x + dp(560), y + dp(376), dp(14), (1, 0.9, 0.35, 1), anchor='r')
        used = sum(1 for i in g.heroes[self.me].items if i)
        text('Objets portés : %d/%d' % (used, C.INV_SLOTS), x + dp(20), y + dp(376), dp(11), (0.8, 0.85, 0.95, 1),
             anchor='l', bold=False)
        row_h = dp(58)
        yy = y + dp(330)
        for key in C.ITEM_ORDER:
            it = C.ITEMS[key]
            can = g.can_buy(self.me, key)
            rx, ry, rw, rh = x + dp(16), yy - row_h / 2 + dp(4), dp(548), row_h - dp(6)
            rrect(rx, ry, rw, rh, (0.16, 0.24, 0.46, 1) if can else (0.10, 0.12, 0.2, 1), dp(8))
            pic(it['icon'], x + dp(24), yy - dp(20), dp(40), dp(40), col=(1, 1, 1, 1) if can else (1, 1, 1, 0.45))
            text(it['name'] + ('  (consommable)' if it['use'] else '  (permanent)'), x + dp(74), yy + dp(12), dp(12),
                 (1, 1, 1, 1) if can else (0.7, 0.75, 0.85, 1), anchor='l')
            text(it['desc'], x + dp(74), yy - dp(8), dp(9.5), (0.88, 0.92, 1, 1) if can else (0.6, 0.65, 0.75, 1),
                 anchor='l', bold=False, wrap=dp(400), halign='left')
            text('%d or' % it['cost'], x + dp(552), yy, dp(14), (1, 0.9, 0.35, 1) if can else (0.6, 0.5, 0.35, 1),
                 anchor='r')
            self.reg('buy_' + key, 'r', rx, ry, rw, rh)
            yy -= row_h
        self.button('sclose', 'Fermer', W / 2, y + dp(28), dp(180), dp(38), (0.16, 0.24, 0.46, 1), dp(14))

    def draw_pause(self, W, H):
        x, y = self.panel(W, H, dp(300), dp(310))
        text('Pause', W / 2, y + dp(275), dp(24), (1, 0.92, 0.55, 1))
        self.button('resume', 'Reprendre', W / 2, y + dp(220), dp(220), dp(46), (0.2, 0.5, 0.25, 1))
        self.button('phelp', 'Aide', W / 2, y + dp(165), dp(220), dp(42), (0.16, 0.24, 0.46, 1), dp(14))
        self.button('plog', 'Journal d\'erreurs', W / 2, y + dp(110), dp(220), dp(42), (0.16, 0.24, 0.46, 1), dp(14))
        self.button('quit', 'Quitter la partie', W / 2, y + dp(55), dp(220), dp(42), (0.5, 0.18, 0.15, 1), dp(14))

    def draw_end(self, W, H):
        g = self.g
        win = g.winner == self.me
        x, y = self.panel(W, H, dp(340), dp(270))
        text('Victoire !' if win else 'Défaite', W / 2, y + dp(228), dp(30),
             (0.5, 1, 0.5, 1) if win else (1, 0.5, 0.45, 1))
        m, s = divmod(int(g.time), 60)
        text('Durée : %d min %02d s' % (m, s), W / 2, y + dp(188), dp(14), (0.9, 0.95, 1, 1), bold=False)
        text('Ennemis vaincus : %d  -  Héros niveau %d' % (g.kills[self.me], g.heroes[self.me].level), W / 2, y + dp(166), dp(14),
             (0.9, 0.95, 1, 1), bold=False)
        if not self.net:
            self.button('again', 'Rejouer', W / 2, y + dp(112), dp(220), dp(46), (0.2, 0.5, 0.25, 1))
        elif self.net.lost or self.net.link.closed:
            text("Votre adversaire a quitté la partie.", W / 2, y + dp(112), dp(13), (1, 0.8, 0.5, 1))
        else:
            n = self.net
            lab = 'Revanche proposée...' if n.rematch_me else ('Accepter la revanche' if n.rematch_peer else 'Revanche')
            self.button('rematch', lab, W / 2, y + dp(112), dp(240), dp(46), (0.2, 0.5, 0.25, 1) if not n.rematch_me else (0.3, 0.35, 0.3, 1))
            if n.rematch_peer and not n.rematch_me:
                text("L'adversaire propose une revanche", W / 2, y + dp(146), dp(11), (0.7, 0.95, 0.7, 1), bold=False)
        self.button('emenu', 'Menu', W / 2, y + dp(55), dp(220), dp(42), (0.16, 0.24, 0.46, 1), dp(14))

    def draw_help(self, W, H):
        self.menu_backdrop(W, H, dim=0.82)
        page = self.help_page
        nfp = 5 + len(C.FACTION_ORDER)
        titles = ['commandes', 'progression du héros', 'objets, boutique et camps neutres', 'campagne, jeu à deux et réglages', 'les peuples et leurs dons'] + [
            'sorts : ' + C.FACTIONS[f]['name'] for f in C.FACTION_ORDER]
        self.header(W, H, 'Aide', '%s  (%d/%d)' % (titles[page], page + 1, nfp))
        pages = (
            ['Pouce gauche : déplace le héros dans toutes les directions (monter et descendre permet de contourner ou de viser).',
             'Bouton rouge ATTAQUE : le héros frappe. À l\'arrêt, il frappe tout seul ; maintenez le bouton pour frapper en marchant.',
             'Triangle rouge au-dessus d\'un ennemi : c\'est la cible que votre héros frappe (cercle rouge au sol = à portée). '
             'Les chiffres affichés sont les dégâts de ses coups.',
             'Cartes en haut : produire une unité (appui long = 5). Le chiffre est le coût en or.',
             'Boutons du bas : ordre donné à toute l\'armée. Tenir : reste près de la base. Avancer : attaque. '
             'Retraite : revient à la base. Suivre : reste autour du héros (corps à corps devant, tireurs et catapultes derrière).',
             'Le héros traverse les unités ennemies (ralenti au contact) : il ne peut pas être enfermé. Seule une base ennemie est solide.'],
            ['Le héros gagne de l\'expérience quand des ennemis meurent près de lui (barre bleue sous sa vie). '
             'Niveau maximum : 10. À chaque niveau : +1 point de compétence, plus de vie et de dégâts.',
             'Au début, aucun sort n\'est appris : touchez le + doré d\'un sort pour dépenser un point. '
             'Les petits points sous chaque sort indiquent son niveau.',
             'Un sort passe au niveau 2 avec le niveau de héros 3, et au niveau 3 avec le niveau 5. '
             'Le sort ultime (cercle isolé en haut à gauche des sorts) se débloque au niveau de héros 6.',
             'Le chiffre sur un sort est le nombre de secondes avant de pouvoir le relancer.'],
            ['OBJETS ET BOUTIQUE',
             'Près de votre base, le bouton Boutique apparaît : achetez avec votre or. Le héros porte 3 objets (en haut de l\'écran). '
             'Un objet à bord vert est un consommable : touchez-le pour l\'utiliser. Un objet à bord doré est un bonus permanent.',
             'Potion de soin : 40 % de vie. Cor de guerre : armée proche +25 % de dégâts pendant 10 s. Bottes de vitesse : +15 % de vitesse. '
             'Anneau de force : +20 % de dégâts. Amulette de vie : +25 % de vie.',
             'CAMPS NEUTRES',
             'Des créatures gardent trois camps sur le bord haut du terrain (montez avec la manette). Elles se réveillent quand '
             'votre héros approche, puis attaquent aussi vos unités : amenez votre armée (attitude Suivre) pour les vaincre plus vite. '
             'Les vaincre rapporte de l\'or, de l\'expérience et un objet. Elles reviennent 150 s plus tard.',
             'Le camp du centre est le plus dangereux et le plus rentable. Le héros adverse explore aussi les camps de son côté '
             'pendant que son armée se regroupe.'],
            ['CAMPAGNE',
             'La campagne « La Couronne fêlée » se joue dans l\'ordre : 4 actes, 16 missions. Nouvelle campagne : choisissez la difficulté puis '
             'un emplacement (3 au total). Charger campagne reprend votre sauvegarde, enregistrée après chaque victoire. '
             'Dès l\'acte II, Normal et Difficile renforcent les ennemis ; l\'acte I reste facile pour apprendre.',
             'JEU À DEUX (PARTIE PVP)',
             'Les deux téléphones doivent être sur le même Wi-Fi, ou l\'un en partage de connexion. L\'hôte crée la partie, l\'invité la '
             'rejoint (elle apparaît toute seule, sinon tapez l\'adresse affichée chez l\'hôte). Il n\'y a pas de pause : la partie continue '
             'boutique ou menu ouverts. À la fin, Revanche relance une partie avec les mêmes héros.',
             'RÉGLAGES',
             'Menu, Réglages : volume de la musique et des effets, vitesse des dialogues, effets visuels complets ou réduits '
             '(réduits = téléphone plus lent).'],
            [])  # page 4 : dons des peuples, dessinée à part
        self.back_button('hback')
        self.card(dp(54) + dp(8), dp(74), W - dp(54) - dp(30), H - dp(56) - dp(74) - dp(12))
        if page == 4:
            y = H - dp(56) - dp(34)
            text('Chaque peuple a un don qui change la façon de jouer.', dp(78), y, dp(11), (0.9, 0.95, 1, 1), anchor='l', bold=False)
            y -= dp(34)
            for fac in C.FACTION_ORDER:
                tr = C.FACTIONS[fac]['trait']
                pic('em_' + fac, dp(78), y - dp(22), dp(38), dp(38))
                text('%s : %s' % (C.FACTIONS[fac]['short'], tr['name']), dp(126), y, dp(12.5), SPARK.get(fac, GOLD), anchor='l')
                _, hh = text(tr['desc'], dp(126), y - dp(18), dp(10), (0.9, 0.95, 1, 1), anchor='l', bold=False,
                             wrap=W - dp(210), halign='left')
                y -= max(dp(52), hh + dp(34))
        elif page < 4:
            y = H - dp(56) - dp(34)
            for ln in pages[page]:
                head = ln.isupper()
                if head and y < H - dp(56) - dp(40):
                    y -= dp(8)
                _, hh = text(ln, dp(78), y, dp(11.5) if head else dp(10.5), (1, 0.9, 0.45, 1) if head else (0.9, 0.95, 1, 1),
                             anchor='l', bold=head, wrap=W - dp(150), halign='left')
                y -= hh + dp(8 if head else 7)
        else:
            fac = C.FACTION_ORDER[page - 5]
            colw = (W - dp(54) - dp(110) - 2 * dp(14)) / 3
            for ci, hd in enumerate(C.HEROES[fac]):
                x0 = dp(54) + dp(26) + ci * (colw + dp(14))
                y = H - dp(56) - dp(34)
                text('%s - %s' % (hd['name'], hd['role']), x0, y, dp(12), (1, 0.9, 0.45, 1), anchor='l')
                yy = y - dp(28)
                for sp in list(hd['spells']) + [hd['ultimate']]:
                    ult = sp is hd['ultimate']
                    pic(sp['icon'], x0, yy - dp(15), dp(28), dp(28))
                    text(sp['name'] + (' (ultime)' if ult else ''), x0 + dp(34), yy + dp(2), dp(10.5), anchor='l')
                    text('%ds' % int(sp['cd']), x0 + colw - dp(4), yy + dp(2), dp(9), (0.7, 0.8, 0.95, 1), anchor='r',
                         bold=False)
                    _, hh = text(sp['desc'], x0 + dp(34), yy - dp(13), dp(8.5), (0.88, 0.92, 1, 1), anchor='l',
                                 bold=False, wrap=colw - dp(38), halign='left')
                    yy -= dp(13) + hh + dp(11)
        self.button('hnext', 'Suite' if page < nfp - 1 else 'Retour au début', W / 2 + dp(27), dp(36), dp(200), dp(40), (0.16, 0.5, 0.28, 1), dp(14),
                    icon_name='play')
        for k in range(nfp):                                           # points de pagination
            Color(1, 0.86, 0.45, 1.0 if k == page else 0.28)
            Ellipse(pos=(W / 2 + dp(27) - nfp * dp(7) + k * dp(14) + dp(2), dp(66)), size=(dp(7), dp(7)))

    def draw_log(self, W, H):
        self.menu_backdrop(W, H, dim=0.85)
        self.header(W, H, "Journal d'erreurs")
        text(self.dbg[:110], dp(60), H - dp(56), dp(9), (0.75, 0.85, 1, 0.9), anchor='l', bold=False)
        lines = list(ERRS)
        if not lines:
            lines = ['Aucune erreur enregistrée dans cette session.']
        s = '\n'.join(lines[-9:])
        text(s, dp(60), H - dp(80), dp(10), (0.9, 0.95, 1, 1), anchor='l', bold=False, wrap=W - dp(90),
             halign='left')
        self.button('lback', 'Retour', W / 2 - dp(100), dp(40), dp(160), dp(40), (0.16, 0.24, 0.46, 1), dp(14))
        self.button('lclear', 'Effacer', W / 2 + dp(100), dp(40), dp(160), dp(40), (0.5, 0.18, 0.15, 1), dp(14))

    # -------------------------------------------------------------- touchers (captes au niveau de la fenetre)
    def t_down(self, win, touch):
        return self.down(touch)

    def on_touch_down(self, touch):          # voie de secours : le widget racine recoit aussi les touchers
        return self.down(touch)

    def down(self, touch):
        try:
            if str(getattr(touch, 'button', 'left')).startswith('scroll'):
                return False
            x, y = touch.x, touch.y
            self.tpos[touch.uid] = (x, y)
            name = self.hit_at(x, y)
            self.dbg = 'toucher %d,%d -> %s (zones %d, écran %dx%d)' % (x, y, name, len(self.hit),
                                                                      Window.width, Window.height)
            if name is None:
                return False
            return self.press(name, touch.uid, x, y)
        except Exception:
            log_error('t_down')
            return False

    def press(self, name, uid, x, y):
        self.last_press = (name, self.t)
        g = self.g
        snd = self.app.snd
        st = self.state
        if st == 'menu':
            if name == 'cont':
                snd.play('sfx_click')
                saves = [(i, sv) for i, sv in enumerate(self.store.list()) if sv]
                if saves:
                    self.enter_campaign(max(saves, key=lambda p: p[1].get('updated', 0))[0])
            elif name == 'pvp':
                snd.play('sfx_click')
                self.state = 'pvp'
            elif name == 'newcamp':
                snd.play('sfx_click')
                self.state = 'newcamp'
            elif name == 'loadcamp':
                snd.play('sfx_click')
                self.state = 'loadcamp'
            elif name == 'settings':
                snd.play('sfx_click')
                self.state = 'settings'
            elif name == 'log':
                self.state = 'log'
                self.back_to = 'menu'
            elif name == 'help':
                self.state = 'help'
                self.help_page = 0
                self.back_to = 'menu'
            return True
        if st == 'help':
            if name == 'hback':
                self.state = self.back_to
            elif name == 'hnext':
                self.help_page = (self.help_page + 1) % (5 + len(C.FACTION_ORDER))
            return True
        if st == 'settings':
            pr = self.prefs
            if name in ('mus-', 'mus+'):
                pr.set('music', pr.d['music'] + (1 if name == 'mus+' else -1))
            elif name in ('sfx-', 'sfx+'):
                pr.set('sfx', pr.d['sfx'] + (1 if name == 'sfx+' else -1))
            elif name.startswith('dl') and name[2:].isdigit():
                pr.set('dialog', int(name[2:]))
            elif name in ('fxf', 'fxr'):
                pr.set('fx_full', name == 'fxf')
            elif name == 'setback':
                self.state = 'menu'
                return True
            self.apply_prefs()
            snd.play('sfx_click')
            if name in ('sfx-', 'sfx+'):
                snd.play('sfx_hit_kingdom', 0.7)
            return True
        if st == 'pvp':
            if name.startswith('d') and name[1:].isdigit():
                self.diff = int(name[1:])
                snd.play('sfx_click')
            elif name == 'vscpu':
                snd.play('sfx_click')
                self.mp_role = None
                self.state = 'select'
            elif name == 'vsplayer':
                snd.play('sfx_click')
                self.mp_msg = ''
                self.state = 'mp'
            elif name == 'pback':
                self.state = 'menu'
            return True
        if st == 'mp':
            if name in ('mphost', 'mpjoin'):
                snd.play('sfx_click')
                self.mp_role = 'host' if name == 'mphost' else 'guest'
                self.state = 'select'
            elif name == 'mpback':
                self.state = 'pvp'
            return True
        if st in ('mphost', 'mpjoin', 'mpconn'):
            if name == 'mpcancel':
                self.mp_close()
                self.state = 'mp'
            elif st == 'mpjoin':
                if name.startswith('mpj_'):
                    hosts = self.mp_finder.hosts() if self.mp_finder else []
                    i = int(name[4:])
                    if i < len(hosts):
                        snd.play('sfx_click')
                        self.mp_connect(hosts[i][0])
                elif name.startswith('k_'):
                    k = name[2:]
                    self.mp_ip = self.mp_ip[:-1] if k == 'del' else (self.mp_ip + k)[:15]
                elif name == 'mpgo':
                    parts = self.mp_ip.split('.')
                    if len(parts) == 4 and all(p.isdigit() and int(p) < 256 for p in parts):
                        snd.play('sfx_click')
                        self.mp_connect(self.mp_ip)
                    else:
                        self.mp_msg = 'Adresse incomplète : 4 nombres séparés par des points.'
            return True
        if st == 'mpend':
            if name == 'mpmenu':
                self.to_menu()
            return True
        if st == 'newcamp':
            if name.startswith('nd') and name[2:].isdigit():
                self.new_diff = int(name[2:])
                snd.play('sfx_click')
            elif name.startswith('sv_'):
                slot = int(name[3:])
                snd.play('sfx_click')
                if self.store.load(slot) is None:
                    self.new_campaign(slot)
                else:
                    self.confirm = dict(kind='overwrite', slot=slot, back='newcamp')
                    self.state = 'confirm'
            elif name == 'nback':
                self.state = 'menu'
            return True
        if st == 'loadcamp':
            if name.startswith('sv_'):
                if self.store.load(int(name[3:])):
                    snd.play('sfx_click')
                    self.enter_campaign(int(name[3:]))
            elif name.startswith('sd_'):
                self.confirm = dict(kind='delete', slot=int(name[3:]), back='loadcamp')
                self.state = 'confirm'
            elif name == 'lcback':
                self.state = 'menu'
            return True
        if st == 'confirm':
            c = self.confirm or {}
            if name == 'cfyes':
                if c.get('kind') == 'delete':
                    self.store.delete(c['slot'])
                    self.state = 'loadcamp'
                else:
                    self.new_campaign(c['slot'])
            elif name == 'cfno':
                self.state = c.get('back', 'menu')
            return True
        if st == 'campaign':
            if name == 'ccont' and self.camp:
                nxt = S.next_mission(self.camp)
                if nxt:
                    snd.play('sfx_click')
                    self.brief_id = nxt
                    self.state = 'brief'
            elif name == 'cback':
                self.state = 'menu'
            return True
        if st == 'brief':
            if name == 'bgo':
                snd.play('sfx_click')
                if K.first_of_act(self.brief_id):
                    self.card_t0 = self.t
                    self.state = 'actcard'
                    snd.music('music_story', 0.4)
                else:
                    self.start_mission(self.brief_id)
            elif name == 'bback':
                self.state = 'campaign'
            return True
        if st == 'dialog':
            if name == 'dlg':
                words = len(self.dlg[min(self.dlg_i, len(self.dlg) - 1)][1].split(' '))
                if int((self.t - self.dlg_t0) * self.dlg_wps) + 1 < words:
                    self.dlg_t0 = -1e9                      # premier appui : tout le texte s'affiche
                else:
                    self.dlg_i += 1
                    self.dlg_t0 = self.t
                    if self.dlg_i >= len(self.dlg):
                        self.dialog_done()
            elif name == 'dskip':
                self.dialog_done()
            return True
        if st == 'scene':
            if name == 'sskip':
                snd.play('sfx_click')
                self.skip_scene()
            return True
        if st == 'actcard':
            if name == 'card':
                snd.play('sfx_click')
                self.start_mission(self.brief_id)
            return True
        if st == 'actend':
            if name == 'card':
                snd.play('sfx_click')
                self.state = 'mend'
            return True
        if st == 'recap':
            if name == 'rcont':
                snd.play('sfx_click')
                nxt = S.next_mission(self.camp) if self.camp else None
                if nxt:
                    self.brief_id = nxt
                    self.state = 'brief'
                else:
                    self.state = 'campaign'
            elif name == 'rprog':
                snd.play('sfx_click')
                self.state = 'campaign'
            return True
        if st == 'mend':
            if name == 'mnext':
                nxt = K.next_id(self.mission.mid)
                self.g = None
                self.brief_id = nxt
                self.state = 'brief'
            elif name == 'mretry':
                self.start_mission(self.mission.mid)
            elif name == 'mmenu':
                self.g = None
                self.state = 'campaign'
                self.app.snd.music('music_menu', 0.4)
            return True
        if st == 'select':
            if name.startswith('fac_'):
                self.sel_fac = name[4:]
            elif name.startswith('pick_'):
                self.sel_hero = int(name[5:])
                snd.play('sfx_click')
                if self.mp_role:
                    self.mp_picked()
                else:
                    self.start()
            elif name == 'sback':
                self.state = 'mp' if self.mp_role else 'pvp'
                if self.mp_role:
                    self.mp_role = None
            return True
        if st == 'log':
            if name == 'lback':
                self.state = self.back_to
            elif name == 'lclear':
                del ERRS[:]
                _ERR.clear()
                if self.app:
                    self.app.last_error = ''
            return True
        if st == 'pause':
            if name == 'resume':
                self.state = 'game'
            elif name == 'plog':
                self.state = 'log'
                self.back_to = 'pause'
            elif name == 'phelp':
                self.state = 'help'
                self.help_page = 0
                self.back_to = 'pause'
            elif name == 'quit':
                self.to_menu()
            return True
        if st == 'end':
            if name == 'rematch' and self.net and not self.net.rematch_me and not self.net.link.closed:
                snd.play('sfx_click')
                self.net.request_rematch()
            elif name == 'again':
                self.start()
            elif name == 'emenu':
                self.to_menu()
            return True
        if st == 'shop':
            if name.startswith('buy_'):
                self.act('b', name[4:])
            elif name == 'sclose':
                self.state = 'game'
            return True
        # en partie
        if name == 'shop':
            self.state = 'shop'
            self.roles, self.stick, self.move, self.atk = {}, None, 0.0, False
        elif name.startswith('slot_'):
            self.act('u', int(name[5:]))
            snd.play('sfx_click', 0.5)
        elif name == 'pause':
            self.state = 'pause'
            self.roles, self.stick, self.move, self.atk = {}, None, 0.0, False
        elif name.startswith('card_'):
            kind = name[5:]
            if self.act('q', kind):
                snd.play('sfx_click', 0.5)
            self.hold = (uid, kind, self.t, False)
            self.roles[uid] = 'card'
        elif name.startswith('stance_'):
            self.act('s', name[7:])
            snd.play('sfx_click', 0.5)
        elif name.startswith('learn_'):
            self.act('l', int(name[6:]))
        elif name.startswith('spell_'):
            self.act('c', int(name[6:]))
        elif name == 'atk':
            self.atk = True
            self.roles[uid] = 'atk'
        elif name == 'stickzone' and self.stick is None:
            sl = dp(54)
            ox = max(sl + dp(50), min(sl + dp(250) - dp(50), x))
            self.stick = (uid, ox, y)
            self.roles[uid] = 'stick'
            self.move = 0.0
        return True

    def t_move(self, win, touch):
        return self.move_ev(touch)

    def on_touch_move(self, touch):
        return self.move_ev(touch)

    def move_ev(self, touch):
        try:
            if touch.uid in self.tpos:
                self.tpos[touch.uid] = (touch.x, touch.y)
            if self.roles.get(touch.uid) == 'stick' and self.stick:
                _, ox, oy = self.stick
                v = max(-1.0, min(1.0, (touch.x - ox) / dp(46)))
                if self.mirror:
                    v = -v                                  # terrain en miroir : droite de l'écran = vers la gauche du terrain
                w = max(-1.0, min(1.0, (touch.y - oy) / dp(46)))
                self.move = 0.0 if abs(v) < 0.18 else v
                self.my = 0.0 if abs(w) < 0.18 else w
                return True
        except Exception:
            log_error('t_move')
        return False

    def t_up(self, win, touch):
        return self.up_ev(touch)

    def on_touch_up(self, touch):
        return self.up_ev(touch)

    def up_ev(self, touch):
        try:
            self.tpos.pop(touch.uid, None)
            role = self.roles.pop(touch.uid, None)
            if role == 'stick':
                self.stick = None
                self.move = 0.0
                self.my = 0.0
            elif role == 'atk':
                self.atk = False
            elif role == 'card':
                self.hold = None
            return role is not None
        except Exception:
            log_error('t_up')
        return False

    def on_key(self, win, key, *a):
        try:
            if key == 27:
                if self.state == 'game':
                    self.state = 'pause'
                    self.roles, self.stick, self.move, self.atk = {}, None, 0.0, False
                    return True
                if self.state in ('pause', 'shop'):
                    self.state = 'game'
                    return True
                if self.state in ('log', 'help'):
                    self.state = self.back_to
                    return True
                if self.state == 'select':
                    self.state = 'mp' if self.mp_role else 'pvp'
                    self.mp_role = None
                    return True
                if self.state == 'mp':
                    self.state = 'pvp'
                    return True
                if self.state in ('mphost', 'mpjoin', 'mpconn'):
                    self.mp_close()
                    self.state = 'mp'
                    return True
                if self.state == 'mpend':
                    self.to_menu()
                    return True
                if self.state == 'actcard':
                    self.state = 'brief'
                    return True
                if self.state == 'scene':
                    self.skip_scene()
                    return True
                if self.state == 'actend':
                    self.state = 'mend'
                    return True
                if self.state == 'recap':
                    self.state = 'campaign'
                    return True
                if self.state in ('pvp', 'newcamp', 'loadcamp', 'campaign', 'settings'):
                    self.state = 'menu'
                    return True
                if self.state == 'confirm':
                    self.state = (self.confirm or {}).get('back', 'menu')
                    return True
                if self.state == 'brief':
                    self.state = 'campaign'
                    return True
                if self.state == 'mend':
                    self.g = None
                    self.state = 'campaign'
                    return True
                if self.state == 'dialog':
                    return True
                if self.state == 'end':
                    self.to_menu()
                    return True
        except Exception:
            log_error('on_key')
        return False

    back_to = 'menu'
    help_page = 0
    sel_fac = 'kingdom'
    sel_hero = 0
    new_diff = 1
    scene = None              # scénette en cours (SceneRunner)
    H_now = 720.0
    last_press = None
    scene_intro = None        # scène d'ouverture : état du terrain à rétablir et dialogues à afficher ensuite
    fade_in = 0.0
    me = 0                    # camp du joueur sur CE téléphone (0 = gauche ; 1 = droite pour l'invité en réseau)
    net = None                # session réseau (partie à 2 téléphones)
    mp_role = None            # 'host' ou 'guest' pendant la préparation d'une partie en réseau
    mp_msg = ''
    mp_ip = ''
    notice = ''
    mp_listener = mp_beacon = mp_finder = mp_conn = None
    mp_ips = None


class ChemRoisApp(App):
    title = 'Chemin des Rois'

    def build(self):
        global APP
        APP = self
        self.last_error = ''
        try:
            ExceptionManager.add_handler(_Handler())
        except Exception:
            pass
        self.snd = Snd(os.path.join(self.user_data_dir, 'snd'))
        self.prefs = P.Prefs(os.path.join(self.user_data_dir, 'reglages.json'))
        try:
            Window.clearcolor = (0.04, 0.06, 0.10, 1)
        except Exception:
            pass
        self.view = GameView(self)
        return self.view

    def on_pause(self):
        return True


if __name__ == '__main__':
    ChemRoisApp().run()
