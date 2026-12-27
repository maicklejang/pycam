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


Feedback about the recognized outline while taking the photos.
"""

import numpy as np

from pycam.Photogrammetry.images import resize_to_max
from pycam.Photogrammetry.silhouette import (SilhouetteConfig, extract_mask, mask_quality,
                                             score_mask)

from photo3d.texts import _

HIGHLIGHT = np.array((255, 90, 60), dtype=np.float32)


def analyze_outline(image, background=None, max_size=480, quick=False):
    """ find the object in a photo

    @param quick: skip the slow refinement of the edges (for the live preview)
    @returns: a tuple of the scaled photo, the recognized mask and its description
    """
    small, _ = resize_to_max(image, max_size)
    reference = None
    if background is not None:
        reference, _ = resize_to_max(background, max_size)
        if reference.shape != small.shape:
            reference = None
    method = "background" if reference is not None else "chroma"
    config = SilhouetteConfig(method=method, refine_edges=False if quick else "auto")
    mask = extract_mask(small, background=reference, config=config)
    quality = mask_quality(mask)
    quality["score"] = score_mask(mask)
    # a reference photo that does not fit the photos is silently useless otherwise
    quality["reference_lost"] = (background is not None) and (reference is None)
    return small, mask, quality


def highlight(image, mask):
    """ tint the recognized area of a photo """
    marked = np.asarray(image, dtype=np.float32)
    if mask is None or mask.shape != marked.shape[:2]:
        return np.asarray(image, dtype=np.uint8)
    marked = marked.copy()
    marked[mask] = 0.45 * marked[mask] + 0.55 * HIGHLIGHT
    return np.clip(marked, 0, 255).astype(np.uint8)


def check_outline(image, background=None, max_size=480):
    """ mark the recognized object inside a photo and judge what was found

    @returns: a tuple of the marked image and a dictionary describing the outline
    """
    small, mask, quality = analyze_outline(image, background, max_size)
    return highlight(small, mask), quality


def outline_overlay(image, background=None, max_size=480):
    """ mark the recognized object inside a photo

    @returns: a tuple of the marked image and the fraction of the photo that was recognized
    """
    overlay, quality = check_outline(image, background, max_size)
    return overlay, float(quality["area_fraction"])


def describe_outline(quality):
    """ turn the measured outline into one sentence for the user

    The marked area alone does not say much: a background that is taken for the object
    covers a plausible share of the photo as well.  What gives it away is its shape - it
    reaches the edge of the photo, it is scattered, or it sits off to the side.

    @returns: a tuple of the message and whether the outline can be used
    """
    area = float(quality.get("area_fraction", 0.0))
    if quality.get("reference_lost"):
        return _("the reference photo does not fit these photos - take it again"), False
    if area <= 0.005:
        return _("no object was found - use a background with more contrast"), False
    if area > 0.6:
        return _("almost the whole photo is marked - the background is not uniform"), False
    if quality.get("touches_border"):
        return _("the marked area reaches the edge of the photo - the background is being "
                 "taken for the object, or the object does not fit into the picture"), False
    # a solid object fills two thirds of its bounding box (measured on real photos:
    # 0.66 - 0.70), while a half recognized one - the bright grille of a fan without its
    # dark body - gets no further than 0.38
    if float(quality.get("fill_ratio", 1.0)) < 0.5:
        return _("the marked area is scattered instead of being one solid shape - the "
                 "background is not uniform enough"), False
    if float(quality.get("center_offset", 0.0)) > 0.45:
        return _("the marked area is not in the middle - aim the camera at the object"), False
    if area < 0.04:
        return _("the object fills only {:.0f}% of the photo - move the phone closer, "
                 "otherwise the model stays coarse").format(100 * area), True
    return _("the marked area is used for the model ({:.0f}% of the photo)").format(
        100 * area), True
