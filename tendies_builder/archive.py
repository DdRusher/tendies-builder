"""Read any .tendies archive (or an unpacked folder) into a uniform structure."""
from __future__ import annotations

import os
import plistlib
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from .model import NS
from .wallpaper import ROLE_KEYS, write_zip

JUNK = ("__MACOSX/", ".DS_Store")


def q(tag):
    return "{%s}%s" % (NS, tag)


def strip(tag):
    return tag.split("}")[-1]


class Bundle:
    """One .ca folder inside a wallpaper."""

    def __init__(self, tendies, role, name, path):
        self.tendies, self.role, self.name, self.path = tendies, role, name, path
        self.files = {n[len(path) + 1:] for n in tendies.names if n.startswith(path + "/")}
        self.error = None
        self.root = None            # the root layer element
        self.text = ""
        if "main.caml" in self.files:
            self.text = tendies.read(path + "/main.caml").decode("utf-8", "replace")
            try:
                doc = ET.fromstring(self.text)
                self.root = doc[0] if len(doc) else None
            except ET.ParseError as e:
                self.error = "main.caml is not well-formed XML: %s" % e

    def read(self, rel) -> bytes:
        return self.tendies.read(self.path + "/" + rel)

    def asset_refs(self):
        """All asset paths referenced by src= attributes (URL-decoded)."""
        if self.root is None:
            return set()
        return {urllib.parse.unquote(e.get("src")) for e in self.root.iter() if e.get("src")}

    def layers(self):
        """Yield (element, depth) for every layer-like element in document order."""
        def walk(e, d):
            yield e, d
            sub = e.find(q("sublayers"))
            for c in (sub if sub is not None else ()):
                yield from walk(c, d + 1)
        if self.root is not None:
            yield from walk(self.root, 0)

    def states(self):
        """{state name: {(targetId, keyPath): value string}}"""
        out = {}
        if self.root is None:
            return out
        st = self.root.find(q("states"))
        for s in (st if st is not None else ()):
            d = {}
            for v in s.iter(q("LKStateSetValue")):
                val = v.find(q("value"))
                d[(v.get("targetId"), v.get("keyPath"))] = val.get("value") if val is not None else None
            out[s.get("name")] = d
        return out

    def transitions(self):
        """[(from, to, {(targetId, keyPath): animation element or None})]"""
        out = []
        if self.root is None:
            return out
        tr = self.root.find(q("stateTransitions"))
        for t in (tr if tr is not None else ()):
            d = {}
            for e in t.iter(q("LKStateTransitionElement")):
                d[(e.get("targetId"), e.get("key") or e.get("keyPath"))] = e.find(q("animation"))
            out.append((t.get("fromState"), t.get("toState"), d))
        return out


class WallpaperEntry:
    def __init__(self, tendies, plist_path):
        self.tendies = tendies
        self.dir = os.path.dirname(plist_path)
        self.descriptor_dir = "/".join(self.dir.split("/")[:-4]) if self.dir.count("/") >= 4 else ""
        self.error = None
        try:
            self.plist = plistlib.loads(tendies.read(plist_path))
        except Exception as e:           # noqa: BLE001 - any parse failure is reported, not raised
            self.plist, self.error = {}, "Wallpaper.plist cannot be parsed: %s" % e
        self.asset = (((self.plist.get("assets") or {}).get("lockAndHome") or {}).get("default") or {})
        self.type = self.asset.get("type")
        self.bundles = {}
        for role, key in ROLE_KEYS.items():
            if self.asset.get(key):
                self.bundles[role] = Bundle(tendies, role, self.asset[key], self.dir + "/" + self.asset[key])
        if self.asset.get("assetFileName"):      # gyro wallpapers ("ParameterizedCA") use a single bundle
            self.bundles["Wallpaper"] = Bundle(tendies, "Wallpaper", self.asset["assetFileName"], self.dir + "/" + self.asset["assetFileName"])
        ui = os.path.dirname(self.dir) + "/com.apple.posterkit.provider.contents.userInfo"
        self.userinfo = None
        if ui in tendies.nameset:
            try:
                self.userinfo = plistlib.loads(tendies.read(ui))
            except Exception:            # noqa: BLE001
                self.userinfo = {}

    @property
    def size(self):
        for b in self.bundles.values():
            if b.root is not None and b.root.get("bounds"):
                p = b.root.get("bounds").split()
                return float(p[2]), float(p[3])
        return 390.0, 844.0

    @property
    def device_scale(self):
        cls = self.plist.get("logicalScreenClass") or ""
        return 2 if "@2x" in cls else 3


class Tendies:
    """A .tendies zip or an unpacked directory."""

    def __init__(self, path):
        self.path = path
        self._zip = None
        if os.path.isdir(path):
            self.names = []
            for r, _, fs in os.walk(path):
                for f in fs:
                    self.names.append(os.path.relpath(os.path.join(r, f), path).replace("\\", "/"))
        else:
            self._zip = zipfile.ZipFile(path)
            self.names = [n for n in self._zip.namelist() if not n.endswith("/")]
        self.names = sorted(n for n in self.names if not n.startswith(JUNK[0]) and "/__MACOSX/" not in n and not n.endswith(JUNK[1]))
        self.nameset = set(self.names)
        self.wallpapers = [WallpaperEntry(self, n) for n in self.names if n.endswith("/Wallpaper.plist")]

    def read(self, name) -> bytes:
        if self._zip:
            return self._zip.read(name)
        with open(os.path.join(self.path, name), "rb") as f:
            return f.read()

    @property
    def tops(self):
        return sorted({n.split("/")[0] for n in self.names})


def unpack(path, out_dir):
    t = Tendies(path)
    for n in t.names:
        dst = os.path.join(out_dir, *n.split("/"))
        if not os.path.abspath(dst).startswith(os.path.abspath(out_dir) + os.sep):
            raise ValueError("unsafe path in archive: %s" % n)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(t.read(n))
    return len(t.names)


def pack(src_dir, out_path):
    t = Tendies(src_dir)
    write_zip(out_path, {n: t.read(n) for n in t.names})
    return len(t.names)
