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


The complete way from a set of photos to a triangle mesh.

  photos -> silhouettes -> voxel carving -> iso surface -> smoothing -> STL
"""

import os

import numpy as np

from pycam.errors import InvalidDataError
from pycam.Photogrammetry.alignment import (align_masks, photos_out_of_place,
                                            turntable_azimuths)
from pycam.Photogrammetry.camera import Camera, turntable_cameras
from pycam.Photogrammetry.carving import carve, carve_refined, vote_tolerance
from pycam.Photogrammetry.images import load_image, resize_to_max, save_image
from pycam.Photogrammetry.printability import (PrintReport, make_printable,
                                               thin_share)
from pycam.Photogrammetry.session import load_session
from pycam.Photogrammetry.silhouette import (choose_method, erode, extract_mask, mask_quality,
                                             score_mask, SilhouetteConfig)
from pycam.Photogrammetry.surfacenets import close_pinches, extract_surface, smooth_field
from pycam.Photogrammetry.texturing import TextureConfig, texture_mesh
import pycam.Utils.log

log = pycam.Utils.log.get_logger()

# the measured aim of the camera is only used if the carved volume explains the silhouettes
TRUSTED_AIM_RATING = 0.9


class ReconstructionConfig:
    """ all tunable parameters of the reconstruction """

    def __init__(self, resolution=160, coarse_resolution=48, max_image_size=900,
                 silhouette=None, max_missing_views="auto", outside_is_background="auto",
                 field_smoothing=1, mesh_smoothing=2, remove_small_parts=True,
                 object_size=None, center_model=True, debug_directory=None,
                 drop_outlier_views=True, texture=False, texture_config=None, auto_aim=True,
                 wall_thickness=1.0, true_height=None, align_photos=True,
                 texture_image_size=900):
        """ @param drop_outlier_views: ignore the photos whose silhouette does not fit to the
            rest of the series (a single wrong one ruins the whole model, since the carving
            intersects all of them)
        @param texture: also build a texture and the texture coordinates for it
        @param auto_aim: determine the height that the camera was aimed at from the photos,
            unless the capture session states it explicitly
        @param wall_thickness: the thinnest wall a printer can make (millimetres) - the model
            is checked against it
        @param true_height: the measured height of the real object (millimetres) - the cap
            that a camera above the object cannot cut off is removed at that height
        @param align_photos: put every silhouette where a turntable would have put it,
            when that explains the photos better (see alignment.py)
        @param texture_image_size: the photos are kept at this size for painting the
            texture.  The silhouettes decide how exact the shape is and deserve every
            pixel, but a texture of 1024 pixels does not - and keeping two dozen photos at
            full size is what runs a phone out of memory.
        """
        self.resolution = int(resolution)
        self.wall_thickness = float(wall_thickness)
        self.true_height = None if true_height is None else float(true_height)
        self.align_photos = bool(align_photos)
        self.texture_image_size = (None if texture_image_size is None
                                   else int(texture_image_size))
        self.coarse_resolution = int(coarse_resolution)
        self.max_image_size = None if max_image_size is None else int(max_image_size)
        self.silhouette = silhouette or SilhouetteConfig()
        # "auto" picks a tolerance that fits the number of photos (see vote_tolerance)
        self.max_missing_views = ("auto" if max_missing_views == "auto"
                                  else int(max_missing_views))
        # "auto" lets every photo decide for itself (see judge_outside_per_view)
        self.outside_is_background = ("auto" if outside_is_background == "auto"
                                      else bool(outside_is_background))
        self.field_smoothing = int(field_smoothing)
        self.mesh_smoothing = int(mesh_smoothing)
        self.remove_small_parts = bool(remove_small_parts)
        self.object_size = None if object_size is None else float(object_size)
        self.center_model = bool(center_model)
        self.debug_directory = debug_directory
        self.drop_outlier_views = bool(drop_outlier_views)
        self.texture = bool(texture)
        self.texture_config = texture_config or TextureConfig()
        self.auto_aim = bool(auto_aim)

    def as_dict(self):
        skipped = ("silhouette", "texture_config")
        data = {key: value for key, value in vars(self).items() if key not in skipped}
        data["silhouette"] = self.silhouette.as_dict()
        data["texture_config"] = self.texture_config.as_dict()
        return data


class PreparedPhotos:
    """ the silhouettes of a session together with everything that was learned about them """

    def __init__(self, masks, size, warnings=None, images=None, method=None, qualities=None):
        self.masks = list(masks)
        self.size = size
        self.warnings = list(warnings or [])
        self.images = images
        self.method = method
        self.qualities = list(qualities or [])

    def __len__(self):
        return len(self.masks)


class ReconstructionResult:
    """ the outcome of a reconstruction """

    def __init__(self, mesh, grid, cameras, masks, warnings=None, statistics=None):
        self.mesh = mesh
        self.grid = grid
        self.cameras = cameras
        self.masks = masks
        self.warnings = list(warnings or [])
        self.statistics = dict(statistics or {})

    def print_report(self, wall=1.0, bed=None):
        """ what a print shop would want to know about the model (see printability.py) """
        return PrintReport(self.mesh, grid=self.grid, wall=wall, bed=bed)

    def write_stl(self, filename, **kwargs):
        return self.mesh.write_stl(filename, **kwargs)

    def write_obj(self, filename, **kwargs):
        return self.mesh.write_obj(filename, **kwargs)

    @property
    def has_texture(self):
        return self.mesh.has_texture

    def describe(self):
        lines = [self.mesh.describe()]
        lines.append(self.print_report().describe())
        for warning in self.warnings:
            lines.append("warning: {}".format(warning))
        return "\n".join(lines)


def _report(progress, message, ratio):
    log.debug("photogrammetry: %s (%d%%)", message, round(100 * ratio))
    if progress is not None:
        progress(message, ratio)


def _load_photo(path, config):
    image, _ = resize_to_max(load_image(path), config.max_image_size)
    return image


def _sample_paths(image_paths, count=4):
    """ pick a few photos that are spread over the whole turn """
    if len(image_paths) <= count:
        return list(image_paths)
    positions = np.linspace(0, len(image_paths) - 1, count).round().astype(int)
    return [image_paths[index] for index in sorted(set(positions.tolist()))]


def overlay_mask(image, mask):
    """ draw a silhouette onto its photo - the quickest way of seeing what went wrong """
    result = np.asarray(image, dtype=np.float32)
    if result.ndim == 2:
        result = np.repeat(result[:, :, None], 3, axis=2)
    result = result.copy()
    if mask.any():
        outline = mask & ~erode(mask, 1)
        result[mask] = 0.65 * result[mask] + 0.35 * np.array((0.0, 255.0, 0.0))
        result[outline] = np.array((255.0, 0.0, 0.0))
    return np.clip(result, 0, 255).astype(np.uint8)


def series_wobble(masks, angles=None):
    """ how much the object jumps around between the photos (relative to its own size)

    On a turntable the camera does not move, so the object keeps its place in every photo.
    When it does not, it was nudged while it was turned or the phone was held differently -
    and the carving, which intersects all the photos, then cuts into the object.

    Turning alone does move the silhouette of an object whose base is not round: the corner
    of a box comes nearer to the camera than its side does, so the bottom of its silhouette
    sinks and rises over a turn.  Where the angles are known that part is taken out first,
    because it says nothing about the object having moved.  A box of 70 x 50 mm, standing
    perfectly still, measured 7 % without that and 0.6 % with it.

    @param angles: the angle each photo was taken at, when they are known
    @returns: a tuple of the up and down movement and the sideways movement, both as a share
        of the height of the object in the photo (0.0 when there is nothing to measure)
    """
    tops, bottoms, middles, heights, measured = [], [], [], [], []
    for index, mask in enumerate(masks):
        rows = np.flatnonzero(np.asarray(mask).any(axis=1))
        columns = np.flatnonzero(np.asarray(mask).any(axis=0))
        if (rows.size == 0) or (columns.size == 0):
            continue
        measured.append(index)
        weights = np.asarray(mask, dtype=bool).sum(axis=0).astype(float)
        tops.append(float(rows[0]))
        bottoms.append(float(rows[-1]))
        # the centre of gravity instead of the middle of the two edges, which jumps
        # whenever a corner of the object comes into view
        middles.append(float((weights * np.arange(len(weights))).sum() / weights.sum()))
        heights.append(float(rows[-1] - rows[0] + 1))
    if len(tops) < 3:
        return 0.0, 0.0
    size = max(float(np.median(heights)), 1.0)
    tops, bottoms, middles = np.array(tops), np.array(bottoms), np.array(middles)
    if (angles is not None) and (len(angles) == len(masks)) and (len(tops) > 6):
        # the photos in which nothing was found have no angle to fit against
        kept = np.asarray(angles, dtype=float)[measured]
        tops, bottoms, middles = (_beyond_the_turn(kept, tops),
                                  _beyond_the_turn(kept, bottoms),
                                  _beyond_the_turn(kept, middles))
    vertical = max(_spread(tops), _spread(bottoms)) / size
    return vertical, _spread(middles) / size


def _spread(values):
    """ how far the values lie apart, without letting one odd photo decide

    A single photo in which the object was found badly says nothing about the object
    having moved - that photo is caught by the carving instead.  The spread is therefore
    taken from the middle of the series: a box standing perfectly still measured 4 % with
    the plain deviation and 1 % with this one, and the tolerance that the 4 % bought made
    the model 15 mm too wide.
    """
    values = np.asarray(values, dtype=float)
    if values.size == 0:
        return 0.0
    deviation = np.abs(values - np.median(values))
    return 1.4826 * float(np.median(deviation))


def _beyond_the_turn(angles, values):
    """ what is left of a measurement once the turning of the object explains its part """
    from pycam.Photogrammetry.alignment import _robust_fit, _turn_model
    design = _turn_model(angles, harmonics=3)
    return values - design @ _robust_fit(design, values)


def _reject_outlier_views(masks, names, warnings, minimum_views=6):
    """ drop the silhouettes that do not fit to the rest of the series

    The carving intersects all views, so a single silhouette that covers the whole photo - or
    only a corner of it - is enough to turn the model into something unrecognizable.  Such a
    view is much better ignored than trusted.
    """
    areas = np.array([float(mask.sum()) for mask in masks])
    usable = areas > 0
    if int(usable.sum()) < minimum_views:
        return masks
    median = float(np.median(areas[usable]))
    if median <= 0:
        return masks
    suspicious = usable & ((areas > 2.5 * median) | (areas < 0.4 * median))
    if not suspicious.any():
        return masks
    if int(usable.sum() - suspicious.sum()) < minimum_views:
        # if that many views disagree, the setup itself is wrong - keep everything and let
        # the warnings about the result explain the problem
        warnings.append("the silhouettes differ a lot in size - the separation of object and "
                        "background is unreliable")
        return masks
    rejected = [names[index] for index in np.nonzero(suspicious)[0]]
    warnings.append("ignoring {} photo(s) whose silhouette does not fit to the others: {}"
                    .format(len(rejected), ", ".join(rejected)))
    return [np.zeros_like(mask) if bad else mask
            for mask, bad in zip(masks, suspicious)]


def prepare_masks(image_paths, background_path=None, config=None, progress=None,
                  keep_images=False, angles=None):
    """ load all photos and reduce them to silhouettes

    @param angles: the turntable angle of each photo, when it is known - the movement of
        an object that is reported is then only the movement its turning cannot explain
    @param keep_images: also return the (scaled) photos, which are needed for a texture
    @returns: a PreparedPhotos object
    """
    config = config or ReconstructionConfig()
    image_paths = list(image_paths)
    background = None
    if background_path:
        background = _load_photo(background_path, config)
    debug_directory = None
    if config.debug_directory:
        debug_directory = os.path.expanduser(config.debug_directory)
        os.makedirs(debug_directory, exist_ok=True)
    warnings = []
    method = config.silhouette.method
    if method == "auto":
        _report(progress, "choosing the separation method", 0.02)
        samples = [_load_photo(path, config) for path in _sample_paths(image_paths)]
        if background is not None and samples and (background.shape != samples[0].shape):
            warnings.append("the reference photo has a different size than the photos - it is "
                            "ignored")
            background = None
        method, scores = choose_method(samples, background=background,
                                       config=config.silhouette)
        log.info("photogrammetry: separating the object by '%s' %s", method,
                 {name: round(value, 3) for name, value in scores.items()})
        if scores and max(scores.values()) < 0.25:
            warnings.append("none of the separation methods found a convincing object - check "
                            "the debug images and consider a reference photo of the empty "
                            "turntable")
    masks = []
    qualities = []
    images = [] if keep_images else None
    size = None
    for index, path in enumerate(image_paths):
        image = _load_photo(path, config)
        if size is None:
            size = (image.shape[1], image.shape[0])
        elif (image.shape[1], image.shape[0]) != size:
            raise InvalidDataError("all photos must have the same size: {} differs ({} != {})"
                                   .format(path, (image.shape[1], image.shape[0]), size))
        mask = extract_mask(image, background=background, config=config.silhouette,
                            method=method)
        quality = mask_quality(mask)
        quality["score"] = score_mask(mask)
        quality["name"] = os.path.basename(path)
        qualities.append(quality)
        if quality["area_fraction"] <= 0:
            warnings.append("no object was detected in '{}'".format(os.path.basename(path)))
        elif quality["area_fraction"] > 0.9:
            warnings.append("the silhouette covers almost the whole photo '{}' - check the "
                            "background separation".format(os.path.basename(path)))
        elif quality["touches_border"]:
            warnings.append("the object touches the border of '{}' - parts of it may be missing"
                            .format(os.path.basename(path)))
        masks.append(mask)
        if keep_images:
            kept, _scale = resize_to_max(image, config.texture_image_size)
            images.append(kept)
        if debug_directory:
            stem = "{:03d}_{}".format(index, os.path.splitext(os.path.basename(path))[0])
            save_image(os.path.join(debug_directory, "mask_" + stem + ".png"), mask)
            save_image(os.path.join(debug_directory, "overlay_" + stem + ".png"),
                       overlay_mask(image, mask))
        _report(progress, "analyzing photo {}/{}".format(index + 1, len(image_paths)),
                0.3 * (index + 1) / max(len(image_paths), 1))
    if config.drop_outlier_views:
        masks = _reject_outlier_views(masks, [item["name"] for item in qualities], warnings)
    vertical, sideways = series_wobble(masks, angles=angles)
    if max(vertical, sideways) > 0.03:
        warnings.append("the object does not sit still in the photos ({:.0f} % of its height "
                        "up and down, {:.0f} % sideways) - keep the phone in one place and "
                        "turn the object without pushing it"
                        .format(100 * vertical, 100 * sideways))
    if debug_directory:
        _write_debug_report(debug_directory, method, qualities, warnings)
    return PreparedPhotos(masks, size, warnings, images=images, method=method,
                          qualities=qualities)


def _write_debug_report(directory, method, qualities, warnings):
    """ summarize what was found in every photo """
    lines = ["separation method: {}".format(method), "",
             "{:<28s} {:>8s} {:>8s} {:>8s} {:>7s}".format("photo", "area", "fill", "offset",
                                                          "rating")]
    for item in qualities:
        lines.append("{:<28s} {:8.4f} {:8.2f} {:8.2f} {:7.2f}"
                     .format(item["name"][:28], item["area_fraction"], item["fill_ratio"],
                             item["center_offset"], item["score"]))
    if warnings:
        lines.extend(["", "warnings:"])
        lines.extend("  " + warning for warning in warnings)
    with open(os.path.join(directory, "report.txt"), "w") as out_file:
        out_file.write("\n".join(lines) + "\n")


def coverage_per_view(grid, cameras, masks):
    """ how much of every single silhouette is explained by the carved volume """
    from pycam.Photogrammetry.silhouette import close_mask, dilate, fill_holes
    if grid.count == 0:
        return [0.0] * len(masks)
    points = grid.centers(np.flatnonzero(grid.occupancy.reshape(-1)))
    middle = points.mean(axis=0)
    ratios = []
    for camera, mask in zip(cameras, masks):
        area = float(mask.sum())
        if area <= 0:
            ratios.append(0.0)
            continue
        pixels, depth = camera.project(points)
        columns = np.floor(pixels[:, 0]).astype(np.int64)
        rows = np.floor(pixels[:, 1]).astype(np.int64)
        visible = ((depth > 0) & (columns >= 0) & (columns < mask.shape[1])
                   & (rows >= 0) & (rows < mask.shape[0]))
        projected = np.zeros(mask.shape, dtype=bool)
        projected[rows[visible], columns[visible]] = True
        # one voxel covers several pixels - close the gaps between their centers
        distance = max(float(np.linalg.norm(camera.center - middle)), 1e-6)
        radius = int(np.ceil(float(grid.spacing.max()) * camera.intrinsics.fx / distance))
        projected = fill_holes(close_mask(dilate(projected, max(radius, 1)), 1))
        ratios.append(float((projected & mask).sum()) / area)
    return ratios


def hull_coverage(grid, cameras, masks):
    """ how much of every silhouette is explained by the carved volume (0 .. 1)

    The carved volume always projects *into* the silhouettes, never beyond them.  How much of
    them it fills is therefore a measure for the agreement between the assumed capture setup
    and the photos.
    """
    ratios = [value for value, mask in zip(coverage_per_view(grid, cameras, masks), masks)
              if mask.sum() > 0]
    return float(np.mean(ratios)) if ratios else 0.0


def estimate_target_z(session, masks, config=None, resolution=52, iterations=4):
    """ find the height that the camera was aimed at

    Nobody measures that angle, and a guess that is a few degrees off tilts the whole model -
    it becomes too high or lopsided.  The camera is assumed to be aimed at the middle of the
    object, as everybody does without thinking about it.  The height of the object is not
    taken from the declared search volume though (which is usually chosen generously), but
    measured on a rough carving, and that measurement is repeated until it agrees with itself.

    @returns: a tuple of the estimated height and the rating of the agreement (0 .. 1).  A
        low rating means that the assumed setup does not explain the photos at all - the
        estimate is then not worth more than the original guess.
    """
    config = config or ReconstructionConfig()
    usable = [index for index, mask in enumerate(masks) if mask.any()]
    if len(usable) < 3:
        return None, 0.0
    masks = [masks[index] for index in usable]
    angles = [session.angles[index] for index in usable]
    height, width = masks[0].shape
    intrinsics = session.get_intrinsics(width, height)
    low, high = session.rig.bounds
    rig = session.rig
    target = rig.effective_target_z
    grid = None
    cameras = None
    for _ in range(max(int(iterations), 1)):
        cameras = turntable_cameras(intrinsics, angles, distance=rig.distance,
                                    height=rig.height, target_z=target,
                                    clockwise=rig.clockwise)
        grid = carve(cameras, masks, low, high, resolution=resolution,
                     max_missing_views=config.max_missing_views,
                     outside_is_background=config.outside_is_background)
        box = grid.occupied_bounds(margin=0)
        if box is None:
            return None, 0.0
        measured = float(box[1][2] - box[0][2])
        if measured <= 0:
            return None, 0.0
        log.debug("photogrammetry: aiming at %.1f gives an object of %.1f mm", target, measured)
        if abs(measured / 2.0 - target) <= 0.01 * rig.object_height:
            break
        # move only a part of the way, so that the estimate cannot start oscillating
        target += 0.7 * (measured / 2.0 - target)
    return float(target), hull_coverage(grid, cameras, masks)


def reconstruct(session, config=None, progress=None):
    """ turn a capture session into a triangle mesh

    @param session: a CaptureSession
    @param config: an optional ReconstructionConfig
    @param progress: an optional callable receiving a message and a completion ratio
    @returns: a ReconstructionResult
    """
    config = config or ReconstructionConfig()
    if len(session) < 2:
        raise InvalidDataError("at least two photos are required for a reconstruction (got {})"
                               .format(len(session)))
    prepared = prepare_masks(session.image_paths, session.background_path, config=config,
                             progress=progress, keep_images=config.texture,
                             angles=[shot.angle for shot in session.shots])
    masks = prepared.masks
    warnings = prepared.warnings
    if config.auto_aim and (session.rig.target_z is None):
        _report(progress, "locating the camera", 0.32)
        estimate, rating = estimate_target_z(session, masks, config)
        log.info("photogrammetry: the camera seems to aim at z=%s (rating %.2f)",
                 "?" if estimate is None else round(estimate, 1), rating)
        if (estimate is not None) and (rating >= TRUSTED_AIM_RATING):
            assumed = session.rig.effective_target_z
            session = session.with_target_z(estimate)
            if abs(estimate - assumed) > 0.05 * max(session.rig.object_height, 1.0):
                warnings.append("the camera seems to be aimed at {:.0f} mm above the turntable "
                                "instead of {:.0f} mm - add '--target-z {:.0f}' to keep this "
                                "value".format(estimate, assumed, estimate))
        elif estimate is not None:
            # the silhouettes cannot be explained by any aim of the camera: something else is
            # wrong, and guessing the angle would only add a second error
            warnings.append("the assumed capture setup explains only {:.0f} % of the "
                            "silhouettes - please check --distance, --height and --fov"
                            .format(100 * rating))
    cameras = session.get_cameras(*prepared.size)
    usable = [index for index, mask in enumerate(masks) if mask.any()]
    if len(usable) < 2:
        raise InvalidDataError("the object could not be separated from the background - please "
                               "check the lighting or capture a reference photo of the empty "
                               "turntable")
    if len(usable) < len(masks):
        warnings.append("{} of {} photos were ignored, since no object was detected"
                        .format(len(masks) - len(usable), len(masks)))
    used_masks = [masks[index] for index in usable]
    used_cameras = [cameras[index] for index in usable]
    used_images = None
    if prepared.images is not None:
        used_images = [prepared.images[index] for index in usable]
    low, high = session.rig.bounds
    result = reconstruct_from_masks(used_cameras, used_masks, low, high, config=config,
                                    progress=progress, warnings=warnings, images=used_images)
    result.statistics["photos"] = len(masks)
    result.statistics["used_photos"] = len(usable)
    result.statistics["method"] = prepared.method
    return result


def reconstruct_from_masks(cameras, masks, low, high, config=None, progress=None, warnings=None,
                           images=None):
    """ carve the visual hull of the given silhouettes and convert it into a mesh

    @param images: the photos belonging to the silhouettes - only needed for a texture
    """
    config = config or ReconstructionConfig()
    warnings = list(warnings or [])
    masks = [np.asarray(mask, dtype=bool) for mask in masks]
    shapes = {mask.shape for mask in masks}
    if len(shapes) > 1:
        raise InvalidDataError("all silhouettes must have the same size: {}".format(shapes))
    moved = 0.0
    if config.align_photos:
        masks, moved = align_to_turntable(cameras, masks, low, high, warnings)
    tolerance = config.max_missing_views
    if tolerance == "auto":
        tolerance = choose_tolerance(cameras, masks, low, high, moved=moved)
    _report(progress, "carving the volume", 0.35)

    def carving_progress(message, ratio):
        _report(progress, message, 0.35 + 0.45 * ratio)

    grid = carve_refined(cameras, masks, low, high, resolution=config.resolution,
                         coarse_resolution=config.coarse_resolution,
                         max_missing_views=tolerance,
                         outside_is_background=config.outside_is_background,
                         progress=carving_progress)
    if grid.count == 0:
        raise InvalidDataError("the silhouettes do not overlap - please verify the turntable "
                               "angles and the camera distance of the capture setup")
    if config.true_height:
        grid, removed = grid.trimmed_above(float(low[2]) + config.true_height)
        if removed > 0.5:
            warnings.append("cut {:.1f} mm off the top: a camera above the object cannot "
                            "cut it off by itself".format(removed))
        if grid.count == 0:
            raise InvalidDataError("nothing is left below the stated height of the object")
    warnings.extend(_check_volume_usage(grid))
    _report(progress, "building the surface", 0.85)
    # an empty margin around the volume keeps the resulting surface closed
    padded = grid.padded(2)
    field = smooth_field(padded.as_field(), config.field_smoothing)
    field, pinches = close_pinches(field, iso=0.5)
    if pinches:
        log.debug("photogrammetry: closed %d pinch(es) of the carved volume", pinches)
    mesh = extract_surface(field, iso=0.5, origin=padded.origin + 0.5 * padded.spacing,
                           spacing=padded.spacing)
    if mesh.is_empty:
        raise InvalidDataError("no surface could be extracted from the carved volume")
    if config.remove_small_parts:
        mesh = mesh.remove_small_components(keep=1)
    if config.mesh_smoothing > 0:
        _report(progress, "smoothing the model", 0.92)
        mesh = mesh.smoothed(config.mesh_smoothing)
    if config.texture:
        if images is None:
            warnings.append("no texture was built, since the photos are not available here")
        else:
            def texture_progress(message, ratio):
                _report(progress, message, 0.94 + 0.05 * ratio)

            # the texture is painted while the model still stands where it was photographed
            views, small_masks = texture_views(cameras, masks, images)
            mesh = texture_mesh(mesh, views, images, masks=small_masks, grid=grid,
                                config=config.texture_config, progress=texture_progress)
    if config.object_size:
        mesh = mesh.scaled_to_size(config.object_size, axes=(0, 1))
    if config.center_model:
        mesh = mesh.centered_on_origin()
    mesh, repairs = make_printable(mesh)
    for action in repairs:
        warnings.append("made the model printable: {}".format(action))
    thin = thin_share(grid, config.wall_thickness)
    if thin > 0.02:
        warnings.append("{:.0f} % of the model is thinner than {:.1f} mm - a printer cannot "
                        "make those places".format(100 * thin, config.wall_thickness))
    if not mesh.is_watertight():
        # this happens where the carved volume touches itself along an edge only - the model
        # is usable, but a slicer may complain about it
        warnings.append("the surface of the model is not completely closed - a slightly "
                        "different --resolution usually avoids that")
    _report(progress, "finished", 1.0)
    statistics = {"voxels": grid.count, "voxel_size": float(grid.spacing.max()),
                  "triangles": len(mesh.faces), "views": len(cameras), "thin_share": thin}
    return ReconstructionResult(mesh, grid, cameras, masks, warnings, statistics)


def _coverage_of(cameras, masks, low, high, resolution=44):
    """ how well a carving from these silhouettes explains them again """
    grid = carve(cameras, masks, low, high, resolution=resolution,
                 max_missing_views=vote_tolerance(len(cameras)))
    if grid.count == 0:
        return 0.0
    return hull_coverage(grid, cameras, masks)


def align_to_turntable(cameras, masks, low, high, warnings):
    """ move the silhouettes to where a turntable would have put them, if that helps

    The photos of a scan by hand do not fit a turntable: the object is nudged while it is
    turned and the phone is held a little higher than before.  The carving intersects all
    of them, so it cuts into the object everywhere they disagree.  Where the correction
    explains the photos better than the originals do, it is kept - otherwise the photos
    were not a turntable series at all and are left alone.

    @returns: a tuple of the silhouettes to carve from and how far they had to be moved,
        as a share of the height of the object in the photo
    """
    aligned, correction = align_masks(masks, turntable_azimuths(cameras))
    if correction < 1.0:
        return masks, 0.0
    before = _coverage_of(cameras, masks, low, high)
    after = _coverage_of(cameras, aligned, low, high)
    if after <= before + 0.01:
        return masks, 0.0
    warnings.append("moved the photos by up to {:.0f} pixels onto the turntable, which "
                    "explains {:.0f} % of the silhouettes instead of {:.0f} %"
                    .format(correction, 100 * after, 100 * before))
    heights = [float(np.flatnonzero(np.asarray(mask).any(axis=1)).size) for mask in masks]
    return aligned, correction / max(float(np.median(heights)), 1.0)


def texture_views(cameras, masks, images):
    """ match the cameras and the silhouettes to the size of the kept photos

    The silhouettes decide how exact the shape is, so they are analyzed as large as the
    photos allow, while the photos that paint the texture are kept smaller - two dozen of
    them at full size is what runs a phone out of memory.  Projecting into the smaller
    photos needs the camera scaled down with them.
    """
    shape = np.asarray(images[0]).shape[:2]
    if tuple(np.asarray(masks[0]).shape[:2]) == tuple(shape):
        return cameras, masks
    height, width = int(shape[0]), int(shape[1])
    source = np.asarray(masks[0]).shape
    rows = np.minimum((np.arange(height) * source[0] / height).astype(int), source[0] - 1)
    columns = np.minimum((np.arange(width) * source[1] / width).astype(int), source[1] - 1)
    smaller = [np.asarray(mask, dtype=bool)[rows][:, columns] for mask in masks]
    views = [Camera(camera.intrinsics.resized(width, height), camera.rotation,
                    camera.center)
             for camera in cameras]
    return views, smaller


def choose_tolerance(cameras, masks, low, high, resolution=44, limit=None, moved=0.0):
    """ how many photos a voxel may be missing from before it is cut away

    The tolerance is what keeps a photo in which the object sat somewhere else from eating
    the model, and it costs size: on a glue stick of 20 mm, letting three photos in
    twenty-four disagree made it 21.5 mm, while letting none made it 20.2 mm.  So it is
    measured rather than assumed, from two things that are visible in the photos once they
    have been put back onto the turntable:

      - the movement that the alignment could not explain.  When every photo is still off
        by a pixel or two, no single photo is to blame and only the tolerance helps; this
        was measured to be the difference between 18.2 mm and 21.0 mm on a hand-held scan.
      - photos that the carving cannot explain at all, which is what a silhouette looks
        like when the object was found badly.  One such photo shows up as a view that is
        explained to 80 % where the others reach 98 %.
    """
    limit = vote_tolerance(len(cameras)) if limit is None else int(limit)
    if limit <= 0:
        return 0
    # Count the photos that sit somewhere of their own.  This is the question the carving
    # actually asks - how many of them may be ignored for any one voxel - and it is not
    # the same as how much the series moves on average: a low wide box whose silhouette
    # swings by a few pixels over a turn needs no room at all, while three photos that
    # were nudged need exactly three.
    astray = photos_out_of_place(masks, turntable_azimuths(cameras))
    # Once the photos have been put back onto the turntable none of them is out of place
    # any more, and what is left is the part of the movement the correction could not
    # reach.  That part grows with how far the series had to be moved: a hand-held series
    # was moved by 37 % of the height of the object and still wanted room, while three
    # nudged photos were moved by 12 % and did not.
    after_moving = int(round(limit * min(max((float(moved) - 0.05) / 0.45, 0.0), 1.0)))
    return int(min(max(astray, after_moving), limit))


def _check_volume_usage(grid):
    """ warn if the object seems to be bigger than the volume that was searched """
    warnings = []
    occupancy = grid.occupancy
    faces = {"-X": occupancy[0], "+X": occupancy[-1], "-Y": occupancy[:, 0],
             "+Y": occupancy[:, -1], "+Z": occupancy[:, :, -1]}
    touching = sorted(name for name, plane in faces.items() if plane.any())
    if touching:
        warnings.append("the model reaches the border of the search volume ({}) - increase the "
                        "object diameter or height".format(", ".join(touching)))
    filled = grid.count / occupancy.size
    if filled > 0.5:
        warnings.append("more than half of the search volume is filled - the silhouettes are "
                        "probably too big or the camera distance is wrong")
    elif grid.count > 0:
        # the resolution is spread over the whole volume, so an object that uses little of
        # it is carved from few voxels and comes out blocky
        spans, size = [], []
        for axis in range(3):
            others = tuple(index for index in range(3) if index != axis)
            used = np.flatnonzero(occupancy.any(axis=others))
            voxels = used[-1] - used[0] + 1
            spans.append(voxels / occupancy.shape[axis])
            size.append(voxels * grid.spacing[axis])
        share = max(spans)
        if share < 0.45:
            warnings.append("the model uses only {:.0f} % of the search volume (it measures "
                            "{:.0f} x {:.0f} x {:.0f} mm) - entering the real size of the "
                            "object makes the model much finer"
                            .format(100 * share, *size))
    return warnings


def reconstruct_session(directory, config=None, progress=None):
    """ load a capture session from a directory and reconstruct it """
    return reconstruct(load_session(directory), config=config, progress=progress)
