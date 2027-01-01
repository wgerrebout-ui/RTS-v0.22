"""Scénettes en jeu (Python pur, sans Kivy) : un petit scénario de commandes joué sur le terrain, avec caméra, mouvements,
effets, sons, fondus, légendes et dialogues. L'interface (main.py) dessine ce que le lecteur décrit.

Commandes (tuples) :
  ('wait', s)                       attendre
  ('say', qui, texte)               dialogue (bloque jusqu'au toucher)
  ('cam', x, s)                     la caméra glisse pour centrer le terrain en x
  ('follow', 'hero' | None)         la caméra suit le héros
  ('fade', cible, s)                fondu au noir (0 = image, 1 = noir)
  ('tint', (r, g, b, a), s)         teinte de l'image (nuit...)
  ('flash', s)                      éclair blanc qui s'estompe
  ('shake', force)                  secousse de l'écran (0 à 1)
  ('bars', cible, s)                bandes noires de cinéma (0 ou 1)
  ('caption', texte, s)             légende au centre
  ('snd', nom, volume) / ('music', nom)
  ('prop', nom, dict | None)        ajoute, modifie ou retire un décor (flames, crown) ; clés : x, glow, follow
  ('glow', nom, cible, s)           fait varier l'intensité d'un décor
  ('place', qui, x) / ('face', qui, sens) / ('move', qui, x, s)   placer, orienter, déplacer le héros ou un figurant
  ('fx', tuple_moteur)              effet du moteur, ex. ('ring', x, 300, 1, 'buff')
  ('ring_hero', rayon, équipe, style)   anneau autour du héros
  ('spawn', équipe, type, x, nom[, peuple])   figurant (unité immobile) ; peuple force son apparence (ex. 'horde')
  ('kill', qui)                     met l'acteur à terre, avec son effet de mort
  qui = 'hero' (héros du joueur), 'enemy' (héros adverse) ou le nom d'un figurant
  ('clear_units',)                  retire les unités du terrain (le héros reste)
  ('end',)                          fin de la scène
"""
import corridor as C


