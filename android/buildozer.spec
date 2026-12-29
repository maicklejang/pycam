# Build configuration of the Android application "PyCAM 3D scanner".
#
#   python3 prepare_package.py     # collect the modules of PyCAM
#   buildozer android debug        # build bin/*.apk
#
# See android/README.md for the complete build instructions.

[app]

title = PyCAM 3D scanner
package.name = photo3d
package.domain = net.sourceforge.pycam

source.dir = .
source.include_exts = py,png,jpg,kv,atlas
source.include_patterns = data/*.png
# the build directories of buildozer must not end up inside of the APK
source.exclude_dirs = tests,bin,.buildozer,__pycache__

version.regex = VERSION = ['"](.*)['"]
version.filename = %(source.dir)s/pycam/Version.py

# The camera is used through the provider that Kivy brings along.  CameraX can be used
# instead by adding "camera4kivy,gestures4kivy" here plus the CameraX libraries to
# "android.gradle_dependencies" - see android/README.md.
#
# The pip dependencies of the Kivy recipe need a constraint - see pip-constraints.txt.  It is
# applied by build.sh, which is why the APK has to be built with that script.
requirements = python3,kivy,numpy,pillow,android

icon.filename = %(source.dir)s/data/icon.png
orientation = portrait
fullscreen = 0

# WRITE_EXTERNAL_STORAGE only has an effect up to Android 10; from Android 11 on the
# finished model is handed to the system, which files it in the Downloads folder
android.permissions = CAMERA, WRITE_EXTERNAL_STORAGE
android.api = 34
android.minapi = 24
# every architecture is built separately (Python and numpy are compiled for each of them),
# so only the one that all current phones use is enabled - add "armeabi-v7a" for old devices
android.archs = arm64-v8a
android.allow_backup = True
android.accept_sdk_license = True
android.enable_androidx = True

[buildozer]

log_level = 2
warn_on_root = 0
