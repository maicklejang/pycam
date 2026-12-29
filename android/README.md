# PyCAM 3D scanner for Android

An app that photographs an object on a turntable and turns the photos into a 3D model
(STL) - directly on the phone.  It uses the reconstruction of
[`pycam.Photogrammetry`](../docs/photogrammetry.md); only the user interface is specific to
the phone.

| screen | purpose |
| --- | --- |
| home | start a new scan or try the app without a camera |
| setup | distance and height of the phone, size of the object, number of photos, detail |
| capture | live image with the recognized object marked, reference photo, one button per photo |
| result | progress, preview of the model (one finger turns it, two move it, pinch magnifies, double tap resets), where to save it, export as STL |

The interface speaks Korean when the phone has a font that can draw Hangul - that is the
case on every Korean phone and on most others.  Without such a font the application stays
English instead of drawing empty boxes (`photo3d/texts.py`).

The live image is not the raw picture of the camera: it is turned upright (the sensor of a
phone camera is built in sideways, so its pictures arrive lying on their side) and the area
that the reconstruction would use is tinted.  Whether the object is recognized can therefore
be seen *before* the photo, together with a sentence that says what is wrong.  "turn the
image" corrects the direction by hand if the phone reports it wrongly; it is settled before
the first photo, because all photos of a session have to be turned the same way.  Turning
the pictures also converts the field of view of the camera, which is given across the width
of a picture - without that the reconstruction assumes a much wider lens and the model comes
out flat and far too small.  A phone that does not state both of its angles is left alone
instead of being guessed at.

The reference photo of the empty background is the first step and the one that decides
whether a scan works at all: it is what tells the object from everything behind it.  The
button for the photos stays disabled until the reference photo is there (or until it is
skipped deliberately, which only makes sense in front of an evenly colored surface).  After
every photo the app says what it recognized, so a series cannot be wasted silently.

The finished scan is stored in `Android/data/net.sourceforge.pycam.photo3d/files/scans/` on
the internal memory of the phone: the photos, `session.json`, `model.stl`, `preview.png` and -
with the texture switched on - `model.obj`, `model.mtl` and `model.png`.
No permission is needed for that directory - connect the phone to a computer or use a file
manager to fetch the STL file.

The reference photo is worth the ten seconds it costs.  Without it the object is told from
the background by color alone, and a white bottle on white paper is then recognized only
where its label is.  With it, the faint parts of the object are found as well: the model of
a rendered white bottle grew from 48 mm to 107 mm (its true height is 100 mm) when the
reference photo was there.

Put the phone at the middle of the object, not above it.  A camera that looks down leaves a
cap on top of the model that no number of photos removes - at 20 degrees a 70 mm object
comes out 75.6 mm tall, at 35 degrees 81.0 mm.  The setup screen says how steep the angle
is and how many millimetres it costs.  "measured height" is the way out when the phone
cannot go that low: measure the object with a ruler, and the cap is cut off there.

The result screen says whether a printer can make the model as it is: whether the surface
is closed, whether it consists of one piece, how much material it takes and how much of it
is thinner than a millimetre.  A model that is inside out or has loose pieces is repaired
before it is shown.

Turn the object, not the phone, and do not push the object sideways while you turn it.  The
carving intersects all the photos, so a photo in which the object sits somewhere else cuts
into the model.  A tolerance absorbs a few such photos, the rest are moved back to where a
turntable would have put them, and the result screen says how much had to be corrected.  A
hand-held scan of a glue stick went from 19 x 21 x 62 mm to 22 x 21 x 84 mm that way (the
object is 20 x 20 x 80).

How many photos may disagree is measured from the photos themselves.  A steady series is
intersected strictly, which is what makes it come out at its true size; a series that still
moves after the correction, or one in which a photo found the object badly, is given room.
On a glue stick of 20 x 20 x 80 mm this was the difference between 20.2 mm and 21.5 mm.

The quality levels spend on photo pixels rather than on voxels, because that is where the
exactness was measured to come from.  "fine" is now both more exact and twice as fast as it
was, with half the triangles.

When a model is ready, "send for printing" hands the file to any application of the phone
that can take it - a messenger, a mail, or the application of a printing service.

The steps between the photos do not have to be exact.  Turns that were off by 6 degrees
changed a measured model by less than half a millimetre, so turn the object roughly evenly
and spend the care on keeping it in the same spot instead.

The result screen offers the places that the model can be written to: the folder of the
scan, the folder of all scans and the Downloads folder of the phone.  A shared folder is
only offered when a file can really be created in it - from Android 11 on an application
may not write there directly, and the permission bits say otherwise.  On those versions the
finished files are handed to the system instead, which files them under `Download/PyCAM`.