def ease(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class Tween:
    def __init__(self, a, b, d):
        self.a, self.b, self.d, self.t, self.v = a, b, max(1e-6, d), 0.0, a

    def step(self, dt):
        self.t = min(self.d, self.t + dt)
        self.v = self.a + (self.b - self.a) * ease(self.t / self.d)
        return self.v


class SceneRunner:
    def __init__(self, cmds, g, view_w, cam):
        self.cmds, self.g, self.view_w = list(cmds), g, view_w
        self.i = 0
        self.wait = 0.0
        self.say = None                 # (qui, texte) en attente d'être affiché
        self.waiting_say = False
        self.done = False
        self.cam = cam
        self.cam_tw = None
        self.follow = None
        self.fade = 0.0
        self.fade_tw = None
        self.tint = [0.0, 0.0, 0.0, 0.0]
        self.tint_tw = None
        self.flash = 0.0
        self.shake = 0.0
        self.bars = 0.0
        self.bars_tw = None
        self.caption = None             # [texte, durée, âge]
        self.props = {}
        self.glow_tw = {}
        self.moves = []                 # [acteur, x0, x1, durée, âge]
        self.actors = {}
        self._fx, self._snd = [], []
        self.music = None
        self.t = 0.0

    # -- sorties pour l'interface
    def take_fx(self):
        out, self._fx = self._fx, []
        return out

    def take_snd(self):
        out, self._snd = self._snd, []
        return out

    def take_say(self):
        s, self.say = self.say, None
        return s

    def say_done(self):
        self.waiting_say = False

    def skip(self):
        """Saute la fin de la scène : tout est remis à zéro, l'image finit au noir comme si elle s'était déroulée."""
        self.done = True
        self.fade, self.flash, self.say, self.waiting_say = 1.0, 0.0, None, False

    # -- acteurs
    def actor(self, who):
        if who == 'hero':
            return self.g.heroes[0]
        if who == 'enemy':
            return self.g.heroes[1]
        return self.actors.get(who)

    def _clamp_cam(self, x):
        return max(-60.0, min(C.LENGTH - self.view_w + 60.0, x))

    # -- boucle
    def update(self, dt):
        if self.done:
            return
        self.t += dt
        self.flash = max(0.0, self.flash - dt * 1.4)
        self.shake = max(0.0, self.shake - dt * 1.2)
        if self.fade_tw:
            self.fade = self.fade_tw.step(dt)
        if self.bars_tw:
            self.bars = self.bars_tw.step(dt)
        if self.tint_tw:
            self.tint = [tw.step(dt) for tw in self.tint_tw]
        if self.caption:
            self.caption[2] += dt
            if self.caption[2] > self.caption[1]:
                self.caption = None
        for name, tw in list(self.glow_tw.items()):
            if name in self.props:
                self.props[name]['glow'] = tw.step(dt)
        for mv in list(self.moves):
            who, x0, x1, d, age = mv
            mv[4] = age = min(d, age + dt)
            a = self.actor(who)
            if a is not None:
                a.x = x0 + (x1 - x0) * ease(age / d)
                a.face = 1 if x1 >= x0 else -1
                a.moving = age < d
            if age >= d:
                self.moves.remove(mv)
        for p in self.props.values():
            if p.get('follow'):
                a = self.actor(p['follow'])
                if a is not None:
                    p['x'] = a.x
        # caméra
        if self.cam_tw:
            self.cam = self.cam_tw.step(dt)
            if self.cam_tw.t >= self.cam_tw.d:
                self.cam_tw = None
        elif self.follow:
            h = self.actor(self.follow)
            target = self._clamp_cam(h.x - self.view_w / 2 + h.face * self.view_w * 0.08)
            self.cam += (target - self.cam) * min(1.0, dt * 3.0)
        # commandes
        if self.wait > 0:
            self.wait -= dt
        while not self.done and self.wait <= 0 and not self.waiting_say and self.i < len(self.cmds):
            self._run(self.cmds[self.i])
            self.i += 1
        if self.i >= len(self.cmds) and self.wait <= 0 and not self.waiting_say and not self.moves:
            self.done = True

    def _run(self, c):
        k = c[0]
        if k == 'wait':
            self.wait = c[1]
        elif k == 'say':
            self.say, self.waiting_say = (c[1], c[2]), True
        elif k == 'cam':
            self.follow = None
            self.cam_tw = Tween(self.cam, self._clamp_cam(c[1] - self.view_w / 2), c[2])
        elif k == 'follow':
            self.follow = c[1]
            self.cam_tw = None
        elif k == 'fade':
            self.fade_tw = Tween(self.fade, c[1], c[2])
        elif k == 'tint':
            self.tint_tw = [Tween(a, b, c[2]) for a, b in zip(self.tint, c[1])]
        elif k == 'flash':
            self.flash = c[1]
        elif k == 'shake':
            self.shake = max(self.shake, c[1])
        elif k == 'bars':
            self.bars_tw = Tween(self.bars, c[1], c[2])
        elif k == 'caption':
            self.caption = [c[1], c[2], 0.0]
        elif k == 'snd':
            self._snd.append((c[1], c[2] if len(c) > 2 else 0.6))
        elif k == 'music':
            self.music = c[1]
        elif k == 'prop':
            if c[2] is None:
                self.props.pop(c[1], None)
                self.glow_tw.pop(c[1], None)
            else:
                p = self.props.setdefault(c[1], dict(x=0.0, glow=0.0, follow=None))
                p.update(c[2])
        elif k == 'glow':
            if c[1] in self.props:
                self.glow_tw[c[1]] = Tween(self.props[c[1]]['glow'], c[2], c[3])
        elif k == 'place':
            a = self.actor(c[1])
            if a is not None:
                a.x = float(c[2])
                a.moving = False
                if hasattr(a, 'dead'):
                    a.dead = False
                if a.hp <= 0:
                    a.hp = a.maxhp
        elif k == 'face':
            a = self.actor(c[1])
            if a is not None:
                a.face = c[2]
        elif k == 'move':
            a = self.actor(c[1])
            if a is not None:
                self.moves.append([c[1], a.x, float(c[2]), max(0.01, c[3]), 0.0])
        elif k == 'fx':
            self._fx.append(c[1])
        elif k == 'ring_hero':
            self._fx.append(('ring', self.g.heroes[0].x, c[1], c[2], c[3]))
        elif k == 'spawn':
            self.g.spawn_at(c[1], [c[2]], c[3])
            u = self.g.units[-1]
            u.hp = u.st['hp']
            if len(c) > 5:
                u.fac = c[5]
            self.actors[c[4] if len(c) > 4 else 'f%d' % len(self.actors)] = u
            self._fx.append(('ring', c[3], 60, c[1], 'buff'))
        elif k == 'kill':
            a = self.actor(c[1])
            if a is not None:
                self._fx.append(('death', a.x, a.team, 'hero' if getattr(a, 'hero', False) else a.kind, a.y, a.face))
                self._snd.append(('sfx_death_' + self.g.facs[a.team], 0.6))
                a.dead = True
        elif k == 'clear_units':
            self.g.units = []
            self.g.mobs = []
            self.actors = {}
        elif k == 'end':
            self.done = True


# --------------------------------------------------------------------------- les scènes
ENEMY = C.BASE_X[1]

SCENES = {
    # Fin de l'acte I : Val-Clair brûle, Aurèle prend la Couronne au tombeau des rois.
    'couronne': [
        ('music', 'music_story'), ('bars', 1.0, 0.8),
        ('cam', ENEMY - 120, 2.2),
        ('prop', 'flames', dict(x=ENEMY, glow=0.0)), ('glow', 'flames', 1.0, 1.6),
        ('shake', 0.6), ('snd', 'sfx_base_destroyed', 0.9), ('wait', 2.6),
        ('say', 'Aurèle', "Val-Clair est en cendres. Plus personne ne souffrira de la fièvre."),
        ('say', 'Chroniqueur', "Personne n'avait demandé aux survivants ce qu'ils voulaient. Cette nuit-là, Aurèle prit la route du tombeau, seul."),
        ('fade', 1.0, 1.0), ('wait', 1.4),
        ('prop', 'flames', None), ('clear_units',), ('tint', (0.04, 0.07, 0.28, 0.42), 0.01),
        ('place', 'hero', 820), ('face', 'hero', 1), ('cam', 1020, 0.01),
        ('prop', 'crown', dict(x=1260, glow=0.35, follow=None)), ('caption', 'Le tombeau des premiers rois', 3.2),
        ('fade', 0.0, 1.4), ('wait', 1.8),
        ('follow', 'hero'), ('move', 'hero', 1190, 5.5), ('wait', 5.8),
        ('say', 'La Couronne', "Tu as fait ce qu'il fallait, prince. Viens. Je peux faire bien plus."),
        ('say', 'Aurèle', "Alors donne-moi la force d'en finir."),
        ('glow', 'crown', 1.0, 1.5), ('wait', 1.7),
        ('prop', 'crown', dict(follow='hero')), ('flash', 1.0), ('shake', 1.0), ('snd', 'sfx_base_destroyed', 1.0),
        ('ring_hero', 420, 1, 'buff'), ('wait', 0.5), ('ring_hero', 300, 1, 'buff'), ('wait', 1.0),
        ('say', 'Chroniqueur', "Il posa la Couronne sur son front. Elle était chaude. Alors, tous les morts du royaume ouvrirent les yeux."),
        ('spawn', 1, 'soldier', 1500, 'a'), ('wait', 0.4), ('spawn', 1, 'archer', 1640, 'b'), ('wait', 0.4),
        ('spawn', 1, 'soldier', 1380, 'c'), ('wait', 0.4), ('spawn', 1, 'knight', 1760, 'd'), ('wait', 1.4),
        ('bars', 0.0, 0.8), ('fade', 1.0, 1.8), ('wait', 2.0), ('end',),
    ],
}


def _row(team, kind, x0, step, n, prefix, fac=None):
    """n figurants alignés ; retourne les commandes."""
    out = []
    for i in range(n):
        out.append(('spawn', team, kind, x0 + i * step, '%s%d' % (prefix, i)) + ((fac,) if fac else ()))
        out.append(('wait', 0.25))
    return out


SCENES.update({
    # Début de l'acte I : la Blême, au loin, puis Aurèle.
    'ouverture1': [
        ('music', 'music_story'), ('bars', 1.0, 0.8), ('tint', (1.0, 0.62, 0.3, 0.14), 0.01), ('cam', 1950, 0.01),
        ('caption', 'Les Marches du Nord', 2.8), ('wait', 1.0),
        *_row(1, 'soldier', 1760, 70, 4, 'p'),
        ('say', 'Chroniqueur', "On raconte qu'une couronne dort au bout du Chemin des Rois, dans le tombeau des premiers souverains. On raconte aussi qu'elle s'est fendue, et que de sa fêlure suinte la Blême : une pâleur qui ronge les champs et relève les morts."),
        ('cam', 380, 3.6), ('wait', 3.8),
        ('say', 'Aurèle', "Je suis Aurèle, fils du roi Eldric. Mon père hésite, le conseil discute. Moi, je pars. Un prince qui reste assis n'est qu'un homme avec un titre."),
        ('bars', 0.0, 0.6), ('fade', 1.0, 0.8), ('wait', 1.0), ('end',),
    ],
    # Début de l'acte II : les morts se lèvent et marchent ; Morwen reste debout.
    'ouverture2': [
        ('music', 'music_story'), ('bars', 1.0, 0.6), ('tint', (0.04, 0.2, 0.15, 0.40), 0.01), ('cam', 1000, 0.01),
        ('place', 'hero', 960), ('face', 'hero', 1),
        ('fade', 1.0, 0.01), ('fade', 0.0, 1.4), ('caption', 'Les Marches, la nuit', 2.8), ('wait', 1.6),
        ('say', 'Chroniqueur', "Quand la Couronne se referma sur Aurèle, tous les morts des Marches se relevèrent. Presque tous."),
        *_row(0, 'soldier', 620, 80, 6, 'm'),
        ('wait', 0.6), ('say', 'La Couronne', "Debout. Marche. Obéis."),
        *[('move', 'm%d' % i, 620 + i * 80 + 1000, 6.5) for i in range(6)],
        ('wait', 3.5),
        ('say', 'Morwen', "Non. Je m'appelle Morwen, j'étais guérisseuse à Val-Clair. Je suis morte en tenant la main d'un enfant, et je me souviens de tout. Ça ne devrait pas être possible."),
        ('ring_hero', 280, 0, 'heal'), ('shake', 0.3), ('wait', 1.5),
        ('bars', 0.0, 0.6), ('fade', 1.0, 0.9), ('wait', 1.0), ('end',),
    ],
    # Début de l'acte III : les plaines de la Horde brûlent, l'exil commence.
    'ouverture3': [
        ('music', 'music_story'), ('bars', 1.0, 0.6), ('tint', (0.55, 0.22, 0.05, 0.28), 0.01), ('cam', 330, 0.01),
        ('place', 'hero', 470), ('face', 'hero', 1),
        ('prop', 'flames', dict(x=90, glow=1.0)), ('caption', 'Les plaines de la Horde', 2.8),
        *_row(0, 'soldier', 560, 55, 6, 'h'),
        ('spawn', 1, 'knight', 30, 'k1'), ('spawn', 1, 'knight', 150, 'k2'), ('shake', 0.3), ('wait', 1.6),
        ('say', 'Chroniqueur', "Les croisés ont brûlé les plaines de la Horde pour s'emparer de ses forges. Gorak mène son peuple vers le sud, à travers les terres sauvages."),
        ('follow', 'hero'), ('move', 'hero', 1150, 6.5), *[('move', 'h%d' % i, 1050 - i * 55 + 120, 6.5) for i in range(6)],
        ('wait', 3.0),
        ('say', 'Gorak', "Je n'ai pas demandé cette guerre. Mais je ne la fuirai pas : je la traverserai."),
        ('wait', 3.2), ('bars', 0.0, 0.6), ('fade', 1.0, 0.9), ('wait', 1.0), ('end',),
    ],
    # Début de l'acte IV : la forêt de la Veille, et les croisés qui approchent.
    'ouverture4': [
        ('music', 'music_story'), ('bars', 1.0, 0.6), ('tint', (0.08, 0.06, 0.30, 0.38), 0.01), ('cam', 720, 0.01),
        ('caption', 'La forêt de la Veille', 2.8),
        *_row(0, 'archer', 560, 80, 5, 's'),
        ('say', 'Chroniqueur', "Depuis mille ans, les Elfes de la nuit veillent sur un secret : la Couronne n'est pas une arme mais une serrure. Ce qu'elle retient est pire que la Blême."),
        ('cam', 1850, 4.0), ('prop', 'flames', dict(x=2200, glow=0.0)), ('glow', 'flames', 0.8, 3.0), ('wait', 2.4),
        *_row(1, 'soldier', 1940, 45, 4, 'c'), ('wait', 1.6),
        ('cam', 700, 3.6), ('wait', 3.8),
        ('say', 'Ysalen', "Nous aurions dû l'enterrer plus profond. Aujourd'hui, Aurèle envoie ses croisés brûler notre forêt."),
        ('bars', 0.0, 0.6), ('fade', 1.0, 0.9), ('wait', 1.0), ('end',),
    ],
    # Fin de l'acte II : Fort-Aurore tombe, les prisonniers de la Horde sont libérés.
    'fin2': [
        ('music', 'music_story'), ('bars', 1.0, 0.8), ('tint', (0.05, 0.18, 0.14, 0.30), 0.01),
        ('cam', ENEMY - 260, 2.0), ('prop', 'flames', dict(x=ENEMY, glow=0.0)), ('glow', 'flames', 0.7, 1.5),
        ('shake', 0.4), ('snd', 'sfx_base_destroyed', 0.8), ('wait', 1.8),
        ('place', 'hero', 1800), ('face', 'hero', 1),
        *_row(1, 'soldier', 2090, 38, 5, 'g', 'horde'),
        ('move', 'hero', 2000, 3.0), ('wait', 3.2),
        ('say', 'Morwen', "Dans les cachots, des guerriers enchaînés. Ils n'ont pas voulu s'agenouiller devant la Couronne."),
        *[('move', 'g%d' % i, 1900 + i * 30, 2.4) for i in range(5)],
        *[('fx', ('ring', 2090 + i * 38, 70, 1, 'heal')) for i in range(5)], ('wait', 2.6),
        ('say', 'Gorak', "Des morts nous libèrent ? Le monde est à l'envers."),
        ('say', 'Morwen', "Il l'est depuis le jour où Aurèle a posé cette Couronne. Venez avec nous."),
        ('say', 'Chroniqueur', "Ainsi la Horde de Gorak rejoignit l'histoire. Elle n'y entra pas de son plein gré."),
        ('bars', 0.0, 0.7), ('fade', 1.0, 1.5), ('wait', 1.7), ('end',),
    ],
    # Fin de l'acte III : le poste de Cor-d'Aube est tombé, la Horde se tourne vers la forêt.
    'fin3': [
        ('music', 'music_story'), ('bars', 1.0, 0.8), ('tint', (0.6, 0.28, 0.06, 0.25), 0.01),
        ('cam', ENEMY - 240, 1.8), ('prop', 'flames', dict(x=ENEMY, glow=0.0)), ('glow', 'flames', 0.8, 1.4),
        ('shake', 0.4), ('snd', 'sfx_base_destroyed', 0.8),
        ('place', 'hero', 1960), ('face', 'hero', 1), *_row(0, 'soldier', 1760, 50, 6, 'h'), ('wait', 0.6),
        ('say', 'Gorak', "Le poste est tombé. Mon peuple réclame la tête d'Aurèle."),
        ('face', 'hero', -1), *[('face', 'h%d' % i, -1) for i in range(6)],
        ('caption', 'La route de la forêt de la Veille', 3.4), ('follow', 'hero'),
        ('move', 'hero', 1150, 6.5), *[('move', 'h%d' % i, 1000 + i * 45, 6.5) for i in range(6)], ('wait', 4.0),
        ('say', 'Chroniqueur', "Il aurait pu marcher sur Haut-Aube. Il se tourna vers la forêt. Pour la première fois, la Horde choisit d'écouter."),
        ('wait', 2.0), ('bars', 0.0, 0.7), ('fade', 1.0, 1.6), ('wait', 1.8), ('end',),
    ],
    # Fin de la campagne : la Couronne se brise, Aurèle meurt, les trois peuples se tiennent ensemble.
    'fin4': [
        ('music', 'music_fin'), ('bars', 1.0, 0.8), ('tint', (0.9, 0.78, 0.45, 0.12), 0.01), ('clear_units',),
        ('place', 'hero', 1040), ('face', 'hero', 1), ('place', 'enemy', 1280), ('face', 'enemy', -1),
        ('prop', 'crown', dict(follow='enemy', glow=1.0)), ('cam', 1160, 0.01), ('shake', 0.5), ('wait', 1.2),
        ('say', 'La Couronne', "Prince... pourquoi... je me fissure..."),
        ('glow', 'crown', 0.0, 1.4), ('shake', 0.8), ('wait', 1.5),
        ('flash', 1.0), ('shake', 1.0), ('snd', 'sfx_base_destroyed', 1.0), ('prop', 'crown', None),
        ('fx', ('ring', 1280, 420, 1, 'buff')), ('wait', 0.5), ('fx', ('ring', 1280, 300, 1, 'heal')), ('wait', 1.4),
        ('say', 'Aurèle', "Je me souviens de Val-Clair. Dites aux Marches que j'ai cru bien faire."),
        ('kill', 'enemy'), ('wait', 1.6),
        ('spawn', 0, 'soldier', 900, 'o1', 'horde'), ('wait', 0.3), ('spawn', 0, 'soldier', 840, 'o2', 'undead'), ('wait', 0.3),
        ('spawn', 0, 'archer', 780, 'o3', 'nightelf'), ('wait', 1.0),
        ('say', 'Ysalen', "La serrure se referme. Il faudra un gardien. La Veille ne finira jamais."),
        ('say', 'Morwen', "Et moi je resterai avec ceux qui restent. Les morts n'oublient pas."),
        ('say', 'Gorak', "La Horde repart sans terre, mais libre. C'est déjà plus que ce qu'on nous offrait."),
        ('say', 'Chroniqueur', "Ainsi s'acheva la guerre de la Couronne : sans vainqueur, mais avec des survivants. Le Chemin des Rois reste ouvert, pour qui voudra un jour le reprendre. À vous de jouer."),
        ('bars', 0.0, 0.8), ('fade', 1.0, 2.5), ('wait', 2.7), ('end',),
    ],
})
