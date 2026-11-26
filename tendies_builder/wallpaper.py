"""Assemble documents into a .tendies archive.

A .tendies file is a zip whose ``descriptors/<UUID>/`` folder is copied by Nugget /
Pocket Poster into PosterBoard's CollectionsPoster extension. Every descriptor file
written here is generated from scratch; nothing is copied from another wallpaper.
"""
from __future__ import annotations

import hashlib
import os
import plistlib
import re
import time
import uuid
import zipfile

from .model import ASSET_MANIFEST, DEVICES, INDEX_XML, NS, STATE_KEYPATHS, Document, Layer, _esc, num, typed

ROLE_KEYS = {"Background": "backgroundAnimationFileName", "Floating": "floatingAnimationFileNameKey",
             "Foreground": "foregroundAnimationFileName"}


def _provider_info() -> bytes:
    """NSKeyedArchiver archive of ``@{ kConfigurationLastUseDateKey: NSDate }``."""
    U = plistlib.UID
    return plistlib.dumps({
        "$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": U(1)},
        "$objects": ["$null",
                     {"NS.keys": [U(2)], "NS.objects": [U(3)], "$class": U(5)},
                     "kConfigurationLastUseDateKey",
                     {"NS.time": time.time() - 978307200.0, "$class": U(4)},   # seconds since 2001-01-01
                     {"$classname": "NSDate", "$classes": ["NSDate", "NSObject"]},
                     {"$classname": "NSMutableDictionary", "$classes": ["NSMutableDictionary", "NSDictionary", "NSObject"]}],
    }, fmt=plistlib.FMT_BINARY)


class Wallpaper:
    """A complete wallpaper: three documents plus the descriptor around them.

    ``device`` is a key of :data:`tendies_builder.DEVICES`; pass ``size=(w, h)`` (and
    optionally ``screen_class``) for anything else. Layer coordinates are in points.

    ``states`` selects how state names are written: ``"caplayground"`` (Locked / Unlock /
    Sleep, with a Light/Dark suffix when ``dark=`` values are used) or ``"apple"``
    (Lock/Home/Sleep x four orientations [x Light/Dark], the scheme of Apple's own
    wallpapers). ``appearance_aware`` overrides the flag of the same name in
    Wallpaper.plist; by default it is set only for the Apple scheme with dark values.
    """

    def __init__(self, name="My Wallpaper", device="iphone", size=None, screen_class=None, identifier=None, bg=None,
                 states="caplayground", appearance_aware=None):
        if states not in ("caplayground", "apple"):
            raise ValueError('states must be "caplayground" or "apple"')
        self.states, self.appearance_aware = states, appearance_aware
        if size is None:
            w, h, cls = DEVICES[device]
        else:
            w, h = size
            cls = screen_class or "%dw-%dh@3x~iphone" % (w, h)
        self.name, self.width, self.height, self.screen_class = name, w, h, screen_class or cls
        digest = hashlib.sha1(name.encode("utf-8")).digest()
        # Nugget re-randomises both values on install; they only need to be stable and plausible here.
        self.identifier = identifier or 10000 + int.from_bytes(digest[:4], "big") % 89999
        self.uuid = str(uuid.UUID(bytes=digest[:16], version=4)).upper()
        self.background = Document(w, h, bg=bg)
        self.floating = Document(w, h)
        self.foreground = Document(w, h)
        for d in (self.background, self.floating, self.foreground):
            d.scheme = states

    def _aware(self):
        if self.appearance_aware is not None:
            return bool(self.appearance_aware)
        return self.states == "apple" and any(d.appearance_aware for d in self.documents.values())

    @property
    def documents(self):
        return {"Background": self.background, "Floating": self.floating, "Foreground": self.foreground}

    @property
    def scale(self):
        m = re.search(r"@(\d)x", self.screen_class)
        return int(m.group(1)) if m else 3

    # ------------------------------------------------------------------ files
    def files(self, template=None) -> dict:
        """Return ``{archive path: bytes}``.

        ``template`` may point to an existing .tendies file or unpacked folder; its
        descriptor files are then reused and only the .ca bundles are replaced. Use it
        when you have a wallpaper that is known to work on your exact device/iOS.
        """
        for d in self.documents.values():
            d.scheme = self.states
        if template:
            files, wdir, names = _from_template(template)
            if self.appearance_aware is not None or self.states == "apple":   # otherwise leave the template's plist alone
                p = plistlib.loads(files[wdir + "/Wallpaper.plist"])
                p["appearanceAware"] = self._aware()
                files[wdir + "/Wallpaper.plist"] = plistlib.dumps(p)
        else:
            safe = re.sub(r"[^A-Za-z0-9]+", "_", self.name).strip("_") or "Wallpaper"
            ident, cls = self.identifier, self.screen_class
            base = "descriptors/%s" % self.uuid
            wdir = "%s/versions/1/contents/%d.%s-%s.wallpaper" % (base, ident, safe, cls)
            names = {r: "%d.%s_%s-%s.ca" % (ident, safe, r, cls) for r in ROLE_KEYS}
            asset = {ROLE_KEYS[r]: n for r, n in names.items()}
            asset.update(identifier=ident, name=self.name, type="LayeredAnimation")
            files = {
                base + "/com.apple.posterkit.provider.descriptor.identifier": str(ident).encode(),
                base + "/com.apple.posterkit.role.identifier": b"PRPosterRoleLockScreen",
                base + "/providerInfo.plist": _provider_info(),
                os.path.dirname(wdir) + "/com.apple.posterkit.provider.contents.userInfo": plistlib.dumps(
                    {"wallpaperRepresentingIdentifier": str(ident),
                     "wallpaperRepresentingFileName": os.path.basename(wdir),
                     "posterEnvironmentOverrides": b"{}"}, fmt=plistlib.FMT_BINARY),
                wdir + "/Wallpaper.plist": plistlib.dumps(
                    {"appearanceAware": self._aware(), "assets": {"lockAndHome": {"default": asset}}, "family": safe,
                     "identifier": ident, "logicalScreenClass": cls, "name": self.name, "version": 1}),
            }
        for role, doc in self.documents.items():
            if role not in names or not names[role]:
                if doc.layers:
                    raise ValueError("the template has no %s bundle but the wallpaper uses one" % role)
                continue
            ca = "%s/%s" % (wdir, names[role])
            files[ca + "/main.caml"] = doc.caml().encode("utf-8")
            files[ca + "/index.xml"] = doc.index_xml().encode("utf-8")
            files[ca + "/assetManifest.caml"] = ASSET_MANIFEST.encode("utf-8")
            used = {n for l in doc.walk() for n in l.images()}
            for n, data in doc.assets.items():
                if n in used:                      # unused assets are dropped
                    files[ca + "/assets/" + n] = data
        return files

    def save(self, path, template=None) -> str:
        write_zip(path, self.files(template))
        return path


