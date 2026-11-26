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

from .model import ASSET_MANIFEST, DEVICES, Document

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
    """

    def __init__(self, name="My Wallpaper", device="iphone", size=None, screen_class=None, identifier=None, bg=None):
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
        if template:
            files, wdir, names = _from_template(template)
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
                    {"appearanceAware": False, "assets": {"lockAndHome": {"default": asset}}, "family": safe,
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
            used = {l.image for l in doc.walk() if l.image} | {c["image"] for l in doc.walk() for c in getattr(l, "cells", [])}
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
    return files, wp.dir, {r: asset.get(k) for r, k in ROLE_KEYS.items()}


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
