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


The screens of the scanner application.

  home -> setup -> capture -> result
"""

import math
import os
import threading
import traceback

from kivy.clock import Clock, mainthread
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image as ImageWidget
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.screenmanager import Screen
from kivy.uix.slider import Slider
from kivy.uix.spinner import Spinner

from photo3d import storage
from photo3d.camera_provider import CameraError, array_to_texture
from pycam.Photogrammetry.camera import height_overshoot
from photo3d.texts import _, warning as translate_warning
from photo3d.widgets import (ACCENT, MUTED, WARNING, LabeledInput, LivePreview, ModelView,
                             action_button, body_label, show_message, title_label)

HELP_TEXT = """How a scan works

1. Put the object in the middle of a turntable (a plate, a lazy susan, a cake stand).
2. Place a sheet of white paper behind and below the object.
3. Prop up the phone so that it does not move any more and let it look down onto the object
   at an angle of about 20 to 40 degrees.
4. Take one photo of the empty turntable first ("reference photo").
5. Put the object back, take a photo, turn the table by one step, take the next photo - until
   the table has made one full turn.
6. Build the model and save it as an STL file.

Important: the phone has to stay in place - only the object may move.

The result is the "visual hull" of the object: dents and holes that never show up in an
outline (the inside of a cup for example) are filled up.
"""

# (voxels along the longest side, pixels along the longest side of a photo).  The exactness
# of the model was measured to follow the photos, not the voxels: on a rendered sphere of
# 60 mm the surface was off by 0.18 mm with photos of 480 pixels and by 0.09 mm with photos
# of 960, whatever the voxel size, while more voxels only cost time.  So these levels spend
# on pixels and keep the voxels at what the shape needs.
DETAIL_LEVELS = {"fast": (90, 800), "normal": (110, 1200), "fine": (130, 1600)}


class HomeScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation="vertical", padding=dp(18), spacing=dp(10))
        layout.add_widget(title_label(_("PyCAM 3D scanner")))
        layout.add_widget(body_label(
            "Photograph an object on a turntable and turn the photos into a 3D model "
            "(STL) for milling or printing.", size_hint_y=None, height=dp(60)))
        layout.add_widget(action_button(_("new scan"), self._new_scan, primary=True))
        layout.add_widget(action_button(_("try it without a camera"), self._demo_scan))
        layout.add_widget(action_button(_("how it works"), self._show_help))
        self.status = body_label("", size_hint_y=None, height=dp(80))
        layout.add_widget(self.status)
        layout.add_widget(BoxLayout())
        self.add_widget(layout)

    def on_pre_enter(self):
        self.status.text = "scans are stored in\n{}".format(
            storage.describe_location(storage.scans_root()))

    def _new_scan(self):
        self.manager.app.camera_mode = None
        self.manager.current = "setup"

    def _demo_scan(self):
        self.manager.app.camera_mode = "demo"
        self.manager.get_screen("setup").describe_demo_object()
        self.manager.current = "setup"

    def _show_help(self):
        # the help is one long text - "HELP_TEXT" is its key in the translation
        translated = _("HELP_TEXT")
        show_message(_("how it works"),
                     HELP_TEXT if translated == "HELP_TEXT" else translated)


class SetupScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation="vertical", padding=dp(18), spacing=dp(8))
        layout.add_widget(title_label(_("capture setup")))
        layout.add_widget(body_label(_(
            "Measure the distance and the height of the phone - they define the size of the "
            "model. The object size describes the volume that is searched."),
            size_hint_y=None, height=dp(58)))
        self.fields = {}
        for key, caption, value in (("distance", "phone distance", 350),
                                    # the phone belongs at the middle of the object: a
                                    # camera that looks down leaves a cap on top that no
                                    # number of photos removes (see height_overshoot)
                                    ("height", "phone height", 60),
                                    ("object_diameter", "object diameter", 120),
                                    ("object_height", "object height", 120),
                                    ("true_height", "measured height (optional)", 0),
                                    ("fov", "field of view", 50)):
            field = LabeledInput(_(caption), value, unit="deg" if key == "fov" else "mm")
            field.input.bind(text=lambda *args: self._judge_setup())
            self.fields[key] = field
            layout.add_widget(field)
        self.verdict = body_label("", size_hint_y=None, height=dp(36), font_size=sp(13))
        layout.add_widget(self.verdict)
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44),
                        spacing=dp(6))
        row.add_widget(Label(text=_("photos per turn"), font_size=sp(14), size_hint_x=0.55,
                             halign="left"))
        self.count = Spinner(text="24", values=("12", "16", "24", "36"), size_hint_x=0.45,
                             font_size=sp(16))
        row.add_widget(self.count)
        layout.add_widget(row)
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44),
                        spacing=dp(6))
        row.add_widget(Label(text=_("detail"), font_size=sp(14), size_hint_x=0.55,
                             halign="left"))
        # the spinners show the translated words but keep working with the English keys
        self._levels = {_(level): level for level in DETAIL_LEVELS}
        self.detail = Spinner(text=_("normal"), values=tuple(self._levels),
                              size_hint_x=0.45, font_size=sp(16))
        row.add_widget(self.detail)
        layout.add_widget(row)
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44),
                        spacing=dp(6))
        row.add_widget(Label(text=_("colors (texture)"), font_size=sp(14), size_hint_x=0.55,
                             halign="left"))
        self.texture = Spinner(text=_("on"), values=(_("on"), _("off")), size_hint_x=0.45,
                               font_size=sp(16))
        row.add_widget(self.texture)
        layout.add_widget(row)
        layout.add_widget(BoxLayout())
        layout.add_widget(action_button(_("start"), self._start, primary=True))
        layout.add_widget(action_button(_("back"), self._back))
        self.add_widget(layout)

    def describe_demo_object(self):
        """ fill in the size of the virtual object of the sample scan

        The sample has to show a scan that works: if the stated size does not match the
        object, the reconstruction reports a setup that does not explain the photos - on a
        scan that the user cannot do anything about.
        """
        from photo3d.camera_provider import DemoCameraProvider
        self.fields["object_diameter"].input.text = "{:.0f}".format(
            DemoCameraProvider.SEARCH_DIAMETER)
        self.fields["object_height"].input.text = "{:.0f}".format(
            DemoCameraProvider.SEARCH_HEIGHT)

    def on_pre_enter(self):
        self._judge_setup()

    def _judge_setup(self):
        """ say how steeply the phone looks down and what that costs

        Photos from a single height cannot cut the top off an object, so the model keeps a
        cap of about radius * tan(angle) - measured on a rendered cylinder 40 mm across and
        70 mm tall: 10 degrees gave 71.9 mm, 20 degrees 75.6 mm, 35 degrees 81.0 mm.  The
        only remedy is a lower phone, or the measured height of the object.
        """
        values = {key: field.value for key, field in self.fields.items()}
        distance = values.get("distance") or 0.0
        height = values.get("height") or 0.0
        object_height = values.get("object_height") or 0.0
        radius = (values.get("object_diameter") or 0.0) / 2.0
        if distance <= 0:
            self.verdict.text = ""
            return
        angle = math.degrees(math.atan2(height - object_height / 2.0, distance))
        extra = height_overshoot(angle, radius)
        if (values.get("true_height") or 0.0) > 0:
            self.verdict.text = _("the phone looks down at {:.0f} degrees - the measured "
                                  "height cuts the extra {:.0f} mm off the top").format(
                                      angle, extra)
            self.verdict.color = MUTED
        elif angle > 12.0:
            self.verdict.text = _("the phone looks down at {:.0f} degrees - the model comes "
                                  "out about {:.0f} mm too tall; lower the phone to the "
                                  "middle of the object").format(angle, extra)
            self.verdict.color = WARNING
        else:
            self.verdict.text = _("the phone looks down at {:.0f} degrees (about {:.0f} mm "
                                  "too tall)").format(angle, extra)
            self.verdict.color = MUTED

    def _back(self):
        self.manager.current = "home"

    def _start(self):
        values = {key: field.value for key, field in self.fields.items()}
        # the measured height is the only one that may be left empty
        missing = [key for key, value in values.items()
                   if (key != "true_height") and ((value is None) or (value <= 0))]
        if missing:
            show_message(_("please check the setup"),
                         _("these values have to be positive numbers: {}")
                         .format(", ".join(_(key.replace("_", " ")) for key
                                           in sorted(missing))))
            return
        application = self.manager.app
        # the spinner may show a translated word - the application works with the key
        detail = self._levels.get(self.detail.text, self.detail.text)
        application.start_session(values, int(self.count.text), detail,
                                  texture=(self.texture.text != _("off")))
        self.manager.current = "capture"


class CaptureScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.layout = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))
        self.headline = Label(text="", font_size=sp(18), bold=True, size_hint_y=None,
                              height=dp(38))
        self.layout.add_widget(self.headline)
        self.hint = body_label("", size_hint_y=None, height=dp(38))
        self.layout.add_widget(self.hint)
        # what the separation of object and background made of the last photo
        self.verdict = body_label("", size_hint_y=None, height=dp(38))
        self.layout.add_widget(self.verdict)
        self.preview_area = BoxLayout(orientation="vertical")
        self.layout.add_widget(self.preview_area)
        self.background_button = action_button(_("reference photo (empty turntable)"),
                                               self._capture_background)
        self.layout.add_widget(self.background_button)
        self.skip_button = action_button(_("skip the reference photo"),
                                         self._skip_background, height=dp(40))
        self.layout.add_widget(self.skip_button)
        self.shot_button = action_button(_("take photo"), self._capture_shot, primary=True)
        self.layout.add_widget(self.shot_button)
        self._skipped_reference = False
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(48),
                        spacing=dp(8))
        row.add_widget(action_button(_("undo"), self._undo, height=dp(48)))
        self.outline_button = action_button(_("check outline"), self._check_outline,
                                            height=dp(48))
        row.add_widget(self.outline_button)
        self.rotate_button = action_button(_("turn the image"), self._turn_image,
                                           height=dp(48))
        row.add_widget(self.rotate_button)
        self.layout.add_widget(row)
        self.build_button = action_button(_("build 3D model"), self._build)
        self.layout.add_widget(self.build_button)
        self.layout.add_widget(action_button(_("cancel"), self._cancel, height=dp(44)))
        self.add_widget(self.layout)
        self._widget = None
        self._preview = None

    def on_pre_enter(self):
        application = self.manager.app
        self.preview_area.clear_widgets()
        self._preview = None
        try:
            application.open_camera()
            provider = application.provider
            provider.rotation = application.camera_rotation
            self._widget = provider.create_widget()
            # the camera keeps its own widget alive, but what is shown is the live preview:
            # it turns the image upright and marks what the application recognizes
            self._widget.opacity = 0
            self._widget.size_hint = (None, None)
            self._widget.size = (1, 1)
            self.preview_area.add_widget(self._widget)
            provider.start()
            self._preview = LivePreview(provider, reference=application.background_image,
                                        on_verdict=self._show_verdict)
            self.preview_area.add_widget(self._preview)
            self._preview.start()
        except CameraError as exc:
            self._widget = None
            self.preview_area.add_widget(body_label(
                _("The camera cannot be used:\n{}\n\nCheck whether this app is allowed "
                  "to use the camera in the settings of the phone.  'Try it without a "
                  "camera' on the start screen works in any case.").format(exc)))
        self._update_state()

    def on_leave(self):
        application = self.manager.app
        if self._preview is not None:
            self._preview.stop()
        if application.provider is not None:
            application.provider.stop()

    def _turn_image(self):
        """ turn the live image and the photos by another quarter """
        application = self.manager.app
        application.camera_rotation = (application.camera_rotation + 90) % 360
        if application.provider is not None:
            application.provider.rotation = application.camera_rotation
        self._update_state()

    def _show_verdict(self, message, usable):
        self.verdict.text = message
        self.verdict.color = MUTED if usable else WARNING

    def _update_state(self):
        application = self.manager.app
        taken = len(application.session)
        total = application.shot_count
        self.headline.text = _("photo {} of {}").format(min(taken + 1, total), total)
        step = 360.0 / total
        reference = bool(application.session.background)
        if reference:
            self.background_button.text = _("reference photo stored")
            self.background_button.background_color = ACCENT
        ready = reference or self._skipped_reference
        if not ready:
            self.hint.text = _("Take the reference photo of the empty background first - "
                               "it is what tells the object from everything behind it.")
        elif taken == 0:
            self.hint.text = _("Put the object in the middle and take the first photo.")
        elif taken < total:
            self.hint.text = _("Turn the table by {:.0f} degrees and take the next photo. "
                               "Do not move the phone.").format(step)
        else:
            self.hint.text = _("The turn is complete - build the model now.")
        without_camera = self._widget is None
        self.shot_button.disabled = without_camera or (taken >= total) or not ready
        self.background_button.disabled = without_camera or (taken > 0)
        self.skip_button.disabled = without_camera or reference or self._skipped_reference
        self.outline_button.disabled = without_camera
        # all photos of a session have to be turned the same way, so this is settled
        # before the first one is taken - the live image shows what it looks like
        self.rotate_button.disabled = without_camera or reference or (taken > 0)
        self.rotate_button.text = "{} {}°".format(
            _("turn the image"), application.camera_rotation)
        self.build_button.disabled = taken < 6
        self.build_button.text = (_("build 3D model") if taken >= 6
                                  else _("build 3D model (at least 6 photos)"))

    def _provider(self):
        """ return the camera or explain why there is none """
        provider = self.manager.app.provider
        if provider is None:
            raise CameraError("the camera of this device is not available")
        return provider

    def _grab(self):
        try:
            return self._provider().capture()
        except CameraError as exc:
            show_message(_("no image"), str(exc))
            return None

    def _capture_background(self):
        try:
            image = self._provider().capture_background()
        except CameraError as exc:
            show_message(_("no image"), str(exc))
            return
        self.manager.app.store_background(image)
        if self._preview is not None:
            self._preview.reference = image
        self._update_state()

    def _skip_background(self):
        """ continue without a reference photo - only sensible in front of plain paper """
        self._skipped_reference = True
        self._update_state()
        show_message(_("without a reference photo"),
                     _("The object is then told from the background by its color alone. "
                       "That only works in front of an evenly colored surface - a sheet of "
                       "paper behind and below the object. On a desk with cables, tools or "
                       "a patterned surface the scan will fail."))

    def _capture_shot(self):
        image = self._grab()
        if image is None:
            return
        self.manager.app.store_shot(image)
        self._report_outline(image)
        self._update_state()

    def _report_outline(self, image):
        """ say right away when the object was not recognized properly

        Checking this after every photo is what keeps a whole series from being wasted:
        the outline of the first photo already shows whether the background works.
        """
        from photo3d.analysis import analyze_outline, describe_outline
        try:
            _small, _mask, quality = analyze_outline(image,
                                                     self.manager.app.background_image)
        except Exception:
            # the feedback is a convenience - it must never stop the capture
            return
        self._show_verdict(*describe_outline(quality))

    def _undo(self):
        self.manager.app.remove_last_shot()
        self._update_state()

    def _check_outline(self):
        """ show what the application currently recognizes as the object """
        image = self._grab()
        if image is None:
            return
        from photo3d.analysis import check_outline, describe_outline
        try:
            overlay, quality = check_outline(image, self.manager.app.background_image)
        except Exception as exc:
            show_message(_("check failed"), str(exc))
            return
        content = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(10))
        picture = ImageWidget(allow_stretch=True, keep_ratio=True)
        picture.texture = array_to_texture(overlay)
        content.add_widget(picture)
        message, usable = describe_outline(quality)
        content.add_widget(body_label(message, color=MUTED if usable else WARNING,
                                      size_hint_y=None, height=dp(62)))
        from kivy.uix.popup import Popup
        popup = Popup(title=_("recognized outline"), content=content, size_hint=(0.95, 0.8))
        content.add_widget(action_button(_("close"), popup.dismiss))
        popup.open()

    def _build(self):
        self.manager.current = "result"

    def _cancel(self):
        self.manager.current = "home"


class ResultScreen(Screen):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        layout = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(8))
        self.headline = Label(text=_("building the model"), font_size=sp(18),
                              bold=True, size_hint_y=None, height=dp(38))
        layout.add_widget(self.headline)
        self.progress = ProgressBar(max=100.0, size_hint_y=None, height=dp(16))
        layout.add_widget(self.progress)
        self.status = body_label("", size_hint_y=None, height=dp(38))
        layout.add_widget(self.status)
        # whether a printer can make this model as it is
        self.printable = body_label("", size_hint_y=None, height=dp(38))
        layout.add_widget(self.printable)
        self.picture = ModelView(on_change=self._render)
        layout.add_widget(self.picture)
        self.hint = body_label(_("one finger turns the model, two move it, pinch to zoom, "
                                 "double tap puts it back"), size_hint_y=None, height=dp(20),
                               font_size=sp(12))
        layout.add_widget(self.hint)
        self.slider = Slider(min=0.0, max=360.0, value=35.0, size_hint_y=None, height=dp(34))
        self.slider.bind(value=self._slider_moved)
        self.slider.disabled = True
        layout.add_widget(self.slider)
        self.details = body_label("", size_hint_y=None, height=dp(60))
        layout.add_widget(self.details)
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44),
                        spacing=dp(6))
        row.add_widget(Label(text=_("save to"), font_size=sp(14), size_hint_x=0.4,
                             color=MUTED))
        self.destination = Spinner(text="", values=(), size_hint_x=0.6, font_size=sp(15))
        row.add_widget(self.destination)
        layout.add_widget(row)
        self.save_button = action_button(_("save STL"), self._save, primary=True)
        self.save_button.disabled = True
        layout.add_widget(self.save_button)
        self.share_button = action_button(_("send for printing"), self._share, height=dp(44))
        self.share_button.disabled = True
        layout.add_widget(self.share_button)
        layout.add_widget(action_button(_("back to the photos"), self._back, height=dp(44)))
        self.add_widget(layout)
        self._result = None
        self._render_pending = False
        self._targets = {}
        self.failed = False
        self._samples = None
        self._draft = None

    def on_pre_enter(self):
        self._result = None
        self._samples = None
        self._draft = None
        self.failed = False
        self.picture.reset()
        self.save_button.disabled = True
        self.share_button.disabled = True
        self.slider.disabled = True
        self.progress.value = 0
        self.details.text = ""
        self.status.text = _("starting")
        self.headline.text = _("building the model")
        self._collect_targets()
        thread = threading.Thread(target=self._run, daemon=True)
        thread.start()

    def _collect_targets(self):
        """ offer the places that the model can be written to """
        session = self.manager.app.session
        directory = session.directory if session is not None else None
        targets = storage.export_targets(directory)
        self._targets = {_(name): path for name, path in targets}
        self.destination.values = tuple(self._targets)
        self.destination.text = next(iter(self._targets), "")

    def _run(self):
        application = self.manager.app
        try:
            result = application.reconstruct(self._report)
        except Exception as exc:
            self._failed("{}: {}".format(type(exc).__name__, exc), traceback.format_exc())
        else:
            self._finished(result)

    @mainthread
    def _report(self, message, ratio):
        self.status.text = message
        self.progress.value = 100.0 * ratio

    @mainthread
    def _failed(self, message, details):
        self.failed = True
        self.headline.text = _("the model could not be built")
        self.status.text = message
        self.printable.text = ""
        self.details.text = details.strip().splitlines()[-1]
        self.progress.value = 0

    def _show_print_verdict(self, result):
        """ say whether the model can go to a printer as it is """
        report = result.print_report()
        if report.printable:
            self.printable.text = _("ready to print - {:.1f} cm3 of material").format(
                report.volume)
            self.printable.color = ACCENT
        else:
            reasons = "; ".join(translate_warning(reason) for reason in report.problems())
            self.printable.text = _("not ready to print: {}").format(reasons)
            self.printable.color = WARNING

    @mainthread
    def _finished(self, result):
        self._result = result
        self.headline.text = _("the model is ready")
        self.progress.value = 100
        size = result.mesh.size
        self.status.text = "{:.0f} x {:.0f} x {:.0f} mm, {} triangles".format(
            size[0], size[1], size[2], len(result.mesh.faces))
        self._show_print_verdict(result)
        self.details.text = ("\n".join(translate_warning(text)
                                       for text in result.warnings[:2]) if result.warnings
                             else _("the surface is closed and ready for machining"))
        self.save_button.disabled = False
        self.share_button.disabled = False
        self.slider.disabled = False
        self._prepare_samples()
        self._render()

    def _render(self):
        if self._result is None or self._render_pending:
            return
        self._render_pending = True
        Clock.schedule_once(lambda dt: self._render_now(), 0)

    def _slider_moved(self, _widget, value):
        self.picture.azimuth = float(value)
        self._render()

    def _prepare_samples(self):
        """ work out the drawing data once - it is the expensive part of a picture """
        from pycam.Photogrammetry.preview import MeshSamples
        self._samples = MeshSamples.of(self._result.mesh)
        # a draft of at most 25000 samples follows the fingers without a delay
        self._draft = self._samples.reduced(25000)

    def _render_now(self):
        self._render_pending = False
        if (self._result is None) or (self._samples is None):
            return
        view = self.picture
        # while a finger is on the model a smaller and thinner picture is drawn
        samples = self._draft if view.interacting else self._samples
        edge = 260 if view.interacting else 440
        image = samples.render(azimuth=view.azimuth, elevation=view.elevation,
                               zoom=view.zoom, shift=tuple(view.shift), size=(edge, edge))
        self.picture.texture = array_to_texture(image)
        if self.slider.value != view.azimuth:
            # the slider follows the fingers without starting another drawing
            self.slider.unbind(value=self._slider_moved)
            self.slider.value = view.azimuth
            self.slider.bind(value=self._slider_moved)

    def _save(self):
        directory = self._targets.get(self.destination.text)
        try:
            paths = self.manager.app.save_result(self._result, directory)
        except Exception as exc:
            show_message(_("saving failed"), str(exc))
            return
        show_message(_("saved"),
                     "\n\n".join(storage.describe_location(str(path)) for path in paths)
                     + "\n\n"
                     + _("Copy the STL file to your computer to use it with PyCAM."))

    def _share(self):
        """ hand the model to a print shop, a messenger or the mail """
        if self._result is None:
            return
        try:
            paths = self.manager.app.save_result(self._result, None)
        except Exception as exc:
            show_message(_("saving failed"), str(exc))
            return
        model = ([str(path) for path in paths if str(path).lower().endswith(".stl")]
                 or [str(path) for path in paths])[0]
        if not storage.share_file(model, subject=os.path.basename(model)):
            show_message(_("sending is not possible"),
                         _("This phone did not offer any application for the file. "
                           "The model is saved - send it from the file manager.")
                         + "\n\n" + storage.describe_location(model))

    def _back(self):
        self.manager.current = "capture"