def _from_template(template):
    from .archive import Tendies
    t = Tendies(template)
    if len(t.wallpapers) != 1:
        raise ValueError("template must contain exactly one wallpaper, found %d" % len(t.wallpapers))
    wp = t.wallpapers[0]
    ca_dirs = tuple(wp.dir + "/" + b.name + "/" for b in wp.bundles.values())
    files = {n: t.read(n) for n in t.names if not n.startswith(ca_dirs)}
    asset = wp.plist["assets"]["lockAndHome"]["default"]
    names = {r: asset.get(k) for r, k in ROLE_KEYS.items()}
    names["Wallpaper"] = asset.get("assetFileName")
    return files, wp.dir, names


#: properties a gyro wallpaper can map to device tilt (CAPlayground's list)
TILT_KEYPATHS = {"position.x", "position.y", "transform.translation.x", "transform.translation.y",
                 "transform.rotation.x", "transform.rotation.y", "transform.rotation.z", "opacity"}


class GyroWallpaper:
    """EXPERIMENTAL: a wallpaper that reacts to tilting the phone ("ParameterizedCA").

    This is a different wallpaper type from :class:`Wallpaper`: one layer tree with a
    ``background`` and a ``floating`` group, no states and no transitions. Instead,

    * ``tilt(layer, axis, key_path, lo, hi)`` maps the device tilt along ``axis``
      ("x" = left/right, "y" = up/down) onto a property of a layer, and
    * ``state(layer, key_path, locked, unlock, sleep)`` gives a property one value per
      state; the system animates between them.

    Layers are addressed by **name**, so every layer used in ``tilt``/``state`` needs a
    unique one. Coordinates are points with the origin top-left, as everywhere else.
    The samples this is modelled on were made for recent iOS versions; whether older
    systems accept the type is unknown. Prefer ``save(path, template=...)`` with a gyro
    wallpaper that works on your device.
    """

    def __init__(self, name="My Gyro Wallpaper", device="iphone", size=None, scale=None, identifier=None):
        if size is None:
            w, h, cls = DEVICES[device]
            scale = scale or (2 if "@2x" in cls else 3)
        else:
            w, h = size
        self.name, self.width, self.height, self.scale = name, w, h, scale or 3
        digest = hashlib.sha1(("gyro:" + name).encode("utf-8")).digest()
        self.identifier = identifier or 10000 + int.from_bytes(digest[:4], "big") % 89999
        self.uuid = str(uuid.UUID(bytes=digest[:16], version=4)).upper()
        self.background = Layer("Background Canvas", (w, h), (0, 0))
        self.floating = Layer("Floating Canvas", (w, h), (0, 0))
        self.assets: dict[str, bytes] = {}
        self.tilts, self.props = [], []

    def asset(self, name, data: bytes):
        if "/" in name or "\\" in name:
            raise ValueError("asset names must be plain file names")
        self.assets[name] = data
        return name

    def _view(self, layer):
        for view, group in (("Background", self.background), ("Floating", self.floating)):
            if any(l is layer for l in group.walk()):
                return view
        raise ValueError("layer %r is not in this wallpaper yet - add it before calling tilt()/state()" % layer.name)

    def tilt(self, layer, axis, key_path, lo, hi):
        """Map tilt along ``axis`` to ``key_path``: ``lo`` at one extreme, ``hi`` at the other."""
        if axis not in ("x", "y"):
            raise ValueError('axis must be "x" or "y"')
        if key_path not in TILT_KEYPATHS:
            raise ValueError("unsupported tilt keyPath %r (supported: %s)" % (key_path, sorted(TILT_KEYPATHS)))
        self.tilts.append((layer, self._view(layer), axis, key_path, lo, hi))

    def state(self, layer, key_path, locked, unlock, sleep):
        if key_path not in STATE_KEYPATHS or key_path == "backgroundColor":
            raise ValueError("unsupported state keyPath %r" % key_path)
        self.props.append((layer, self._view(layer), key_path, locked, unlock, sleep))

    def walk(self):
        yield from self.background.walk()
        yield from self.floating.walk()

    def check(self):
        names = [l.name for l in self.walk()]
        for layer in [t[0] for t in self.tilts] + [p[0] for p in self.props]:
            if names.count(layer.name) != 1:
                raise ValueError("layer name %r must be unique: tilt() and state() address layers by name" % layer.name)
        seen = set()
        for layer, _, _, kp, *_ in self.tilts + [(p[0], p[1], None, p[2]) for p in self.props]:
            if (layer.name, kp) in seen:
                raise ValueError("%s: %s is driven twice" % (layer.name, kp))
            seen.add((layer.name, kp))
            if any(lp.key_path == kp for lp in layer.loops):
                raise ValueError("%s: %s is driven by a loop as well; put the loop on a child layer" % (layer.name, kp))
        for l in self.walk():
            for im in l.images():
                if im not in self.assets:
                    raise ValueError("layer %r uses unknown asset %r" % (l.name, im))

    def caml(self) -> str:
        self.check()
        W, H, S = self.width * self.scale, self.height * self.scale, self.scale
        o = ['<?xml version="1.0" encoding="UTF-8"?>', "", '<caml xmlns="%s">' % NS,
             '  <CALayer allowsEdgeAntialiasing="1" allowsGroupOpacity="1" bounds="0 0 %s %s" contentsFormat="RGBA8" '
             'cornerCurve="circular" hidden="0" name="Root Layer" position="%s %s">' % (num(W), num(H), num(W / 2), num(H / 2)),
             "    <style>", '      <wallpaperBackgroundAssetNames type="NSArray"/>',
             '      <wallpaperFloatingAssetNames type="NSArray"/>']
        if self.tilts:
            o.append('      <wallpaperParallaxGroups type="NSArray">')
            for layer, view, axis, kp, lo, hi in self.tilts:
                o += ["        <NSDictionary>", '          <axis type="string" value="%s"/>' % axis,
                      '          <image type="string" value="null"/>', '          <keyPath type="string" value="%s"/>' % kp,
                      '          <layerName type="string" value="%s"/>' % _esc(layer.name),
                      '          <mapMaxTo type="%s" value="%s"/>' % typed(hi), '          <mapMinTo type="%s" value="%s"/>' % typed(lo),
                      '          <view type="string" value="%s"/>' % view, "        </NSDictionary>"]
            o.append("      </wallpaperParallaxGroups>")
        else:
            o.append('      <wallpaperParallaxGroups type="NSArray"/>')
        if self.props:
            o.append('      <wallpaperPropertyGroups type="NSArray">')
            for layer, view, kp, locked, unlock, sleep in self.props:
                o += ["        <NSDictionary>", '          <image type="null"/>', '          <keyPath type="string" value="%s"/>' % kp,
                      '          <layerName type="string" value="%s"/>' % _esc(layer.name),
                      '          <v_home type="%s" value="%s"/>' % typed(unlock), '          <v_lock type="%s" value="%s"/>' % typed(locked),
                      '          <v_sleep type="%s" value="%s"/>' % typed(sleep), '          <view type="string" value="%s"/>' % view,
                      "        </NSDictionary>"]
            o.append("      </wallpaperPropertyGroups>")
        else:
            o.append('      <wallpaperPropertyGroups type="NSArray"/>')
        o += ["    </style>", "    <sublayers>"]
        for group_name, canvas in (("BACKGROUND", self.background), ("FLOATING", self.floating)):
            # the group is in device pixels with y up, like the samples; the canvas inside restores points and y down
            o.append('      <CATransformLayer allowsEdgeAntialiasing="1" allowsGroupOpacity="1" bounds="0 0 %s %s" contentsFormat="RGBA8" '
                     'cornerCurve="circular" hidden="0" name="%s" position="%s %s">' % (num(W), num(H), group_name, num(W / 2), num(H / 2)))
            o.append("        <sublayers>")
            body = canvas.xml(5)
            body[0] = body[0].replace('position="0 0"', 'geometryFlipped="1" position="%s %s" transform="scale(%s, %s, 1)"'
                                      % (num(W / 2), num(H / 2), num(S), num(S)), 1)
            o += body
            o += ["        </sublayers>", "      </CATransformLayer>"]
        o += ["    </sublayers>", "    <modules/>", "    <states/>", "    <stateTransitions/>", "  </CALayer>", "</caml>"]
        return "\n".join(o) + "\n"

    def files(self, template=None) -> dict:
        """Like :meth:`Wallpaper.files`. ``template`` must be a gyro wallpaper."""
        if template:
            files, wdir, names = _from_template(template)
            ca = names.get("Wallpaper")
            if not ca:
                raise ValueError("the template is not a gyro (ParameterizedCA) wallpaper")
        else:
            safe = re.sub(r"[^A-Za-z0-9]+", "_", self.name).strip("_") or "Wallpaper"
            ident, ca = self.identifier, "wallpaper.ca"
            base = "descriptors/%s" % self.uuid
            wdir = "%s/versions/0/contents/%d.%s.wallpaper" % (base, ident, safe)
            files = {
                base + "/com.apple.posterkit.provider.descriptor.identifier": str(ident).encode(),
                base + "/com.apple.posterkit.role.identifier": b"PRPosterRoleLockScreen",
                base + "/providerInfo.plist": _provider_info(),
                os.path.dirname(wdir) + "/com.apple.posterkit.provider.contents.userInfo": plistlib.dumps(
                    {"wallpaperRepresentingIdentifier": str(ident),
                     "wallpaperRepresentingFileName": os.path.basename(wdir),
                     "posterEnvironmentOverrides": b"{}"}, fmt=plistlib.FMT_BINARY),
                wdir + "/Wallpaper.plist": plistlib.dumps(
                    {"appearanceAware": False,
                     "assets": {"lockAndHome": {"default": {"assetFileName": ca, "identifier": ident, "name": self.name,
                                                            "type": "ParameterizedCA"}}},
                     "contentVersion": 1.07, "family": safe, "identifier": ident, "logicalScreenClass": "any",
                     "name": self.name, "preferredProminentColor": {"default": "#FFFFFF"},
                     "preferredTitleColor": ["#FFFFFF02"], "version": 6, "wantsDeviceMotion": True}),
            }
        ca = "%s/%s" % (wdir, ca)
        files[ca + "/main.caml"] = self.caml().encode("utf-8")
        files[ca + "/index.xml"] = (INDEX_XML.replace("{W}", num(self.width * self.scale))
                                    .replace("{H}", num(self.height * self.scale)).encode("utf-8"))
        files[ca + "/assetManifest.caml"] = ASSET_MANIFEST.encode("utf-8")
        used = {n for l in self.walk() for n in l.images()}
        for n, data in self.assets.items():
            if n in used:
                files[ca + "/assets/" + n] = data
        return files

    def save(self, path, template=None) -> str:
        write_zip(path, self.files(template))
        return path


def write_zip(path, files: dict):
    """Write a deterministic zip with explicit directory entries."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        dirs = set()
        for rel in sorted(files):
            parts = rel.split("/")
            for i in range(1, len(parts)):
                d = "/".join(parts[:i]) + "/"
                if d not in dirs:
                    dirs.add(d)
                    z.writestr(zipfile.ZipInfo(d, (2024, 1, 1, 0, 0, 0)), b"")
            z.writestr(zipfile.ZipInfo(rel, (2024, 1, 1, 0, 0, 0)), files[rel], zipfile.ZIP_DEFLATED)