## Installing the finished APK

Every build of the workflow "Build the Android app" attaches the APK to a release, so it can
be downloaded and installed without a GitHub account:

<https://github.com/maicklejang/pycam/releases/download/android-scanner/pycam-3d-scanner.apk>

The builds are signed with the same debug key, so a new version installs over the previous
one.  Android asks for the permission to install an application from an unknown source the
first time.


## Building the APK

### with GitHub Actions (no local setup)

The workflow [`android-apk.yml`](../.github/workflows/android-apk.yml) builds the APK.  Start
it under "Actions" -> "Build the Android app" -> "Run workflow" and download the artifact
`pycam-photo3d-apk` when it has finished.  The first build takes about half an hour, since the
Android SDK and the NDK are downloaded and Python, Kivy and numpy are compiled for ARM.  The
following builds reuse the cache and take about three minutes.

### locally (Linux)

```
sudo apt-get install --yes python3-pip openjdk-17-jdk zip unzip autoconf libtool \
    pkg-config zlib1g-dev libncurses-dev libffi-dev libssl-dev cmake ccache
pip install buildozer cython==0.29.36

android/build.sh                            # the result is android/bin/photo3d-*-debug.apk
android/build.sh android debug deploy run   # build, install via USB and start
```

Use `build.sh` instead of calling `buildozer` directly: it collects the modules of PyCAM and
applies `pip-constraints.txt`.  Without that constraint the build fails while installing the
pip dependencies of Kivy - the file describes the reason.

`prepare_package.py` copies the modules of the reconstruction into `android/pycam/` (that
directory is generated - do not edit it).  Everything else stays outside of the APK, so the
GTK interface and the toolpath generation of PyCAM are not part of the app.

The APK is built for `arm64-v8a`, which covers every phone of the last ten years.  Add
`armeabi-v7a` to `android.archs` in `buildozer.spec` for older devices - that doubles the
build time, since Python and numpy are compiled once per architecture.

### installing the APK

Copy the file onto the phone and open it.  Android asks whether apps from this source may be
installed - the APK is signed with a debug key, therefore it is not accepted by Google Play,
but it installs like any other sideloaded app.


## Trying the app on a computer

The same code runs on a desktop computer, which is the quickest way of looking at it:

```
pip install "kivy[base]" numpy pillow
python3 android/main.py --demo     # a virtual test object, no camera needed
python3 android/main.py            # uses a connected camera (webcam)
```


## Structure

```
android/
    main.py                     entry point (also usable on a desktop computer)
    buildozer.spec              build configuration of the APK
    prepare_package.py          collects the modules of PyCAM for the build
    data/icon.png               the icon (a model that the scanner produced itself)
    photo3d/
        app.py                  the application and the state of a scan
        screens.py              home, setup, capture and result screen
        camera_provider.py      camera4kivy (Android), Kivy camera, virtual demo camera
        analysis.py             the "check outline" feedback
        storage.py              where photos and models are stored
        widgets.py              small building blocks of the interface
```

The camera is used through a provider, so the app also runs where no camera exists: the demo
provider renders a virtual object on a turntable and is used by the automated interface test
(`pycam/Test/test_android_app.py`).


## The camera on the phone

The APK uses the Android camera provider that Kivy brings along (`android.hardware.Camera`
through pyjnius).  It needs no additional package, which keeps the build simple.

If that provider does not work on a device, the app can use CameraX through
[camera4kivy](https://pypi.org/project/camera4kivy/) instead - `camera_provider.py` prefers it
whenever it can be imported.  Two changes to `buildozer.spec` are needed:

```
requirements = python3,kivy,numpy,pillow,android,camera4kivy,gestures4kivy
android.gradle_dependencies = androidx.camera:camera-core:1.3.4, androidx.camera:camera-camera2:1.3.4, androidx.camera:camera-lifecycle:1.3.4, androidx.camera:camera-view:1.3.4, androidx.camera:camera-extensions:1.3.4
```

Both packages are pure Python and resolve together with the pinned `charset-normalizer` of
`buildozer.spec`, so no further change is needed.  Do not remove that pin: without it the
build fails while installing the dependencies of Kivy (see the comment in `buildozer.spec`).


## Known limitations

* The reconstruction is a "shape from silhouette" method: concave details that never appear in
  an outline (the inside of a cup, a hole in the top) are filled up.
* A scan takes about half a minute to two minutes on a phone, depending on the detail level.
* The interface is in English.
* The camera of the phone is used through Kivy's own provider (see above); that path could not
  be tried out on a device while the app was written.
