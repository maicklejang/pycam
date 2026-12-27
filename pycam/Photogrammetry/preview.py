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


A tiny software renderer for previewing a scan without OpenGL.

The result is a plain RGB array: it can be shown in the graphical application, written to an
image file or simply ignored.
"""

import math
import os
import tempfile

import numpy as np

BACKGROUND_COLOR = (28, 30, 36)
OBJECT_COLOR = (235, 225, 205)


def _view_matrix(azimuth, elevation):
    """ return a rotation matrix for an orbiting camera (angles in degrees) """
    azimuth = math.radians(azimuth)
    elevation = math.radians(elevation)
    forward = np.array((math.cos(elevation) * math.cos(azimuth),
                        math.cos(elevation) * math.sin(azimuth),
                        math.sin(elevation)))
    right = np.cross(forward, (0.0, 0.0, 1.0))
    if np.linalg.norm(right) < 1e-9:
        right = np.array((0.0, 1.0, 0.0))
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return np.vstack((right, down, forward))


def render_points(points, normals=None, azimuth=35.0, elevation=25.0, size=(420, 420),
                  point_size=None, background=BACKGROUND_COLOR, color=OBJECT_COLOR,
                  zoom=1.0, shift=(0.0, 0.0)):
    """ draw a point cloud with a depth buffer and simple shading

    @param points: the coordinates to be drawn (shape: N x 3)
    @param normals: optional surface normals used for shading (shape: N x 3)
    @param point_size: the size of a single sample in pixels (default: automatic)
    @param color: one color for the whole model, or one per point (shape: N x 3)
    @param zoom: 1.0 fits the model into the picture, larger values enlarge it
    @param shift: moves the model, measured in widths and heights of the picture
    @returns: an RGB array of bytes
    """
    width, height = int(size[0]), int(size[1])
    image = np.zeros((height, width, 3), dtype=np.uint8)
    image[:] = np.asarray(background, dtype=np.uint8)
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    if len(points) == 0:
        return image
    rotation = _view_matrix(azimuth, elevation)
    local = (points - points.mean(axis=0)) @ rotation.T
    color = np.asarray(color, dtype=float)
    per_point = (color.ndim == 2)
    if per_point and (len(color) != len(points)):
        raise ValueError("one color per point is required ({} points, {} colors)"
                         .format(len(points), len(color)))
    if normals is not None:
        normals = np.asarray(normals, dtype=float).reshape(-1, 3) @ rotation.T
        # drop the samples on the back of the model - otherwise they shine through the gaps
        front = normals[:, 2] < 0
        if front.any():
            local = local[front]
            normals = normals[front]
            if per_point:
                color = color[front]
    span = float(np.abs(local[:, :2]).max()) * 2.0
    if span < 1e-9:
        return image
    if point_size is None:
        # sparse point clouds need bigger dots in order to cover the surface - and a
        # magnified model needs them as well, since its samples drift apart by the same
        # factor that it grows
        close = max(float(zoom), 1.0)
        base = 1 if len(local) > 0.7 * width * height else 2
        point_size = int(min(round(base * close), 7))
    scale = 0.85 * min(width, height) / span * max(float(zoom), 1e-3)
    middle_x = width / 2 + float(shift[0]) * width
    middle_y = height / 2 - float(shift[1]) * height
    columns = (local[:, 0] * scale + middle_x).astype(int)
    rows = (local[:, 1] * scale + middle_y).astype(int)
    depth = local[:, 2]
    # a magnified model reaches beyond the picture: those samples are dropped instead of
    # being pressed against its edge, where they would pile up into a frame
    visible = (columns >= 0) & (columns < width) & (rows >= 0) & (rows < height)
    if not visible.all():
        columns, rows, depth = columns[visible], rows[visible], depth[visible]
        if normals is not None:
            normals = normals[visible]
        if per_point:
            color = color[visible]
        if len(columns) == 0:
            return image
    if normals is not None:
        light = np.asarray((-0.4, -0.5, -0.75))
        light = light / np.linalg.norm(light)
        shading = np.clip(normals @ light, 0.0, 1.0)
        brightness = 0.25 + 0.75 * shading
    else:
        # without normals the depth defines the brightness (near = bright)
        low, high = depth.min(), depth.max()
        brightness = 1.0 - 0.7 * ((depth - low) / max(high - low, 1e-9))
    # painter's algorithm: draw the distant samples first, so that near ones cover them
    flat = rows * width + columns
    order = np.argsort(-depth)
    shades = color[order] if per_point else color[None, :]
    colors = shades * brightness[order][:, None]
    target = image.reshape(-1, 3)
    target[flat[order]] = np.clip(colors, 0, 255).astype(np.uint8)
    if point_size > 1:
        image = _grow(image, np.asarray(background, dtype=np.uint8), int(point_size) - 1)
    return image


class MeshSamples:
    """ everything that is needed to draw a mesh, prepared once

    Preparing the samples is what costs the time - smoothing the normals of a model with
    100000 triangles takes about 400 ms, while drawing them takes 20 ms.  Keeping them
    makes every further view of the same model practically free, which is what lets the
    model be turned with a finger.
    """

    def __init__(self, centers, normals=None, color=OBJECT_COLOR):
        self.centers = centers
        self.normals = normals
        self.color = color

    @classmethod
    def of(cls, mesh, textured=True):
        if mesh.is_empty:
            return cls(np.zeros((0, 3)))
        centers = mesh.triangle_corners.mean(axis=1)
        # the averaged vertex normals avoid the speckled look of the raw triangle normals
        normals = mesh.vertex_normals(smoothing=2)[mesh.faces].mean(axis=1)
        color = _texture_colors(mesh) if (textured and mesh.has_texture) else OBJECT_COLOR
        return cls(centers, normals, color)

    def reduced(self, limit):
        """ return a thinned out copy for a quick draft while the model is being moved """
        step = max(1, int(np.ceil(len(self.centers) / max(int(limit), 1))))
        if step <= 1:
            return self
        color = self.color
        if np.asarray(color).ndim == 2:
            color = color[::step]
        return MeshSamples(self.centers[::step],
                           None if self.normals is None else self.normals[::step], color)

    def render(self, **kwargs):
        kwargs.setdefault("color", self.color)
        return render_points(self.centers, normals=self.normals, **kwargs)


def render_mesh(mesh, textured=True, **kwargs):
    """ draw a mesh by rendering the centers of its triangles

    @param textured: show the colors of the texture, if the mesh carries one
    """
    samples = MeshSamples.of(mesh, textured=textured)
    if "color" in kwargs:
        samples.color = kwargs.pop("color")
    return samples.render(**kwargs)


def _texture_colors(mesh):
    """ look up the color of the texture in the middle of every triangle """
    texture = np.asarray(mesh.texture)
    height, width = texture.shape[:2]
    middle = mesh.uv[mesh.faces].mean(axis=1)
    columns = np.clip((np.mod(middle[:, 0], 1.0) * (width - 1)).round().astype(int),
                      0, width - 1)
    # the texture is stored with its first row at v=0 - it is only flipped while it is
    # written to a file, where the vertical axis points the other way
    rows = np.clip((np.clip(middle[:, 1], 0.0, 1.0) * (height - 1)).round().astype(int),
                   0, height - 1)
    return texture[rows, columns].astype(float)


def render_grid(grid, **kwargs):
    """ draw the occupied voxels of a carved volume """
    indices = np.nonzero(grid.occupancy.reshape(-1))[0]
    return render_points(grid.centers(indices), **kwargs)


def _grow(image, background, radius):
    """ enlarge the drawn points by a few pixels """
    result = image.copy()
    for _ in range(radius):
        for axis in (0, 1):
            for shift in (-1, 1):
                shifted = np.roll(result, shift, axis=axis)
                # the row that np.roll carries over from the far side is no neighbour:
                # without this the model smears from one edge of the picture to the other
                edge = 0 if shift == 1 else -1
                if axis == 0:
                    shifted[edge, :] = background
                else:
                    shifted[:, edge] = background
                empty = (result == background).all(axis=2)
                filled = ~(shifted == background).all(axis=2)
                replace = empty & filled
                result[replace] = shifted[replace]
    return result


def to_ppm(image):
    """ encode an RGB array as a PPM image (the format understood by Tk) """
    image = np.asarray(image, dtype=np.uint8)
    header = "P6\n{} {}\n255\n".format(image.shape[1], image.shape[0]).encode("ascii")
    return header + image.tobytes()


def to_tk_image(image):
    """ convert an RGB array into a tkinter.PhotoImage """
    import tkinter
    data = to_ppm(image)
    try:
        return tkinter.PhotoImage(data=data)
    except tkinter.TclError:
        # some Tk versions accept image data only via a file
        handle, filename = tempfile.mkstemp(suffix=".ppm")
        try:
            os.write(handle, data)
            os.close(handle)
            return tkinter.PhotoImage(file=filename)
        finally:
            os.unlink(filename)
