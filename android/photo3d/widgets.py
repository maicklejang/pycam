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


A few small building blocks for the user interface of the scanner application.
"""

import math

from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image as ImageWidget
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

BACKGROUND = (0.11, 0.12, 0.14, 1)
SURFACE = (0.17, 0.18, 0.21, 1)
ACCENT = (0.20, 0.46, 0.72, 1)
ACCENT_STRONG = (0.16, 0.58, 0.40, 1)
MUTED = (0.62, 0.65, 0.70, 1)
WARNING = (0.75, 0.42, 0.25, 1)


def title_label(text, **kwargs):
    kwargs.setdefault("font_size", sp(22))
    kwargs.setdefault("bold", True)
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(40))
    return Label(text=text, **kwargs)


def body_label(text, **kwargs):
    kwargs.setdefault("font_size", sp(14))
    kwargs.setdefault("color", MUTED)
    kwargs.setdefault("halign", "left")
    kwargs.setdefault("valign", "top")
    label = Label(text=text, **kwargs)
    label.bind(size=lambda widget, value: setattr(widget, "text_size", value))
    return label


def action_button(text, callback, primary=False, **kwargs):
    kwargs.setdefault("size_hint_y", None)
    kwargs.setdefault("height", dp(52))
    kwargs.setdefault("font_size", sp(16))
    kwargs.setdefault("background_normal", "")
    kwargs.setdefault("background_color", ACCENT_STRONG if primary else SURFACE)
    button = Button(text=text, **kwargs)
    button.bind(on_release=lambda widget: callback())
    return button


class LabeledInput(BoxLayout):
    """ a text field with a caption and a unit """

    def __init__(self, caption, value, unit="mm", **kwargs):
        super().__init__(orientation="horizontal", size_hint_y=None, height=dp(44),
                         spacing=dp(6), **kwargs)
        self.add_widget(Label(text=caption, font_size=sp(14), halign="left",
                              size_hint_x=0.55))
        self.input = TextInput(text=str(value), multiline=False, input_filter="float",
                               font_size=sp(16), size_hint_x=0.3, padding=(dp(8), dp(10)))
        self.add_widget(self.input)
        self.add_widget(Label(text=unit, font_size=sp(13), color=MUTED, size_hint_x=0.15))

    @property
    def value(self):
        try:
            return float(self.input.text)
        except ValueError:
            return None


def show_message(title, message):
    """ show a simple dialog """
    content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))
    scroll = ScrollView()
    label = body_label(message, size_hint_y=None)
    label.bind(texture_size=lambda widget, value: setattr(widget, "height", value[1]))
    scroll.add_widget(label)
    content.add_widget(scroll)
    popup = Popup(title=title, content=content, size_hint=(0.9, 0.7))
    content.add_widget(action_button("close", popup.dismiss))
    popup.open()
    return popup


class LivePreview(ImageWidget):
    """ the live image of the camera with the recognized object marked on it

    Two things happen here that make the photographing much easier: the image is turned
    upright (the camera sensor of a phone is built in sideways) and the area that the
    reconstruction would use is tinted - so it can be seen *before* the photo whether the
    object is recognized at all.
    """

    # the live image is refreshed often, the recognition only now and then: it costs more
    # and the scene hardly moves while the phone is being aimed
    FRAME_INTERVAL = 1 / 10.0
    CHECK_INTERVAL = 0.8

    def __init__(self, provider, reference=None, on_verdict=None, **kwargs):
        kwargs.setdefault("allow_stretch", True)
        kwargs.setdefault("keep_ratio", True)
        super().__init__(**kwargs)
        self.provider = provider
        self.reference = reference
        self.on_verdict = on_verdict
        self._mask = None
        self._frame = None
        self._events = []

    def start(self):
        from kivy.clock import Clock
        self.stop()
        self._events = [Clock.schedule_interval(self._show, self.FRAME_INTERVAL),
                        Clock.schedule_interval(self._check, self.CHECK_INTERVAL)]
        self._show(0)
        self._check(0)

    def stop(self):
        for event in self._events:
            event.cancel()
        self._events = []

    def _show(self, _dt):
        from photo3d.analysis import highlight
        from photo3d.camera_provider import array_to_texture
        try:
            frame = self.provider.latest_frame()
        except Exception:
            frame = None
        if frame is None:
            return
        from pycam.Photogrammetry.images import resize_to_max
        small, _scale = resize_to_max(frame, 480)
        self._frame = small
        self.texture = array_to_texture(highlight(small, self._mask))

    def _check(self, _dt):
        from photo3d.analysis import analyze_outline, describe_outline
        frame = self._frame
        if frame is None:
            return
        try:
            _small, mask, quality = analyze_outline(frame, self.reference, quick=True)
        except Exception:
            # the feedback is a convenience - a broken frame must not stop the preview
            return
        self._mask = mask
        if self.on_verdict is not None:
            self.on_verdict(*describe_outline(quality))


class ModelView(ImageWidget):
    """ the finished model, turned, moved and magnified with the fingers

    One finger turns the model, two fingers move it, and the distance between two fingers
    magnifies it.  A double tap puts it back into its starting position.
    """

    MIN_ZOOM = 0.4
    MAX_ZOOM = 12.0

    def __init__(self, on_change=None, **kwargs):
        kwargs.setdefault("allow_stretch", True)
        kwargs.setdefault("keep_ratio", True)
        super().__init__(**kwargs)
        self.on_change = on_change
        self.azimuth = 35.0
        self.elevation = 25.0
        self.zoom = 1.0
        self.shift = [0.0, 0.0]
        self.interacting = False
        self._touches = []

    def reset(self):
        self.azimuth, self.elevation = 35.0, 25.0
        self.zoom, self.shift = 1.0, [0.0, 0.0]
        self._changed()

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return False
        touch.grab(self)
        self._touches.append(touch)
        self.interacting = True
        if touch.is_double_tap:
            self.reset()
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return False
        touch.ungrab(self)
        if touch in self._touches:
            self._touches.remove(touch)
        if not self._touches:
            # the gesture is over: the picture may be drawn in full quality again
            self.interacting = False
            self._changed()
        return True

    def on_touch_move(self, touch):
        if touch.grab_current is not self:
            return False
        if len(self._touches) < 2:
            self.azimuth = (self.azimuth - touch.dx * 0.4) % 360.0
            self.elevation = max(-85.0, min(85.0, self.elevation + touch.dy * 0.3))
        else:
            first, second = self._touches[0], self._touches[1]
            now = math.hypot(first.x - second.x, first.y - second.y)
            before = math.hypot(first.px - second.px, first.py - second.py)
            if before > 1.0 and now > 1.0:
                self.zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, self.zoom * now / before))
            # both fingers move the model along with them
            if self.width > 0 and self.height > 0:
                self.shift[0] += 0.5 * touch.dx / float(self.width)
                self.shift[1] += 0.5 * touch.dy / float(self.height)
        self._changed()
        return True

    def _changed(self):
        if self.on_change is not None:
            self.on_change()
