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


def silhouette_marks(masks):
    """ where the object sits in every photo

    @returns: a tuple of four arrays (top row, bottom row, middle column, height), with
        "nan" for every photo in which nothing was found
    """
    tops, bottoms, middles, heights = [], [], [], []
    for mask in masks:
        mask = np.asarray(mask, dtype=bool)
        rows = np.flatnonzero(mask.any(axis=1))
        columns = np.flatnonzero(mask.any(axis=0))
        if (rows.size == 0) or (columns.size == 0):
            tops.append(np.nan)
            bottoms.append(np.nan)
            middles.append(np.nan)
            heights.append(np.nan)
            continue
        tops.append(float(rows[0]))
        bottoms.append(float(rows[-1]))
        middles.append(0.5 * float(columns[0] + columns[-1]))
        heights.append(float(rows[-1] - rows[0] + 1))
    return (np.array(tops), np.array(bottoms), np.array(middles), np.array(heights))


def _turn_model(angles, harmonics=1):
    """ the shape that a silhouette follows while the object turns

    An object that does not sit exactly on the axis moves sideways in the photos as it is
    turned, and it does so as a sine wave of the turntable angle.  Everything on top of
    that wave is the object being pushed around, not being turned.

    @param harmonics: how many waves to allow.  One is what the alignment uses, because a
        freer curve lets it bend a series into something that merely looks consistent - it
        was measured to take 20 mm off the depth of a fan that way.  Two is for only
        judging whether an object moved: a base that is not round reaches further towards
        the camera at some angles, which moves the silhouette without the object moving.
    """
    radians = np.radians(np.asarray(angles, dtype=float))
    columns = [np.ones_like(radians)]
    for step in range(1, int(harmonics) + 1):
        columns.extend([np.cos(step * radians), np.sin(step * radians)])
    return np.stack(columns, axis=1)


def _robust_fit(design, values, rounds=3):
    """ least squares with a few rounds of down-weighting the outliers """
    weights = np.ones(len(values))
    solution = np.zeros(design.shape[1])
    for _ in range(max(rounds, 1)):
        scaled = design * weights[:, None]
        solution, *_ = np.linalg.lstsq(scaled, values * weights, rcond=None)
        residual = np.abs(values - design @ solution)
        scale = max(float(np.median(residual)), 1e-6)
        weights = 1.0 / (1.0 + (residual / (2.0 * scale)) ** 2)
    return solution


def shifts_for(masks, angles, harmonics=1):
    """ how far every photo has to be moved so that the series fits a turntable

    The camera does not move on a turntable, so the object touches the table at the same
    row in every photo and its middle follows a sine wave of the angle.  The difference to
    that is the object having been nudged while it was turned - shifting the silhouette
    back is the same as admitting that the object stood somewhere else for that photo.

    @param harmonics: how freely the silhouette may follow the turn.  One is for moving
        the photos, where a strict model is what gives the correction its meaning.  Three
        is for only asking whether a photo is out of place, where the swing that a shape
        which is not round makes while it turns must not be counted as a nudge.
    @returns: an array of (column, row) shifts, one per photo
    """
    tops, bottoms, middles, heights = silhouette_marks(masks)
    usable = np.isfinite(bottoms)
    shifts = np.zeros((len(masks), 2))
    if usable.sum() < 4:
        return shifts
    angles = np.asarray(angles, dtype=float)
    design = _turn_model(angles[usable], harmonics=harmonics)
    sideways = _robust_fit(design, middles[usable]) @ design.T - middles[usable]
    if harmonics > 1:
        downwards = _robust_fit(design, bottoms[usable]) @ design.T - bottoms[usable]
    else:
        # the bottom of an object that stands on the table does not move at all
        upright = _robust_fit(np.ones((int(usable.sum()), 1)), bottoms[usable])
        downwards = float(upright[0]) - bottoms[usable]
    shifts[usable, 0] = sideways
    shifts[usable, 1] = downwards
    # moving the whole series does not make it any more consistent
    shifts -= np.median(shifts[usable], axis=0)
    return shifts


def shifted(mask, shift):
    """ move a silhouette by whole pixels """
    columns, rows = int(round(float(shift[0]))), int(round(float(shift[1])))
    if (columns == 0) and (rows == 0):
        return np.asarray(mask, dtype=bool)
    mask = np.asarray(mask, dtype=bool)
    out = np.zeros_like(mask)
    source_rows, source_columns = np.nonzero(mask)
    target_rows = source_rows + rows
    target_columns = source_columns + columns
    keep = ((target_rows >= 0) & (target_rows < mask.shape[0])
            & (target_columns >= 0) & (target_columns < mask.shape[1]))
    out[target_rows[keep], target_columns[keep]] = True
    return out


def turntable_azimuths(cameras):
    """ the angle that every camera stands at, seen from the axis of the turntable

    Turning the object by an angle is the same as moving the camera around it the other
    way, so these angles are the turntable angles mirrored (and turned by whatever the
    first photo started at).  The sine wave that the alignment fits does not care: a
    mirrored angle only swaps the two coefficients it solves for.
    """
    angles = []
    for camera in cameras:
        center = np.asarray(camera.center, dtype=float)
        angles.append(np.degrees(np.arctan2(center[1], center[0])))
    return np.array(angles)


def photos_out_of_place(masks, angles, limit=0.05):
    """ how many photos show the object somewhere a turntable cannot explain

    This is what the carving has to be forgiving about: not how far the series wanders on
    average, but how many single photos sit somewhere of their own.

    The limit sits where the measurements leave room for it: a series taken with a steady
    hand was off by 0.3 % of the height of the object at worst, a photo in which half the
    object was lost by 6.5 %, and three photos that were nudged by 9.8 %.  It is not a
    sharp line - the silhouette of a box on a cluttered desk reached 13 % while the box
    stood perfectly still - so the carving is given room for such photos and the model
    grows a little.

    @param limit: how far a photo may be off, as a share of the height of the object
    @returns: the number of photos that are further off than that
    """
    # Four waves, because a box turning on a table moves its own silhouette with a period
    # of 90 degrees, and that is the turn and not a nudge.  Three waves counted four of
    # the photos of a box that stood perfectly still as out of place, five waves start
    # following the nudges themselves, and six lose a photo in which half the object was
    # missing.
    shifts = shifts_for(masks, angles, harmonics=4)
    heights = silhouette_marks(masks)[3]
    size = max(float(np.nanmedian(heights)), 1.0)
    distance = np.linalg.norm(shifts, axis=1)
    return int((distance > float(limit) * size).sum())


def align_masks(masks, angles, limit=0.5):
    """ put every silhouette where a turntable would have put it

    @param limit: the largest shift that is believed, as a share of the object's height -
        a bigger one means that something else is wrong, and the photo is left alone
    @returns: a tuple of the aligned silhouettes and the size of the correction in pixels
    """
    masks = [np.asarray(mask, dtype=bool) for mask in masks]
    shifts = shifts_for(masks, angles)
    _tops, _bottoms, _middles, heights = silhouette_marks(masks)
    size = float(np.nanmedian(heights)) if np.isfinite(heights).any() else 0.0
    if size <= 0:
        return masks, 0.0
    allowed = limit * size
    lengths = np.linalg.norm(shifts, axis=1)
    shifts[lengths > allowed] = 0.0
    return ([shifted(mask, shift) for mask, shift in zip(masks, shifts)],
            float(np.abs(shifts).max()))
