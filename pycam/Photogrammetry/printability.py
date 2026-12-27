# -*- coding: utf-8 -*-
"""
Copyright 2026 Lars Kruse <devel@sumpfralle.de>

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
"""

import numpy as np


def _get_ndimage():
    try:
        from scipy import ndimage
    except ImportError:
        return None
    return ndimage


def count_shells(mesh):
    """ how many separate pieces the model consists of """
    if mesh.is_empty:
        return 0
    faces = mesh.welded_faces()
    parent = np.arange(int(faces.max()) + 1)

    def root(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for corners in faces:
        first = root(int(corners[0]))
        for other in corners[1:]:
            second = root(int(other))
            if first != second:
                parent[second] = first
    used = np.unique(faces)
    return len({root(int(item)) for item in used})


def thin_share(grid, wall):
    """ the share of the model that is thinner than "wall" millimetres

    A place is thin when no ball of that diameter fits inside the model there, which is
    exactly what an opening with such a ball removes.  A printer cannot make those places:
    they come out as holes, as a ragged skin, or not at all.
    """
    occupancy = np.asarray(grid.occupancy, dtype=bool)
    total = int(occupancy.sum())
    if total == 0:
        return 0.0
    radius = 0.5 * float(wall) / float(np.min(grid.spacing))
    if radius <= 0.5:
        return 0.0
    ndimage = _get_ndimage()
    if ndimage is None:
        return _thin_share_numpy(occupancy, radius, total)
    # the transform measures from the center of a voxel to the center of the nearest one
    # that is outside, so the surface itself lies half a voxel closer
    inside = ndimage.distance_transform_edt(occupancy) - 0.5
    core = inside >= radius
    if not core.any():
        return 1.0
    # a voxel belongs to the opening when a ball of that radius, centered somewhere in the
    # core, reaches it - the half voxel is the extent of the voxel itself again
    reach = ndimage.distance_transform_edt(~core)
    return float((occupancy & (reach > radius + 0.5)).sum()) / total


def _thin_share_numpy(occupancy, radius, total):
    """ the same without scipy: a cube takes the place of the ball

    A cube is slightly more generous than a ball of the same radius, so a place that is thin
    in one direction only may slip through.  The answer is close enough to warn with.
    """
    steps = max(int(round(radius)), 1)
    core = _box_filter(occupancy, steps, shrink=True)
    if not core.any():
        return 1.0
    grown = _box_filter(core, steps, shrink=False)
    return float((occupancy & ~grown).sum()) / total


def _box_filter(volume, steps, shrink):
    """ erode or dilate with a cube - one axis after the other, which is what makes it a cube

    @param shrink: erode when true, dilate when false
    """
    result = volume
    for axis in range(3):
        for _ in range(steps):
            current = result
            result = current.copy()
            for step in (1, -1):
                shifted = np.roll(current, step, axis=axis)
                index = [slice(None)] * 3
                index[axis] = 0 if step > 0 else -1
                # outside of the volume there is nothing to shrink or to grow into
                shifted[tuple(index)] = False
                if shrink:
                    result &= shifted
                else:
                    result |= shifted
    return result


class PrintReport:
    """ what a print shop would want to know about a model before it starts """

    def __init__(self, mesh, grid=None, wall=1.0, bed=None):
        self.wall = float(wall)
        self.size = tuple(float(value) for value in mesh.size)
        self.triangles = len(mesh.faces)
        self.volume = abs(mesh.volume) / 1000.0        # cubic centimetres
        self.watertight = mesh.is_watertight()
        self.outward = mesh.volume > 0
        self.shells = count_shells(mesh)
        self.thin = thin_share(grid, wall) if grid is not None else None
        self.bed = None if bed is None else tuple(float(value) for value in bed)

    @property
    def fits_the_bed(self):
        if self.bed is None:
            return True
        # the model may be turned on the table, so compare the two footprints either way
        footprint = sorted(self.size[:2])
        bed = sorted(self.bed[:2])
        return (footprint[0] <= bed[0] and footprint[1] <= bed[1]
                and self.size[2] <= self.bed[2])

    @property
    def printable(self):
        return (self.watertight and self.outward and (self.shells == 1)
                and self.fits_the_bed and ((self.thin or 0.0) <= 0.02))

    def problems(self):
        """ the reasons why the model cannot be printed as it is """
        reasons = []
        if not self.watertight:
            reasons.append("the surface is not closed - a printer cannot tell inside from "
                           "outside")
        if not self.outward:
            reasons.append("the surface is turned inside out")
        if self.shells > 1:
            reasons.append("the model consists of {} separate pieces".format(self.shells))
        if (self.thin is not None) and (self.thin > 0.02):
            reasons.append("{:.0f} % of the model is thinner than {:.1f} mm and will not "
                           "come out".format(100 * self.thin, self.wall))
        if not self.fits_the_bed:
            reasons.append("the model is bigger than the printer ({:.0f} x {:.0f} x {:.0f} "
                           "mm)".format(*self.bed))
        return reasons

    def describe(self):
        lines = ["{:.1f} x {:.1f} x {:.1f} mm, {:.1f} cm3, {} triangles".format(
            *self.size, self.volume, self.triangles)]
        lines.append("can be printed: {}".format("yes" if self.printable else "no"))
        lines.extend("- " + reason for reason in self.problems())
        if (self.thin is not None) and (0 < self.thin <= 0.02):
            lines.append("- {:.1f} % of it is thinner than {:.1f} mm".format(
                100 * self.thin, self.wall))
        return "\n".join(lines)


def make_printable(mesh):
    """ repair what can be repaired without guessing

    @returns: a tuple of the repaired mesh and the list of what was done
    """
    actions = []
    if mesh.is_empty:
        return mesh, actions
    if mesh.volume < 0:
        mesh = mesh.flipped()
        actions.append("turned the surface right side out")
    shells = count_shells(mesh)
    if shells > 1:
        mesh = mesh.remove_small_components(keep=1)
        actions.append("removed {} loose piece(s)".format(shells - 1))
    return mesh, actions
