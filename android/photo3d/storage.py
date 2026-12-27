"""
Copyright 2026 PyCAM contributors

This file is part of PyCAM.

PyCAM is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

PyCAM is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with PyCAM.  If not, see <http://www.gnu.org/licenses/>.


Where the scanner app stores its photos and its results.

On Android the external directory of the application is used
("/sdcard/Android/data/<package>/files/scans").  It needs no permission and it is reachable
with a file manager or via USB, so the STL files can be copied to a computer.
"""

import datetime
import os


# a destination that is not a directory: the files are handed to Android, which stores
# them in the Downloads folder of the phone
PHONE_DOWNLOADS = "<phone-downloads>"


def is_android():
    return "ANDROID_ARGUMENT" in os.environ


def _android_external_directory():
    """ return the external files directory of the application (or None) """
    try:
        from jnius import autoclass
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        directory = activity.getExternalFilesDir(None)
        if directory is not None:
            return directory.getAbsolutePath()
    except Exception:
        pass
    try:
        from android.storage import app_storage_path
        return app_storage_path()
    except Exception:
        return None


def scans_root():
    """ return the directory that contains all scans """
    base = _android_external_directory() if is_android() else None
    if base is None:
        base = os.path.join(os.path.expanduser("~"), "pycam-scans")
    root = os.path.join(base, "scans")
    os.makedirs(root, exist_ok=True)
    return root


def new_scan_directory(prefix="scan"):
    """ create and return a new directory for one scan """
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    directory = os.path.join(scans_root(), "{}-{}".format(prefix, stamp))
    suffix = 0
    while os.path.exists(directory):
        suffix += 1
        directory = os.path.join(scans_root(), "{}-{}-{}".format(prefix, stamp, suffix))
    os.makedirs(directory)
    return directory


def _writable(path):
    """ can a file really be created in this directory?

    os.access() only looks at the permission bits of the file system.  Android answers
    "yes" for the shared folders of the phone and then refuses the write anyway, which is
    why a real file is created and removed again here.
    """
    if not path or not os.path.isdir(path):
        return False
    probe = os.path.join(path, ".pycam-write-test")
    try:
        with open(probe, "wb") as target:
            target.write(b"")
    except Exception:
        return False
    try:
        os.remove(probe)
    except OSError:
        pass
    return True


def publish_to_phone(paths, folder="Download"):
    """ copy finished files into a shared folder of the phone through Android

    From Android 10 on an application may not write into the shared folders directly, but
    it may hand a file to the system, which files it where the user expects it.  Returns
    the descriptions of the stored files, or an empty list when that is not possible.
    """
    try:
        from jnius import autoclass, cast  # noqa: F401 (cast keeps older jnius happy)
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        ContentValues = autoclass("android.content.ContentValues")
        MediaStore = autoclass("android.provider.MediaStore$Downloads")
        resolver = activity.getContentResolver()
    except Exception:
        return []
    written = []
    for path in paths:
        try:
            with open(path, "rb") as source:
                data = source.read()
            values = ContentValues()
            values.put("_display_name", os.path.basename(path))
            values.put("mime_type", "application/octet-stream")
            values.put("relative_path", "{}/PyCAM".format(folder))
            uri = resolver.insert(MediaStore.EXTERNAL_CONTENT_URI, values)
            if uri is None:
                continue
            stream = resolver.openOutputStream(uri)
            stream.write(bytearray(data))
            stream.flush()
            stream.close()
            written.append("{}/PyCAM/{}".format(folder, os.path.basename(path)))
        except Exception:
            continue
    return written


def _external_root():
    """ the root of the shared storage of the phone (or the home directory) """
    if not is_android():
        return os.path.expanduser("~")
    try:
        from android.storage import primary_external_storage_path
        return primary_external_storage_path()
    except Exception:
        for candidate in ("/storage/emulated/0", "/sdcard"):
            if os.path.isdir(candidate):
                return candidate
    return None


def export_targets(scan_directory=None):
    """ return the places where the finished model can be stored

    The folder of the scan always works - it belongs to the application and needs no
    permission.  The shared folders of the phone are offered as well, but only when they
    can really be written to: from Android 11 on an application may not write everywhere
    any more.

    @returns: a list of (name, directory) pairs, the first one being the default
    """
    targets = []
    if scan_directory:
        targets.append(("scan folder", scan_directory))
    targets.append(("all scans", scans_root()))
    root = _external_root()
    if root:
        for name, folder in (("Downloads", "Download"), ("Documents", "Documents")):
            candidate = os.path.join(root, folder)
            if _writable(candidate):
                targets.append((name, candidate))
    if is_android():
        # Android hands the files to the system instead, which puts them where the user
        # looks for them.  This works on the versions that refuse a direct write.
        targets.append(("Downloads", PHONE_DOWNLOADS))
    # no duplicates, and only what can really be written to
    seen = set()
    result = []
    for name, directory in targets:
        if directory == PHONE_DOWNLOADS:
            full = directory
            if (full in seen) or any(label == name for label, _path in result):
                continue
        else:
            full = os.path.abspath(os.path.expanduser(directory))
            if (full in seen) or not _writable(full):
                continue
        seen.add(full)
        result.append((name, full))
    return result


def list_scan_directories():
    """ return the existing scans, newest first """
    root = scans_root()
    entries = [os.path.join(root, name) for name in os.listdir(root)]
    directories = [entry for entry in entries if os.path.isdir(entry)]
    return sorted(directories, reverse=True)


def describe_location(path):
    """ return a short description of a path for the user interface """
    home = os.path.expanduser("~")
    if not is_android() and path.startswith(home):
        return "~" + path[len(home):]
    marker = "/Android/data/"
    if marker in path:
        return path[path.index(marker) + 1:]
    return path
