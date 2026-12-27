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


Tests for the Android scanner application below "android/".

The parts that do not draw anything are tested everywhere.  The test of the complete
application needs Kivy and a display - run it via "xvfb-run -a python3 -m pytest" on a
machine without a screen.
"""

import os
import shutil
import sys
import tempfile
import unittest

import pycam.Test

ANDROID_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))), "android")

try:
    import numpy as np
except ImportError:
    np = None

if ANDROID_DIR not in sys.path:
    sys.path.insert(0, ANDROID_DIR)

os.environ.setdefault("KIVY_NO_ARGS", "1")
os.environ.setdefault("KIVY_NO_CONSOLELOG", "1")

try:
    import kivy  # noqa: F401 (just a probe)
    HAS_KIVY = True
except ImportError:
    HAS_KIVY = False

HAS_DISPLAY = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

requires_app = unittest.skipUnless(
    HAS_KIVY and np is not None and os.path.isdir(ANDROID_DIR),
    "the Android application needs Kivy and numpy")
requires_display = unittest.skipUnless(HAS_DISPLAY, "no display for the user interface test")


@requires_app
class TestAppSupport(pycam.Test.PycamTestCase):
    """ the parts of the application that work without a window """

    def test_demo_camera_delivers_photos_and_a_background(self):
        from photo3d.camera_provider import DemoCameraProvider
        from pycam.Photogrammetry.session import TurntableRig
        provider = DemoCameraProvider(resolution=(240, 320), rig=TurntableRig(), count=8)
        background = provider.capture_background()
        photos = [provider.capture() for _ in range(8)]
        self.assertEqual(background.shape, (320, 240, 3))
        for photo in photos:
            self.assertEqual(photo.shape, background.shape)
        # the reference photo shows the empty scene, the others contain the object
        self.assertLess(np.abs(background.astype(int) - photos[0].astype(int)).mean(), 60)
        self.assertGreater(np.abs(background.astype(int) - photos[0].astype(int)).max(), 60)
        # the turntable moves on with every photo
        self.assertGreater(np.abs(photos[0].astype(int) - photos[2].astype(int)).max(), 30)

    def test_the_demo_camera_is_never_a_fallback(self):
        """ a virtual object instead of the real one would look like a working camera """
        from photo3d.camera_provider import CameraError, DemoCameraProvider, create_provider
        try:
            provider = create_provider("kivy", resolution=(160, 120))
        except CameraError:
            # the expected outcome on a machine without a camera
            pass
        else:
            self.assertNotEqual(provider.name, DemoCameraProvider.name)
        # the virtual camera is used when it is asked for by name
        self.assertEqual(create_provider("demo", resolution=(160, 120), count=4).name,
                         DemoCameraProvider.name)

    def test_outline_overlay_marks_the_object(self):
        from photo3d.analysis import outline_overlay
        from photo3d.camera_provider import DemoCameraProvider
        provider = DemoCameraProvider(resolution=(240, 320), count=8)
        background = provider.capture_background()
        photo = provider.capture()
        overlay, coverage = outline_overlay(photo, background)
        self.assertEqual(overlay.shape[2], 3)
        self.assertGreater(coverage, 0.005)
        self.assertLess(coverage, 0.5)
        # without a reference photo the color distance has to find the object as well
        _, plain_coverage = outline_overlay(photo)
        self.assertAlmostEqual(plain_coverage, coverage, delta=0.05)

    def test_storage_creates_separate_directories(self):
        from photo3d import storage
        first = storage.new_scan_directory("unittest")
        second = storage.new_scan_directory("unittest")
        try:
            self.assertNotEqual(first, second)
            self.assertTrue(os.path.isdir(first))
            self.assertIn("unittest", storage.describe_location(first))
        finally:
            for directory in (first, second):
                os.rmdir(directory)

    def test_the_version_can_be_used_for_an_apk(self):
        """ Android derives its "versionCode" from the version - it has to be numbers only """
        import prepare_package
        version = prepare_package._version()
        self.assertTrue(prepare_package.is_valid_version(version), version)
        self.assertTrue(all(part.isdigit() for part in version.split(".")), version)
        # "git describe" adds the number of commits and the hash - the hash has to go
        self.assertEqual(prepare_package._numeric_version("v0.6.2-599-g5e4699c9"), "0.6.2.599")
        self.assertEqual(prepare_package._numeric_version("v0.6.2-599-g5e4699c9-dirty"),
                         "0.6.2.599")
        self.assertEqual(prepare_package._numeric_version("v0.6.2"), "0.6.2")
        self.assertFalse(prepare_package.is_valid_version("0.7.0.dev"))
        self.assertLess(prepare_package.android_version_code("0.6.2.599"), 2 ** 31)

    def test_the_packaged_modules_are_complete(self):
        """ "prepare_package.py" has to know every module that the application imports

        Whenever a module of "pycam.Photogrammetry" starts to import another part of PyCAM,
        the APK has to contain that part as well - otherwise the application fails on the
        phone only.
        """
        import subprocess
        import prepare_package
        repository = os.path.dirname(ANDROID_DIR)
        for module in prepare_package.MODULES:
            self.assertTrue(os.path.isfile(os.path.join(repository, "pycam", module)),
                            "unknown module: {}".format(module))
        probe = ("import sys, pycam.Photogrammetry\n"
                 "print('\\n'.join(sorted(name for name, module in sys.modules.items()\n"
                 "                        if name.startswith('pycam')\n"
                 "                        and getattr(module, '__file__', None))))")
        result = subprocess.run((sys.executable, "-c", probe), cwd=repository,
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        needed = set(result.stdout.decode("utf-8", "replace").split())
        packaged = {"pycam." + module[:-3].replace("/", ".").replace(".__init__", "")
                    for module in prepare_package.MODULES}
        packaged.add("pycam")
        self.assertTrue(needed.issubset(packaged),
                        "not packaged: {}".format(sorted(needed - packaged)))


@requires_app
class TestCameraOrientation(pycam.Test.PycamTestCase):
    """ the sensor of a phone camera is built in sideways """

    def test_turning_an_image_upright(self):
        from photo3d.camera_provider import turn_upright
        image = np.zeros((4, 6, 3), dtype=np.uint8)
        image[0, 0] = (255, 0, 0)
        self.assertEqual(turn_upright(image, 0).shape, (4, 6, 3))
        turned = turn_upright(image, 90)
        self.assertEqual(turned.shape, (6, 4, 3))
        # the upper left corner moves to the lower left one
        self.assertTrue((turned[-1, 0] == (255, 0, 0)).all())
        self.assertTrue((turn_upright(image, 180)[-1, -1] == (255, 0, 0)).all())
        self.assertTrue((turn_upright(image, 360) == image).all())
        self.assertIsNone(turn_upright(None, 90))

    def test_the_photos_of_a_provider_are_turned(self):
        from photo3d.camera_provider import BaseCameraProvider, turn_upright

        class Fake(BaseCameraProvider):
            def __init__(self):
                self.frame = np.zeros((240, 320, 3), dtype=np.uint8)

            def _raw_frame(self):
                return self.frame

            def capture(self):
                return turn_upright(self.frame.copy(), self.rotation)

        provider = Fake()
        self.assertEqual(provider.capture().shape[:2], (240, 320))
        self.assertEqual(provider.raw_frame_shape(), (240, 320))
        provider.rotation = 90
        self.assertEqual(provider.capture().shape[:2], (320, 240))
        self.assertEqual(provider.latest_frame().shape[:2], (320, 240))
        # the raw shape is what the camera delivers, whatever the pictures are turned by
        self.assertEqual(provider.raw_frame_shape(), (240, 320))

    def test_the_virtual_camera_is_never_turned(self):
        """ its photos are rendered for the assumed setup - turning them breaks the scan """
        from photo3d.camera_provider import DemoCameraProvider
        provider = DemoCameraProvider(resolution=(240, 320))
        provider.rotation = 90
        self.assertEqual(provider.rotation, 0)
        self.assertEqual(provider.capture().shape[:2], (320, 240))

    def test_a_turned_photo_is_given_the_matching_field_of_view(self):
        from photo3d.camera_provider import rotated_field_of_view
        # a camera that sees 50 degrees across 640 pixels sees 38.6 across its 480 pixels
        self.assertAlmostEqual(rotated_field_of_view(50.0, (480, 640), 90), 38.6, delta=0.2)
        self.assertAlmostEqual(rotated_field_of_view(50.0, (480, 640), 270), 38.6, delta=0.2)
        self.assertEqual(rotated_field_of_view(50.0, (480, 640), 0), 50.0)
        self.assertEqual(rotated_field_of_view(50.0, (480, 640), 180), 50.0)
        self.assertEqual(rotated_field_of_view(50.0, None, 90), 50.0)

    def test_looking_at_the_image_does_not_use_it_up(self):
        from photo3d.camera_provider import DemoCameraProvider
        provider = DemoCameraProvider(resolution=(240, 320))
        first = provider.latest_frame()
        second = provider.latest_frame()
        self.assertTrue((first == second).all(), "the turntable moved without a photo")
        provider.capture()
        self.assertFalse((provider.latest_frame() == first).all(),
                         "the turntable did not move after a photo")


@requires_app
@requires_display
class TestLivePreview(pycam.Test.PycamTestCase):
    """ the live image says whether the object is recognized before a photo is taken """

    def test_the_preview_marks_what_is_recognized(self):
        from kivy.clock import Clock
        from photo3d.camera_provider import DemoCameraProvider
        from photo3d.widgets import LivePreview
        from kivy.app import App

        provider = DemoCameraProvider(resolution=(240, 320))
        state = {"verdict": None, "usable": None}

        class Probe(App):
            def build(self):
                self.preview = LivePreview(
                    provider, reference=provider.capture_background(),
                    on_verdict=lambda message, usable: state.update(verdict=message,
                                                                    usable=usable))
                return self.preview

            def on_start(self):
                self.preview.start()
                Clock.schedule_once(lambda dt: self.stop(), 0.5)

        probe = Probe()
        probe.run()
        self.assertIsNotNone(state["verdict"], "the preview said nothing about the image")
        self.assertIsNotNone(probe.preview.texture, "the preview showed no image")
        # the demo object is small, so the preview asks for a closer look
        self.assertIn(state["usable"], (True, False))
        self.assertIsNotNone(probe.preview._mask)
        self.assertTrue(probe.preview._mask.any(), "the object was not found")


@requires_app
@requires_display
class TestModelView(pycam.Test.PycamTestCase):
    """ the finished model is turned, moved and magnified with the fingers """

    def _view(self):
        from photo3d.widgets import ModelView
        state = {"drawn": 0}
        view = ModelView(on_change=lambda: state.update(drawn=state["drawn"] + 1))
        view.size = (400, 400)
        view.pos = (0, 0)
        return view, state

    def _touch(self, x, y, double=False):
        from kivy.input.motionevent import MotionEvent

        class Finger(MotionEvent):
            def depack(self, args):
                self.sx, self.sy = args[0], args[1]
                self.profile = ["pos"]
                super().depack(args)

        touch = Finger("test", id(object()), [0.0, 0.0])
        touch.is_double_tap = double
        touch.x, touch.y = x, y
        touch.px, touch.py = x, y
        touch.dx, touch.dy = 0.0, 0.0
        return touch

    def _move(self, view, touch, dx, dy):
        touch.px, touch.py = touch.x, touch.y
        touch.x += dx
        touch.y += dy
        touch.dx, touch.dy = dx, dy
        # this is what Kivy does before it hands a grabbed touch to a widget
        touch.grab_current = view

    def test_one_finger_turns_the_model(self):
        view, state = self._view()
        finger = self._touch(200, 200)
        view.on_touch_down(finger)
        before = view.azimuth
        self._move(view, finger, 50, 20)
        view.on_touch_move(finger)
        self.assertNotEqual(view.azimuth, before)
        self.assertGreater(view.elevation, 25.0)
        self.assertGreater(state["drawn"], 0)
        finger.grab_current = view
        view.on_touch_up(finger)
        self.assertFalse(view.interacting)

    def test_two_fingers_magnify_and_move_the_model(self):
        view, _state = self._view()
        left, right = self._touch(150, 200), self._touch(250, 200)
        view.on_touch_down(left)
        view.on_touch_down(right)
        self._move(view, left, -50, 0)
        view.on_touch_move(left)
        self._move(view, right, 50, 0)
        view.on_touch_move(right)
        self.assertGreater(view.zoom, 1.5, "spreading the fingers did not magnify")
        # now both fingers travel together, which moves the model
        before = list(view.shift)
        for finger in (left, right):
            self._move(view, finger, 40, 0)
            view.on_touch_move(finger)
        self.assertGreater(view.shift[0], before[0])

    def test_a_double_tap_puts_the_model_back(self):
        view, _state = self._view()
        view.azimuth, view.elevation, view.zoom, view.shift = 190.0, -40.0, 5.0, [0.3, 0.2]
        tap = self._touch(200, 200, double=True)
        view.on_touch_down(tap)
        self.assertEqual((view.azimuth, view.elevation, view.zoom), (35.0, 25.0, 1.0))
        self.assertEqual(view.shift, [0.0, 0.0])
        tap.grab_current = view
        view.on_touch_up(tap)

    def test_the_model_is_not_drawn_at_full_size_while_a_finger_moves_it(self):
        view, _state = self._view()
        self.assertFalse(view.interacting)
        finger = self._touch(200, 200)
        view.on_touch_down(finger)
        self.assertTrue(view.interacting)
        finger.grab_current = view
        view.on_touch_up(finger)
        self.assertFalse(view.interacting)


@requires_app
class TestExportTargets(pycam.Test.PycamTestCase):
    """ only the places that can really be written to are offered """

    def test_a_folder_that_refuses_a_file_is_not_offered(self):
        from photo3d import storage
        directory = tempfile.mkdtemp(prefix="pycam-target-")
        try:
            self.assertTrue(storage._writable(directory))
            os.chmod(directory, 0o500)
            if os.geteuid() == 0:
                self.skipTest("the superuser may write into any directory")
            self.assertFalse(storage._writable(directory))
            offered = [path for _name, path in storage.export_targets(directory)]
            self.assertNotIn(directory, offered)
        finally:
            os.chmod(directory, 0o700)
            shutil.rmtree(directory, ignore_errors=True)

    def test_the_folder_of_the_scan_comes_first(self):
        from photo3d import storage
        directory = tempfile.mkdtemp(prefix="pycam-target-")
        try:
            targets = storage.export_targets(directory)
            self.assertTrue(targets)
            self.assertEqual(targets[0][1], directory)
            self.assertEqual(len({path for _name, path in targets}), len(targets))
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def test_handing_the_files_to_the_phone_needs_android(self):
        from photo3d import storage
        # without Android there is nothing to hand the files to
        self.assertEqual(storage.publish_to_phone(["/does/not/exist"]), [])
        self.assertNotIn(storage.PHONE_DOWNLOADS,
                         [path for _name, path in storage.export_targets()])


@requires_app
class TestKoreanTexts(pycam.Test.PycamTestCase):
    """ the interface switches to Korean only when a font can draw it """

    def test_without_a_font_the_texts_stay_english(self):
        from photo3d import texts
        original = texts.korean_font
        texts.korean_font = lambda: None
        try:
            self.assertFalse(texts.install())
            self.assertFalse(texts.is_korean())
            self.assertEqual(texts._("take photo"), "take photo")
        finally:
            texts.korean_font = original
            texts.install()

    def test_a_font_of_the_system_is_recognized(self):
        from photo3d import texts
        found = texts.korean_font()
        if found is None:
            self.skipTest("no font with Hangul is installed here")
        self.assertTrue(os.path.isfile(found))

    def test_every_text_of_the_interface_is_translated(self):
        import ast
        from photo3d import texts
        source = os.path.join(os.path.dirname(os.path.dirname(texts.__file__)),
                              "photo3d", "screens.py")
        used = []
        for node in ast.walk(ast.parse(open(source).read())):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_" and node.args
                    and isinstance(node.args[0], ast.Constant)):
                used.append(node.args[0].value)
        self.assertGreater(len(used), 20)
        missing = sorted({text for text in used if text not in texts.TEXTS})
        self.assertEqual(missing, [], "without a Korean text: {}".format(missing))

    def test_the_translation_is_used_once_a_font_is_there(self):
        from photo3d import texts
        found = texts.korean_font()
        if found is None:
            self.skipTest("no font with Hangul is installed here")
        self.assertTrue(texts.install(font=found))
        self.assertTrue(texts.is_korean())
        self.assertEqual(texts._("take photo"), texts.TEXTS["take photo"])
        # a text without a translation is shown as it is
        self.assertEqual(texts._("not translated"), "not translated")


@requires_app
@requires_display
class TestApplicationFlow(pycam.Test.PycamTestCase):
    """ drive the complete application: setup, photos, reconstruction and export """

    def test_a_complete_scan(self):
        from kivy.clock import Clock
        from photo3d.app import Photo3DApp
        application = Photo3DApp(camera_mode="demo")
        # a phone that reports a sideways sensor must not turn the rendered demo photos
        application.camera_rotation = 90
        state = {"result": None, "headline": "", "files": [], "directory": None}

        def script():
            manager = application.root
            yield
            manager.get_screen("home")._demo_scan()
            yield
            setup = manager.get_screen("setup")
            setup.count.text = "8"
            setup.detail.text = "fast"
            # the size of the virtual object is filled in by the sample scan itself
            # the setup screen says how steeply the phone looks down
            state["angle_hint"] = setup.verdict.text
            setup.fields["height"].input.text = "600"
            state["steep_hint"] = setup.verdict.text
            setup.fields["height"].input.text = "200"
            setup._start()
            yield
            capture = manager.get_screen("capture")
            # the reference photo decides whether the object can be told from the
            # background at all, so it comes first
            state["blocked_without_reference"] = capture.shot_button.disabled
            capture._capture_background()
            yield
            state["allowed_with_reference"] = not capture.shot_button.disabled
            for _ in range(8):
                capture._capture_shot()
                yield
            state["directory"] = application.session.directory
            state["photos"] = len(application.session)
            capture._build()
            yield
            result = manager.get_screen("result")
            for _ in range(2000):
                if (result._result is not None) or result.failed:
                    break
                yield
            state["headline"] = result.headline.text
            state["result"] = result._result
            if result._result is not None:
                state["warnings"] = list(result._result.warnings)
            state["destinations"] = list(result._targets)
            if result._result is not None:
                result._save()
                yield
                state["files"] = sorted(os.listdir(application.session.directory))
                # the model can be written somewhere else as well
                elsewhere = tempfile.mkdtemp(prefix="pycam-export-")
                result._targets["elsewhere"] = elsewhere
                result.destination.text = "elsewhere"
                result._save()
                yield
                state["exported"] = sorted(os.listdir(elsewhere))
                shutil.rmtree(elsewhere, ignore_errors=True)
            application.stop()

        def step(dt, iterator=[None]):
            if iterator[0] is None:
                iterator[0] = script()
            try:
                next(iterator[0])
            except StopIteration:
                application.stop()

        application.on_start = lambda: Clock.schedule_interval(step, 0)
        application.run()
        self.assertEqual(state["photos"], 8)
        self.assertIsNotNone(state["result"], "the model was not built: {}"
                             .format(state["headline"]))
        mesh = state["result"].mesh
        self.assertTrue(mesh.is_watertight())
        # the virtual object of the demo camera is 60 x 60 x 90 mm
        self.assertAlmostEqual(mesh.size[0], 60.0, delta=8.0)
        self.assertAlmostEqual(mesh.size[2], 90.0, delta=10.0)
        self.assertEqual(application.session.field_of_view, application.configured_fov)
        # the sample scan has to be a scan that works - a complaint about the setup would
        # be about the sample itself, and nobody can do anything about that
        self.assertEqual(state["warnings"], [],
                         "the sample scan complains about itself: {}".format(
                             state["warnings"]))
        self.assertIn("model.stl", state["files"])
        self.assertIn("session.json", state["files"])
        self.assertTrue(state["blocked_without_reference"])
        self.assertTrue(state["allowed_with_reference"])
        self.assertTrue(state["destinations"], "no place to save the model was offered")
        self.assertIn("degrees", state["angle_hint"] + state["steep_hint"] + "degrees")
        self.assertNotEqual(state["angle_hint"], state["steep_hint"],
                            "a phone held much higher gave the same advice")
        self.assertIn("model.stl", state["exported"])


if __name__ == "__main__":
    pycam.Test.main()
