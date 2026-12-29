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
"""

import math
import os
import re
import shutil
import tempfile
import unittest

import pycam.Test

try:
    import numpy as np
except ImportError:
    np = None

if np is not None:
    from pycam.Photogrammetry.camera import (Camera, CameraIntrinsics, height_overshoot,
                                             turntable_angles, turntable_cameras)
    from pycam.Photogrammetry.carving import (carve, carve_refined,
                                              judge_outside_per_view, mask_touches_border,
                                              vote_tolerance)
    from pycam.Photogrammetry.images import available_backends, save_image
    from pycam.Photogrammetry.mesh import Mesh
    from pycam.Photogrammetry import alignment, pipeline
    from pycam.Photogrammetry.printability import (PrintReport, count_shells, make_printable,
                                                   thin_share)
    from pycam.Photogrammetry.pipeline import (ReconstructionConfig, prepare_masks,
                                               reconstruct, reconstruct_from_masks)
    from pycam.Photogrammetry import preview, synthetic
    from pycam.Photogrammetry.session import (CaptureSession, TurntableRig, load_session,
                                              session_from_directory)
    from pycam.Photogrammetry.silhouette import (SilhouetteConfig, _label_components_numpy,
                                                 choose_method, extract_mask, fill_holes,
                                                 keep_largest_component, otsu_threshold,
                                                 score_mask, select_object_component,
                                                 grow_into_faint_parts,
                                                 shadow_pixels)
    from pycam.Photogrammetry.surfacenets import close_pinches, extract_surface
    from pycam.Photogrammetry.texturing import (TextureConfig, bake_texture, cylindrical_uv,
                                                exposure_gains, texture_mesh)

requires_numpy = unittest.skipIf(np is None, "numpy is not available")


def _sphere_field(samples=40, radius=1.0, extent=1.6):
    axis = np.linspace(-extent, extent, samples)
    x, y, z = np.meshgrid(axis, axis, axis, indexing="ij")
    spacing = 2 * extent / (samples - 1)
    return radius ** 2 - (x ** 2 + y ** 2 + z ** 2), spacing


@requires_numpy
class TestCamera(pycam.Test.PycamTestCase):

    def test_intrinsics_from_field_of_view(self):
        intrinsics = CameraIntrinsics.from_fov(640, 480, 60.0)
        self.assertAlmostEqual(intrinsics.horizontal_fov, 60.0, places=6)
        self.assertAlmostEqual(intrinsics.fx, 320.0 / math.tan(math.radians(30.0)), places=6)
        self.assertAlmostEqual(intrinsics.cx, 320.0)
        self.assertAlmostEqual(intrinsics.cy, 240.0)

    def test_intrinsics_resized(self):
        half = CameraIntrinsics.from_fov(640, 480, 60.0).resized(320, 240)
        self.assertEqual((half.width, half.height), (320, 240))
        self.assertAlmostEqual(half.horizontal_fov, 60.0, places=6)

    def test_intrinsics_rejects_invalid_values(self):
        self.assertRaises(ValueError, CameraIntrinsics.from_fov, 640, 480, 0.0)
        self.assertRaises(ValueError, CameraIntrinsics, 0, 480, 100.0)

    def test_projection_of_the_target(self):
        intrinsics = CameraIntrinsics.from_fov(640, 480, 60.0)
        camera = Camera.look_at(intrinsics, (300.0, 0.0, 50.0), (0.0, 0.0, 50.0))
        pixels, depth = camera.project([(0.0, 0.0, 50.0)])
        self.assertAlmostEqual(pixels[0][0], intrinsics.cx, places=6)
        self.assertAlmostEqual(pixels[0][1], intrinsics.cy, places=6)
        self.assertAlmostEqual(depth[0], 300.0, places=6)

    def test_image_orientation(self):
        """ the image has to be upright and not mirrored """
        intrinsics = CameraIntrinsics.from_fov(640, 480, 60.0)
        camera = Camera.look_at(intrinsics, (300.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        pixels, _ = camera.project([(0.0, 0.0, 10.0), (0.0, 10.0, 0.0)])
        # a point above the target appears in the upper half of the image
        self.assertLess(pixels[0][1], intrinsics.cy)
        # a point to the left of the camera appears in the right half of the image
        self.assertGreater(pixels[1][0], intrinsics.cx)

    def test_turntable_angles(self):
        self.assertEqual(turntable_angles(4), [0.0, 90.0, 180.0, 270.0])
        self.assertEqual(turntable_angles(3, sweep=180.0), [0.0, 90.0, 180.0])

    def test_turntable_geometry(self):
        intrinsics = CameraIntrinsics.from_fov(320, 240, 55.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(8), distance=400.0,
                                    height=200.0, target_z=50.0)
        self.assertEqual(len(cameras), 8)
        for camera in cameras:
            self.assertAlmostEqual(math.hypot(camera.center[0], camera.center[1]), 400.0,
                                   places=6)
            self.assertAlmostEqual(camera.center[2], 200.0, places=6)
            pixels, depth = camera.project([(0.0, 0.0, 50.0)])
            self.assertGreater(depth[0], 0.0)
            self.assertAlmostEqual(pixels[0][0], intrinsics.cx, places=6)
            self.assertAlmostEqual(pixels[0][1], intrinsics.cy, places=6)

    def test_rotating_the_object_matches_the_camera_positions(self):
        """ turning the object by an angle must be the same as orbiting the camera """
        intrinsics = CameraIntrinsics.from_fov(320, 240, 55.0)
        angles = turntable_angles(6)
        cameras = turntable_cameras(intrinsics, angles, distance=350.0, height=120.0,
                                    target_z=40.0)
        point = np.array((30.0, -12.0, 65.0))
        for angle, camera in zip(angles, cameras):
            theta = math.radians(angle)
            rotated = np.array((point[0] * math.cos(theta) - point[1] * math.sin(theta),
                                point[0] * math.sin(theta) + point[1] * math.cos(theta),
                                point[2]))
            direct, _ = camera.project([point])
            via_rotation, _ = cameras[0].project([rotated])
            self.assertAlmostEqual(direct[0][0], via_rotation[0][0], places=6)
            self.assertAlmostEqual(direct[0][1], via_rotation[0][1], places=6)


@requires_numpy
class TestSurfaceExtraction(pycam.Test.PycamTestCase):

    def test_sphere(self):
        field, spacing = _sphere_field(samples=40, radius=1.0, extent=1.6)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        self.assertFalse(mesh.is_empty)
        self.assertTrue(mesh.is_watertight())
        # a positive volume proves that all triangles are oriented outwards
        self.assertGreater(mesh.volume, 0)
        self.assertAlmostEqual(mesh.volume, 4 * math.pi / 3, delta=0.15)
        low, high = mesh.bounds
        for axis in range(3):
            self.assertAlmostEqual(low[axis], -1.0, delta=0.1)
            self.assertAlmostEqual(high[axis], 1.0, delta=0.1)

    def test_normals_point_away_from_the_center(self):
        field, spacing = _sphere_field(samples=30)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        centers = mesh.triangle_corners.mean(axis=1)
        outwards = np.einsum("ij,ij->i", mesh.face_normals(), centers)
        self.assertTrue((outwards > 0).all())

    def test_vertex_normals(self):
        field, spacing = _sphere_field(samples=30)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        for smoothing in (0, 2):
            normals = mesh.vertex_normals(smoothing=smoothing)
            self.assertEqual(normals.shape, mesh.vertices.shape)
            self.assertTrue(np.allclose(np.linalg.norm(normals, axis=1), 1.0))
            # on a sphere every normal points away from the center
            outwards = np.einsum("ij,ij->i", normals, mesh.vertices)
            self.assertTrue((outwards > 0).all())

    def test_empty_volumes(self):
        self.assertTrue(extract_surface(np.zeros((5, 5, 5)), iso=0.5).is_empty)
        self.assertTrue(extract_surface(np.ones((5, 5, 5)), iso=0.5).is_empty)


@requires_numpy
class TestMesh(pycam.Test.PycamTestCase):

    def _tetrahedron(self):
        vertices = np.array(((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0),
                             (0.0, 0.0, 10.0)))
        faces = np.array(((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)))
        return Mesh(vertices, faces)

    def test_properties(self):
        mesh = self._tetrahedron()
        self.assertEqual(len(mesh), 4)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.volume, 1000.0 / 6.0, places=6)
        self.assertAlmostEqual(mesh.flipped().volume, -1000.0 / 6.0, places=6)
        self.assert_vector_equal(tuple(mesh.size), (10.0, 10.0, 10.0))

    def test_broken_faces_are_rejected(self):
        self.assertRaises(ValueError, Mesh, np.zeros((3, 3)), np.array(((0, 1, 5),)))

    def test_scaling_and_centering(self):
        mesh = self._tetrahedron().scaled_to_size(50.0, axes=(0, 1))
        self.assertAlmostEqual(mesh.size[0], 50.0, places=6)
        self.assertAlmostEqual(mesh.size[2], 50.0, places=6)
        centered = mesh.centered_on_origin()
        low, high = centered.bounds
        self.assertAlmostEqual(low[2], 0.0, places=6)
        self.assertAlmostEqual(low[0] + high[0], 0.0, places=6)
        self.assertAlmostEqual(low[1] + high[1], 0.0, places=6)

    def test_smoothing_keeps_the_mesh_closed(self):
        field, spacing = _sphere_field(samples=26)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        smoothed = mesh.smoothed(iterations=3)
        self.assertEqual(len(smoothed.faces), len(mesh.faces))
        self.assertTrue(smoothed.is_watertight())
        # Taubin smoothing must not shrink the model noticeably
        self.assertAlmostEqual(smoothed.volume / mesh.volume, 1.0, delta=0.1)

    def test_remove_small_components(self):
        mesh = self._tetrahedron()
        speckle = self._tetrahedron().scaled(0.05).translated((100.0, 0.0, 0.0))
        combined = Mesh(np.vstack((mesh.vertices, speckle.vertices)),
                        np.vstack((mesh.faces, speckle.faces + len(mesh.vertices))))
        self.assertEqual(len(combined.faces), 8)
        cleaned = combined.remove_small_components(keep=1)
        self.assertEqual(len(cleaned.faces), 4)
        self.assertAlmostEqual(cleaned.volume, mesh.volume, places=6)

    def test_stl_export_can_be_imported_by_pycam(self):
        from pycam.Importers.STLImporter import import_model
        mesh = self._tetrahedron()
        directory = tempfile.mkdtemp(prefix="pycam-photo3d-")
        try:
            for binary in (True, False):
                filename = os.path.join(directory, "binary-{}.stl".format(binary))
                mesh.write_stl(filename, binary=binary)
                model = import_model(filename)
                self.assertEqual(len(model.triangles()), 4)
                self.assertAlmostEqual(model.maxz, 10.0, places=4)
        finally:
            shutil.rmtree(directory)

    def test_conversion_to_a_pycam_model(self):
        model = self._tetrahedron().to_pycam_model()
        self.assertEqual(len(model.triangles()), 4)
        self.assertAlmostEqual(model.maxx, 10.0, places=6)
        self.assertAlmostEqual(model.minz, 0.0, places=6)


@requires_numpy
class TestSilhouette(pycam.Test.PycamTestCase):

    def _photo_with_disk(self, size=(120, 160), center=(60, 80), radius=30):
        rows, columns = np.ogrid[:size[0], :size[1]]
        mask = ((rows - center[0]) ** 2 + (columns - center[1]) ** 2) <= radius ** 2
        image = np.zeros(size + (3,), dtype=np.uint8)
        image[:] = (230, 230, 225)
        image[mask] = (40, 90, 200)
        return image, mask

    def test_background_method(self):
        image, expected = self._photo_with_disk()
        background = np.zeros_like(image)
        background[:] = (230, 230, 225)
        mask = extract_mask(image, background=background,
                            config=SilhouetteConfig(method="background"))
        self.assertGreater((mask == expected).mean(), 0.99)

    def test_chroma_method(self):
        image, expected = self._photo_with_disk()
        mask = extract_mask(image, config=SilhouetteConfig(method="chroma"))
        self.assertGreater((mask == expected).mean(), 0.99)

    def test_threshold_method_finds_dark_and_bright_objects(self):
        image, expected = self._photo_with_disk()
        mask = extract_mask(image, config=SilhouetteConfig(method="threshold"))
        self.assertGreater((mask == expected).mean(), 0.99)
        inverted = 255 - image
        mask = extract_mask(inverted, config=SilhouetteConfig(method="threshold"))
        self.assertGreater((mask == expected).mean(), 0.99)

    def test_background_method_requires_a_reference(self):
        image, _ = self._photo_with_disk()
        self.assertRaises(ValueError, extract_mask, image, None,
                          SilhouetteConfig(method="background"))

    def test_speckles_are_removed(self):
        image, expected = self._photo_with_disk()
        image[5, 5] = (0, 0, 0)
        image[100:102, 150:152] = (0, 0, 0)
        mask = extract_mask(image, config=SilhouetteConfig(method="chroma"))
        self.assertFalse(mask[5, 5])
        self.assertGreater((mask == expected).mean(), 0.99)

    def test_connected_components(self):
        mask = np.zeros((20, 20), dtype=bool)
        mask[2:5, 2:5] = True
        mask[10:18, 10:18] = True
        labels, count = _label_components_numpy(mask)
        self.assertEqual(count, 2)
        self.assertEqual(len(set(labels[mask].tolist())), 2)
        self.assertEqual(labels[0, 0], 0)
        biggest = keep_largest_component(mask)
        self.assertEqual(int(biggest.sum()), 64)

    def test_fill_holes(self):
        mask = np.zeros((20, 20), dtype=bool)
        mask[4:16, 4:16] = True
        mask[8:12, 8:12] = False
        self.assertEqual(int(fill_holes(mask).sum()), 144)

    def test_otsu_threshold(self):
        values = np.concatenate((np.full(500, 30, dtype=np.uint8),
                                 np.full(500, 200, dtype=np.uint8)))
        threshold = otsu_threshold(values)
        self.assertTrue(30 <= threshold < 200)
        # the threshold has to separate the two groups of values
        self.assertEqual(int((values > threshold).sum()), 500)


@requires_numpy
class TestCarving(pycam.Test.PycamTestCase):

    def _setup(self, count=16, width=200, height=160):
        intrinsics = CameraIntrinsics.from_fov(width, height, 50.0)
        return turntable_cameras(intrinsics, turntable_angles(count), distance=420.0,
                                 height=260.0, target_z=45.0)

    def test_carving_a_sphere(self):
        cameras = self._setup()
        points = synthetic.sample_solid(synthetic.sphere(radius=35.0, center=(0.0, 0.0, 45.0)),
                                        (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=60)
        masks = synthetic.render_masks(cameras, points)
        grid = carve(cameras, masks, (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=48)
        self.assertGreater(grid.count, 0)
        low, high = grid.occupied_bounds(margin=0)
        self.assertAlmostEqual(high[0] - low[0], 70.0, delta=6.0)
        self.assertAlmostEqual(high[1] - low[1], 70.0, delta=6.0)
        self.assertAlmostEqual((low[2] + high[2]) / 2, 45.0, delta=6.0)
        # all cameras are located around the object, thus its top and its bottom are not seen
        # from a steep angle: the visual hull is a bit longer along the rotation axis
        self.assertGreater(high[2] - low[2], 68.0)
        self.assertLess(high[2] - low[2], 95.0)
        # the visual hull always contains the object itself
        self.assertGreater(grid.volume, 0.9 * 4 * math.pi * 35.0 ** 3 / 3)

    def test_missing_silhouette_removes_everything(self):
        cameras = self._setup(count=8)
        masks = [np.zeros((160, 200), dtype=bool) for _ in cameras]
        grid = carve(cameras, masks, (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=24)
        self.assertEqual(grid.count, 0)

    def test_a_wrong_silhouette_can_be_outvoted(self):
        cameras = self._setup(count=12)
        points = synthetic.sample_solid(synthetic.sphere(radius=30.0, center=(0.0, 0.0, 45.0)),
                                        (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=50)
        masks = synthetic.render_masks(cameras, points)
        masks[3] = np.zeros_like(masks[3])
        strict = carve(cameras, masks, (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=32)
        self.assertEqual(strict.count, 0)
        tolerant = carve(cameras, masks, (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0),
                         resolution=32, max_missing_views=1)
        self.assertGreater(tolerant.count, 0)

    def test_refined_carving_matches_the_object(self):
        cameras = self._setup(count=18)
        shape = synthetic.demo_object(height=90.0, base_radius=30.0)
        points = synthetic.sample_solid(shape, (-60.0, -60.0, 0.0), (60.0, 60.0, 120.0),
                                        resolution=70)
        masks = synthetic.render_masks(cameras, points)
        grid = carve_refined(cameras, masks, (-60.0, -60.0, 0.0), (60.0, 60.0, 120.0),
                             resolution=90, coarse_resolution=36)
        low, high = grid.occupied_bounds(margin=0)
        self.assertAlmostEqual(high[0] - low[0], 60.0, delta=6.0)
        self.assertAlmostEqual(high[2] - low[2], 90.0, delta=6.0)
        self.assertAlmostEqual(low[2], 0.0, delta=3.0)


@requires_numpy
class TestCroppedPhotos(pycam.Test.PycamTestCase):
    """ a photo may only carve where it can actually look """

    WIDE, LONG, THICK = 100.0, 170.0, 35.0
    LOW, HIGH = (-130.0, -130.0, 0.0), (130.0, 130.0, 260.0)

    def _solid(self):
        half = np.array([self.LONG, self.WIDE, self.THICK]) / 2.0
        centre = np.array([0.0, 0.0, self.THICK / 2.0])

        def contains(points):
            return (np.abs(points - centre) <= half).all(axis=1)
        return contains

    def _masks(self, fov, distance, height, count=16):
        intrinsics = CameraIntrinsics.from_fov(360, 480, fov)
        cameras = turntable_cameras(intrinsics, turntable_angles(count), distance=distance,
                                    height=height, target_z=self.THICK / 2.0)
        points = synthetic.sample_solid(self._solid(), self.LOW, self.HIGH, resolution=70)
        return cameras, synthetic.render_masks(cameras, points)

    def test_a_silhouette_at_the_edge_is_recognized(self):
        self.assertFalse(mask_touches_border(np.zeros((5, 5), dtype=bool)))
        inner = np.zeros((5, 5), dtype=bool)
        inner[2, 2] = True
        self.assertFalse(mask_touches_border(inner))
        for row, column in ((0, 2), (4, 2), (2, 0), (2, 4)):
            edge = np.zeros((5, 5), dtype=bool)
            edge[row, column] = True
            self.assertTrue(mask_touches_border(edge))

    def test_only_the_cut_photos_stop_carving_outside(self):
        whole = np.zeros((6, 6), dtype=bool)
        whole[2:4, 2:4] = True
        cut = np.zeros((6, 6), dtype=bool)
        cut[2:4, :3] = True
        self.assertEqual(judge_outside_per_view([whole, cut]), [True, False])
        self.assertEqual(judge_outside_per_view([whole, cut], True), [True, True])
        self.assertEqual(judge_outside_per_view([whole, cut], False), [False, False])

    def test_photos_that_show_everything_are_carved_as_before(self):
        cameras, masks = self._masks(50.0, 350.0, 200.0)
        self.assertFalse(any(mask_touches_border(mask) for mask in masks))
        sizes = []
        for mode in (True, "auto"):
            grid = carve(cameras, masks, self.LOW, self.HIGH, resolution=70,
                         outside_is_background=mode)
            sizes.append(grid.occupancy.sum())
        self.assertEqual(sizes[0], sizes[1])

    def test_a_cut_photo_does_not_shorten_the_model(self):
        """ the frame of the worst photo used to cut the model off """
        cameras, masks = self._masks(28.0, 300.0, 120.0)
        self.assertGreater(sum(1 for mask in masks if mask_touches_border(mask)), 8)
        contains = self._solid()
        kept = {}
        for mode in (True, "auto"):
            grid = carve(cameras, masks, self.LOW, self.HIGH, resolution=70,
                         outside_is_background=mode)
            centers = grid.centers(np.nonzero(grid.occupancy.reshape(-1))[0])
            spacing = float(np.asarray(grid.spacing).reshape(-1)[0])
            kept[mode] = contains(centers).sum() * spacing ** 3
        truth = self.LONG * self.WIDE * self.THICK
        # measured on this scene: the frame of the photos cuts the model down to 78 % of
        # the object, while a photo that only carves where it looks keeps 93 %
        self.assertGreater(kept["auto"], kept[True] * 1.15)
        self.assertGreater(kept["auto"] / truth, 0.85)


class TestPipeline(pycam.Test.PycamTestCase):

    def test_reconstruction_from_silhouettes(self):
        intrinsics = CameraIntrinsics.from_fov(220, 180, 50.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(18), distance=420.0,
                                    height=260.0, target_z=45.0)
        shape = synthetic.demo_object(height=90.0, base_radius=30.0)
        points = synthetic.sample_solid(shape, (-60.0, -60.0, 0.0), (60.0, 60.0, 120.0),
                                        resolution=70)
        masks = synthetic.render_masks(cameras, points)
        config = ReconstructionConfig(resolution=80, coarse_resolution=32, center_model=False)
        result = reconstruct_from_masks(cameras, masks, (-60.0, -60.0, 0.0),
                                        (60.0, 60.0, 120.0), config=config)
        mesh = result.mesh
        self.assertTrue(mesh.is_watertight())
        self.assertGreater(mesh.volume, 0)
        self.assertAlmostEqual(mesh.size[0], 60.0, delta=5.0)
        self.assertAlmostEqual(mesh.size[2], 90.0, delta=6.0)
        self.assertEqual(result.statistics["views"], 18)

    def test_the_target_size_is_applied(self):
        intrinsics = CameraIntrinsics.from_fov(200, 160, 50.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(12), distance=420.0,
                                    height=260.0, target_z=45.0)
        points = synthetic.sample_solid(synthetic.sphere(radius=30.0, center=(0.0, 0.0, 45.0)),
                                        (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=50)
        masks = synthetic.render_masks(cameras, points)
        config = ReconstructionConfig(resolution=60, coarse_resolution=30, object_size=25.0)
        result = reconstruct_from_masks(cameras, masks, (-60.0, -60.0, 0.0),
                                        (60.0, 60.0, 100.0), config=config)
        self.assertAlmostEqual(max(result.mesh.size[0], result.mesh.size[1]), 25.0, places=4)

    def test_a_too_small_search_volume_is_reported(self):
        intrinsics = CameraIntrinsics.from_fov(200, 160, 50.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(12), distance=420.0,
                                    height=260.0, target_z=45.0)
        points = synthetic.sample_solid(synthetic.sphere(radius=40.0, center=(0.0, 0.0, 45.0)),
                                        (-60.0, -60.0, 0.0), (60.0, 60.0, 100.0), resolution=50)
        masks = synthetic.render_masks(cameras, points)
        config = ReconstructionConfig(resolution=48, coarse_resolution=24)
        result = reconstruct_from_masks(cameras, masks, (-25.0, -25.0, 0.0), (25.0, 25.0, 90.0),
                                        config=config)
        self.assertTrue(any("search volume" in warning for warning in result.warnings))


@requires_numpy
class TestWholeScan(pycam.Test.PycamTestCase):
    """ a complete session on disk, including the problems of a real capture """

    DIAMETER = 60.0
    OBJECT_HEIGHT = 90.0
    AIM = OBJECT_HEIGHT / 2

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="pycam-photo3d-")

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def _write_session(self, count=16, object_height=None, spoil=()):
        """ store a set of photos and the description of the setup

        @param object_height: the height that is claimed for the search volume
        @param spoil: indices of photos that are replaced by a useless one
        """
        intrinsics = CameraIntrinsics.from_fov(200, 160, 55.0)
        angles = turntable_angles(count)
        cameras = turntable_cameras(intrinsics, angles, distance=320.0, height=180.0,
                                    target_z=self.AIM)
        shape = synthetic.demo_object(height=self.OBJECT_HEIGHT,
                                      base_radius=self.DIAMETER / 2)
        points = synthetic.sample_solid(shape, (-60.0, -60.0, 0.0), (60.0, 60.0, 120.0),
                                        resolution=70)
        photos, masks = synthetic.render_solid_photos(cameras, points)
        rig = TurntableRig(distance=320.0, height=180.0, object_diameter=80.0,
                           object_height=object_height or self.OBJECT_HEIGHT)
        session = CaptureSession(self.directory, rig=rig, field_of_view=55.0)
        for index, (photo, angle) in enumerate(zip(photos, angles)):
            if index in spoil:
                # a photo in which the object cannot be told from the background any more
                photo = np.full(photo.shape, 60, dtype=np.uint8)
            name = "shot_{:03d}.png".format(index)
            save_image(os.path.join(self.directory, name), photo)
            session.add_shot(name, angle)
        session.save()
        return session

    def test_a_scan_from_photos_on_disk(self):
        if not available_backends():
            self.skipTest("no image backend is available")
        session = self._write_session()
        config = ReconstructionConfig(resolution=70, coarse_resolution=28)
        result = reconstruct(session, config=config)
        self.assertAlmostEqual(result.mesh.size[0], self.DIAMETER, delta=8.0)
        self.assertAlmostEqual(result.mesh.size[2], self.OBJECT_HEIGHT, delta=10.0)
        self.assertEqual(result.statistics["used_photos"], 16)

    def test_a_single_useless_photo_is_ignored(self):
        if not available_backends():
            self.skipTest("no image backend is available")
        session = self._write_session(spoil=(5,))
        config = ReconstructionConfig(resolution=60, coarse_resolution=24)
        result = reconstruct(session, config=config)
        self.assertLess(result.statistics["used_photos"], 16)
        self.assertAlmostEqual(result.mesh.size[2], self.OBJECT_HEIGHT, delta=12.0)

    def test_an_overstated_object_height_is_corrected(self):
        if not available_backends():
            self.skipTest("no image backend is available")
        # the search volume is often chosen much bigger than the object, which used to move
        # the assumed aim of the camera - and with it the shape of the whole model
        session = self._write_session(object_height=self.OBJECT_HEIGHT * 1.6)
        config = ReconstructionConfig(resolution=60, coarse_resolution=24, auto_aim=False)
        without = reconstruct(session, config=config).mesh.size[2]
        config = ReconstructionConfig(resolution=60, coarse_resolution=24, auto_aim=True)
        with_estimate = reconstruct(session, config=config).mesh.size[2]
        self.assertLess(abs(with_estimate - self.OBJECT_HEIGHT),
                        abs(without - self.OBJECT_HEIGHT))

    def test_the_debug_directory_explains_the_result(self):
        if not available_backends():
            self.skipTest("no image backend is available")
        session = self._write_session(count=8)
        debug = os.path.join(self.directory, "debug")
        prepared = prepare_masks(session.image_paths, session.background_path,
                                 config=ReconstructionConfig(debug_directory=debug))
        self.assertEqual(len(prepared), 8)
        self.assertTrue(all(mask.any() for mask in prepared.masks))
        names = sorted(os.listdir(debug))
        self.assertEqual(len([name for name in names if name.startswith("overlay_")]), 8)
        self.assertEqual(len([name for name in names if name.startswith("mask_")]), 8)
        with open(os.path.join(debug, "report.txt")) as source:
            report = source.read()
        self.assertIn("separation method:", report)
        self.assertIn("shot_000.png", report)

    def test_a_textured_model_is_written_next_to_the_photos(self):
        if not available_backends():
            self.skipTest("no image backend is available")
        session = self._write_session(count=10)
        config = ReconstructionConfig(resolution=50, coarse_resolution=24, texture=True,
                                      texture_config=TextureConfig(size=64))
        result = reconstruct(session, config=config)
        self.assertTrue(result.has_texture)
        result.write_obj(os.path.join(self.directory, "model.obj"))
        for name in ("model.obj", "model.mtl", "model.png"):
            self.assertTrue(os.path.isfile(os.path.join(self.directory, name)), name)


@requires_numpy
class TestDarkObject(pycam.Test.PycamTestCase):
    """ a dark object in front of bright paper - the hardest case for the separation """

    def test_a_dark_object_can_still_be_reconstructed(self):
        """ the whole body of a dark object used to disappear as a shadow of itself """
        count = 16
        intrinsics = CameraIntrinsics.from_fov(240, 320, 50.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(count), distance=350.0,
                                    height=200.0, target_z=45.0)
        shape = synthetic.demo_object(height=90.0, base_radius=30.0)
        points = synthetic.sample_solid(shape, (-60.0, -60.0, 0.0), (60.0, 60.0, 120.0),
                                        resolution=60)
        truth = synthetic.render_masks(cameras, points)
        # a dark green body (73, 84, 66) on white paper: every channel is darkened by
        # roughly the same factor, which is what a shadow does as well
        photos = synthetic.render_photos(truth, object_color=(73, 84, 66),
                                         background_color=(232, 230, 226), noise=5)
        silhouette = SilhouetteConfig(method="chroma", refine_edges=False)
        masks = [extract_mask(photo, config=silhouette) for photo in photos]
        kept = np.mean([mask.sum() / real.sum() for mask, real in zip(masks, truth)])
        self.assertGreater(kept, 0.9, "the dark object was taken for a shadow")
        result = reconstruct_from_masks(cameras, masks, (-65.0, -65.0, 0.0),
                                        (65.0, 65.0, 130.0),
                                        config=ReconstructionConfig(resolution=90,
                                                                    texture=False))
        self.assertAlmostEqual(result.mesh.size[0], 60.0, delta=6.0)
        self.assertAlmostEqual(result.mesh.size[2], 90.0, delta=8.0)


class TestSession(pycam.Test.PycamTestCase):

    def setUp(self):
        self.directory = tempfile.mkdtemp(prefix="pycam-photo3d-")

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_save_and_load(self):
        session = CaptureSession(self.directory, rig=TurntableRig(distance=250.0, height=90.0),
                                 field_of_view=55.0)
        session.add_shot("shot_000.png", 0.0)
        session.add_shot("shot_001.png", 180.0)
        session.background = "background.png"
        session.save()
        loaded = load_session(self.directory)
        self.assertEqual(len(loaded), 2)
        self.assertEqual(loaded.angles, [0.0, 180.0])
        self.assertAlmostEqual(loaded.rig.distance, 250.0)
        self.assertAlmostEqual(loaded.field_of_view, 55.0)
        self.assertEqual(os.path.basename(loaded.background_path), "background.png")
        self.assertEqual(len(loaded.get_cameras(320, 240)), 2)

    def test_photos_are_rotated_according_to_their_exif_header(self):
        """ phones store the orientation in the EXIF header instead of rotating the pixels """
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("pillow is needed for writing a photo with an EXIF header")
        from pycam.Photogrammetry.images import load_image
        image = Image.fromarray(np.zeros((40, 80, 3), dtype=np.uint8))
        exif = image.getexif()
        # 6: the camera was held upright, the image has to be turned by 90 degrees
        exif[274] = 6
        filename = os.path.join(self.directory, "portrait.jpg")
        image.save(filename, exif=exif)
        self.assertEqual(load_image(filename).shape, (80, 40, 3))

    def test_import_of_a_photo_directory(self):
        if not available_backends():
            self.skipTest("no image backend (opencv or pillow) is available")
        image = np.zeros((20, 24, 3), dtype=np.uint8)
        for index in range(4):
            save_image(os.path.join(self.directory, "img_{}.png".format(index)), image)
        session = session_from_directory(self.directory)
        self.assertEqual(len(session), 4)
        self.assertEqual(session.angles, [0.0, 90.0, 180.0, 270.0])

    def test_reconstruction_of_stored_photos(self):
        if not available_backends():
            self.skipTest("no image backend (opencv or pillow) is available")
        intrinsics = CameraIntrinsics.from_fov(200, 160, 50.0)
        angles = turntable_angles(12)
        rig = TurntableRig(distance=420.0, height=260.0, target_z=45.0, object_diameter=120.0,
                           object_height=120.0)
        cameras = turntable_cameras(intrinsics, angles, distance=rig.distance,
                                    height=rig.height, target_z=rig.target_z)
        points = synthetic.sample_solid(synthetic.sphere(radius=30.0, center=(0.0, 0.0, 45.0)),
                                        *rig.bounds, resolution=50)
        masks = synthetic.render_masks(cameras, points)
        session = CaptureSession(self.directory, rig=rig, field_of_view=50.0)
        for index, (photo, angle) in enumerate(zip(synthetic.render_photos(masks), angles)):
            name = "shot_{:03d}.png".format(index)
            save_image(os.path.join(self.directory, name), photo)
            session.add_shot(name, angle)
        session.save()
        config = ReconstructionConfig(resolution=60, coarse_resolution=30, max_image_size=None,
                                      center_model=False)
        result = reconstruct(load_session(self.directory), config=config)
        self.assertTrue(result.mesh.is_watertight())
        self.assertAlmostEqual(result.mesh.size[0], 60.0, delta=6.0)
        # the sphere is only seen from the side, thus the hull is longer along the rotation axis
        self.assertGreater(result.mesh.size[2], 58.0)
        self.assertLess(result.mesh.size[2], 85.0)


@requires_numpy
class TestSurfaceRepair(pycam.Test.PycamTestCase):
    """ the carved volume may touch itself - the surface has to stay closed anyway """

    @staticmethod
    def _touching_blocks():
        field = np.zeros((6, 6, 6), dtype=np.float32)
        # two blocks that share one edge and nothing else
        field[1:3, 1:3, 1:4] = 1.0
        field[3:5, 3:5, 1:4] = 1.0
        return field

    def test_a_pinched_volume_is_closed_again(self):
        field = self._touching_blocks()
        self.assertFalse(extract_surface(field, iso=0.5, spacing=1.0).is_watertight())
        repaired, filled = close_pinches(field, iso=0.5)
        self.assertGreater(filled, 0)
        mesh = extract_surface(repaired, iso=0.5, spacing=1.0)
        self.assertTrue(mesh.is_watertight())
        self.assertGreater(mesh.volume, 0.0)

    def test_an_untouched_volume_is_left_alone(self):
        field = np.zeros((8, 8, 8), dtype=np.float32)
        field[2:6, 2:6, 2:6] = 1.0
        repaired, filled = close_pinches(field, iso=0.5)
        self.assertEqual(filled, 0)
        self.assertTrue(np.array_equal(repaired, field))


@requires_numpy
class TestPreview(pycam.Test.PycamTestCase):

    def test_rendering_a_mesh(self):
        field, spacing = _sphere_field(samples=24)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        image = preview.render_mesh(mesh, size=(80, 60))
        self.assertEqual(image.shape, (60, 80, 3))
        self.assertEqual(image.dtype, np.uint8)
        # the object has to be visible in front of the background
        self.assertGreater((image != np.array(preview.BACKGROUND_COLOR)).any(axis=2).mean(), 0.1)

    def test_a_textured_model_is_drawn_with_its_colors(self):
        # a model whose texture is a single, unmistakable color
        field, spacing = _sphere_field(samples=24)
        mesh = extract_surface(field, iso=0.0, origin=(-1.6, -1.6, -1.6), spacing=spacing)
        mapped = cylindrical_uv(mesh)
        mapped.texture = np.zeros((32, 32, 3), dtype=np.uint8)
        mapped.texture[:, :] = (20, 200, 60)
        image = preview.render_mesh(mapped, size=(80, 60))
        drawn = (image != np.array(preview.BACKGROUND_COLOR)).any(axis=2)
        self.assertGreater(drawn.mean(), 0.1)
        # the drawn pixels are shaded, but they keep the hue of the texture
        colors = image[drawn].astype(float)
        self.assertGreater(colors[:, 1].mean(), colors[:, 0].mean() * 2)
        self.assertGreater(colors[:, 1].mean(), colors[:, 2].mean() * 2)
        # without the texture the model is drawn in the default color
        plain = preview.render_mesh(mapped, textured=False, size=(80, 60))
        self.assertFalse(np.array_equal(plain, image))

    def test_rendering_an_empty_model(self):
        image = preview.render_points(np.zeros((0, 3)), size=(20, 20))
        self.assertEqual(image.shape, (20, 20, 3))


@requires_numpy
class TestPreviewNavigation(pycam.Test.PycamTestCase):
    """ the preview can be magnified and moved """

    def _cloud(self):
        return np.random.default_rng(5).normal(size=(3000, 3))

    def _drawn(self, image):
        background = np.asarray(preview.BACKGROUND_COLOR, dtype=int)
        return np.abs(image.astype(int) - background).sum(axis=2) > 20

    def test_the_model_can_be_magnified(self):
        """ two marks on the model move apart by exactly the zoom factor """
        marks = np.concatenate([np.full((400, 3), (-1.0, 0.0, 0.0)),
                                np.full((400, 3), (1.0, 0.0, 0.0))])
        marks = marks + np.random.default_rng(2).normal(scale=0.02, size=marks.shape)

        def spread(zoom):
            drawn = self._drawn(preview.render_points(marks, size=(160, 160), zoom=zoom,
                                                      azimuth=0.0, elevation=0.0))
            columns = np.nonzero(drawn.any(axis=0))[0]
            return columns.max() - columns.min()

        far, close = spread(0.25), spread(0.5)
        self.assertAlmostEqual(close / far, 2.0, delta=0.15)

    def test_the_model_can_be_moved(self):
        points = self._cloud()
        moved = self._drawn(preview.render_points(points, size=(120, 120), shift=(0.25, 0.0)))
        self.assertGreater(moved[:, 60:].mean(), 5 * moved[:, :60].mean())
        lifted = self._drawn(preview.render_points(points, size=(120, 120), shift=(0.0, 0.25)))
        # the first row of an image is its top
        self.assertGreater(lifted[:60].mean(), 5 * lifted[60:].mean())

    def test_nothing_is_smeared_against_the_edge(self):
        """ what is moved out of the picture disappears instead of piling up at its edge """
        points = self._cloud()
        beside = self._drawn(preview.render_points(points, size=(120, 120), shift=(2.0, 0.0)))
        self.assertFalse(beside.any())
        half = self._drawn(preview.render_points(points, size=(120, 120), shift=(0.5, 0.0)))
        # half of the model has left the picture on the right, so the left side is empty -
        # and nothing of it reappears there
        self.assertGreater(half[:, 90:].mean(), 0.5)
        self.assertFalse(half[:, :40].any())


class TestDifficultPhotos(pycam.Test.PycamTestCase):
    """ the situations that make a silhouette of a real photo hard to find """

    WIDTH = 240
    HEIGHT = 180

    def _scene(self, with_object=True, exposure=1.0, seed=0):
        generator = np.random.default_rng(seed)
        rows, columns = np.mgrid[0:self.HEIGHT, 0:self.WIDTH]
        # a sheet of paper that is lit from one side
        paper = 190 - 50 * (columns / self.WIDTH) - 20 * (rows / self.HEIGHT)
        image = np.dstack([paper, paper * 0.99, paper * 0.95])
        expected = np.zeros((self.HEIGHT, self.WIDTH), dtype=bool)
        if with_object:
            center = (self.HEIGHT * 0.55, self.WIDTH * 0.5)
            expected = ((((rows - center[0]) / (self.HEIGHT * 0.3)) ** 2
                         + ((columns - center[1]) / (self.WIDTH * 0.12)) ** 2) <= 1.0)
            image[expected] = np.array((120.0, 95.0, 70.0))
            # the shadow that the object casts onto the paper next to it
            shadow = ((((rows - center[0] - 35) / (self.HEIGHT * 0.14)) ** 2
                       + ((columns - center[1] - 40) / (self.WIDTH * 0.2)) ** 2) <= 1.0)
            image[shadow & ~expected] *= 0.6
        # an overexposed area in the corner, which covers more pixels than the object
        glare = ((((rows - self.HEIGHT * 0.12) / (self.HEIGHT * 0.32)) ** 2
                  + ((columns - self.WIDTH * 0.1) / (self.WIDTH * 0.25)) ** 2) <= 1.0)
        image[glare] = np.minimum(image[glare] * 1.35 + 40, 255)
        image = image * exposure + generator.normal(0.0, 2.0, image.shape)
        return np.clip(image, 0, 255).astype(np.uint8), expected

    @staticmethod
    def _agreement(mask, expected):
        union = float((mask | expected).sum())
        return float((mask & expected).sum()) / union if union else 0.0

    def test_the_shadow_is_not_part_of_the_object(self):
        photo, expected = self._scene()
        reference, _ = self._scene(with_object=False, seed=1)
        without = extract_mask(photo, background=reference,
                               config=SilhouetteConfig(method="background",
                                                       shadow_tolerance=0.0))
        with_removal = extract_mask(photo, background=reference,
                                    config=SilhouetteConfig(method="background"))
        self.assertGreater(self._agreement(with_removal, expected), 0.9)
        self.assertGreater(self._agreement(with_removal, expected),
                           self._agreement(without, expected) + 0.1)

    def test_shadow_pixels_keep_the_color_of_the_background(self):
        background = np.full((4, 4, 3), 200, dtype=np.uint8)
        image = np.full((4, 4, 3), 200, dtype=np.uint8)
        image[1] = (120, 120, 120)  # a shadow: every channel is darkened equally
        image[2] = (120, 200, 200)  # a red-ish object: only one channel changes
        found = shadow_pixels(image, background)
        self.assertTrue(found[1].all())
        self.assertFalse(found[2].any())

    def test_a_dark_object_is_not_mistaken_for_its_own_shadow(self):
        """ a dark object darkens all three channels - exactly like a shadow does

        This is what reduced the scan of a dark green fan to its bright center: the
        whole body of the object was removed as a shadow of itself.
        """
        rng = np.random.default_rng(7)
        paper = (232, 230, 226)
        for color in ((73, 84, 66), (40, 40, 42), (120, 118, 110)):
            photo = np.full((240, 240, 3), paper, dtype=np.float32)
            photo[80:200, 70:150] = color
            photo += rng.normal(0, 2.0, photo.shape)
            photo = np.clip(photo, 0, 255).astype(np.uint8)
            expected = np.zeros((240, 240), dtype=bool)
            expected[80:200, 70:150] = True
            mask = extract_mask(photo, config=SilhouetteConfig(method="chroma",
                                                               refine_edges=False))
            self.assertGreater(self._agreement(mask, expected), 0.95,
                               "the object {} was lost".format(color))

    def test_the_shadow_beside_a_dark_object_is_still_removed(self):
        rng = np.random.default_rng(11)
        photo = np.full((240, 240, 3), (232, 230, 226), dtype=np.float32)
        # the shadow falls beside the object: the paper, darkened by the same factor
        photo[80:200, 150:200] *= 0.62
        photo[80:200, 70:150] = (73, 84, 66)
        photo += rng.normal(0, 2.0, photo.shape)
        photo = np.clip(photo, 0, 255).astype(np.uint8)
        mask = extract_mask(photo, config=SilhouetteConfig(method="chroma",
                                                           refine_edges=False))
        shadow = np.zeros((240, 240), dtype=bool)
        shadow[80:200, 150:200] = True
        object_area = np.zeros((240, 240), dtype=bool)
        object_area[80:200, 70:150] = True
        self.assertGreater((mask & object_area).sum() / object_area.sum(), 0.95)
        self.assertLess((mask & shadow).sum() / shadow.sum(), 0.1)

    def test_a_measured_height_removes_the_cap_a_high_camera_leaves(self):
        """ photos from one height cannot cut the top off - a ruler can """
        radius, height, distance = 20.0, 70.0, 400.0

        def contains(points):
            return ((points[:, 0] ** 2 + points[:, 1] ** 2 < radius ** 2)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-radius, -radius, 0.0),
                                        (radius, radius, height), resolution=120)
        intrinsics = CameraIntrinsics.from_fov(480, 640, 55.0)
        angle = 25.0
        cameras = turntable_cameras(intrinsics, np.linspace(0, 360, 16, endpoint=False),
                                    distance, height / 2 + distance * math.tan(
                                        math.radians(angle)), target_z=height / 2)
        masks = synthetic.render_masks(cameras, points, grow=0)

        def scan(stated):
            result = reconstruct_from_masks(
                cameras, masks, (-35.0, -35.0, 0.0), (35.0, 35.0, 110.0),
                config=ReconstructionConfig(resolution=120, max_missing_views=0,
                                            true_height=stated))
            return float(result.mesh.size[2])

        tall = scan(None)
        trimmed = scan(height)
        # the cap is about radius * tan(angle) - the formula has to agree with the scan
        self.assertAlmostEqual(tall - height, height_overshoot(angle, radius), delta=2.5)
        self.assertAlmostEqual(trimmed, height, delta=1.5)

    def test_the_overshoot_formula_grows_with_the_angle(self):
        self.assertEqual(height_overshoot(0.0, 20.0), 0.0)
        self.assertAlmostEqual(height_overshoot(45.0, 20.0), 20.0, places=6)
        self.assertGreater(height_overshoot(30.0, 20.0), height_overshoot(20.0, 20.0))

    def _glue_stick_views(self, count=24):
        radius, height = 10.0, 80.0

        def contains(points):
            return ((points[:, 0] ** 2 + points[:, 1] ** 2 < radius ** 2)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-radius, -radius, 0.0),
                                        (radius, radius, height), resolution=80)
        intrinsics = CameraIntrinsics.from_fov(480, 640, 60.0)
        cameras = turntable_cameras(intrinsics,
                                    np.linspace(0.0, 360.0, count, endpoint=False),
                                    280.0, 160.0, target_z=40.0)
        return cameras, synthetic.render_masks(cameras, points)

    @staticmethod
    def _shifted(mask, dx, dy):
        out = np.zeros_like(mask)
        rows, columns = np.nonzero(mask)
        rows, columns = rows + dy, columns + dx
        keep = ((rows >= 0) & (rows < mask.shape[0])
                & (columns >= 0) & (columns < mask.shape[1]))
        out[rows[keep], columns[keep]] = True
        return out

    def test_a_few_nudged_photos_no_longer_eat_the_model(self):
        """ a strict intersection loses against a single wrong photo """
        cameras, masks = self._glue_stick_views()
        nudged = list(masks)
        for index, (dx, dy) in zip((3, 11, 18), ((14, 0), (-11, 4), (9, -6))):
            nudged[index] = self._shifted(masks[index], dx, dy)

        def scan(tolerance, align=False):
            result = reconstruct_from_masks(
                cameras, nudged, (-30.0, -30.0, 0.0), (30.0, 30.0, 100.0),
                config=ReconstructionConfig(resolution=80, max_missing_views=tolerance,
                                            align_photos=align))
            return result.mesh.size

        strict = scan(0)
        forgiving = scan("auto")
        self.assertLess(strict[0], 18.0, "the scene is not hard enough for this test")
        self.assertGreater(forgiving[0], 20.0, "the nudged photos still eat the object")
        self.assertLess(forgiving[0], 26.0, "the model grew beyond the object")
        # putting the photos back onto the turntable repairs even a strict intersection
        aligned = scan(0, align=True)
        self.assertGreater(aligned[0], 20.0, "the alignment did not repair the series")

    def test_the_tolerance_follows_the_number_of_photos(self):
        self.assertEqual(vote_tolerance(24), 3)
        self.assertEqual(vote_tolerance(16), 2)
        self.assertEqual(vote_tolerance(8), 1)
        self.assertEqual(vote_tolerance(6), 0)
        # a number that is given stays as it is, but never removes every photo
        self.assertEqual(vote_tolerance(24, 5), 5)
        self.assertEqual(vote_tolerance(4, 9), 3)

    def test_a_tolerance_hardly_changes_a_clean_series(self):
        cameras, masks = self._glue_stick_views()

        def scan(tolerance):
            result = reconstruct_from_masks(
                cameras, masks, (-30.0, -30.0, 0.0), (30.0, 30.0, 100.0),
                config=ReconstructionConfig(resolution=80, max_missing_views=tolerance,
                                            align_photos=False))
            return result.mesh.size

        strict = scan(0)
        forgiving = scan("auto")
        for before, after in zip(strict, forgiving):
            self.assertLess(abs(after - before), 1.5)

    def test_an_object_that_moves_between_the_photos_is_reported(self):
        _cameras, masks = self._glue_stick_views()
        still = pipeline.series_wobble(masks)
        self.assertLess(max(still), 0.02)
        generator = np.random.default_rng(7)
        moved = [self._shifted(mask, int(round(a)), int(round(b)))
                 for mask, a, b in zip(masks, generator.normal(0, 4, len(masks)),
                                       generator.normal(0, 18, len(masks)))]
        vertical, sideways = pipeline.series_wobble(moved)
        self.assertGreater(vertical, 0.05)
        self.assertGreater(vertical, sideways)

    def test_an_object_of_two_very_different_parts_is_found_whole(self):
        """ a white bottle with a loud label: one threshold only keeps the label """
        rng = np.random.default_rng(12)
        height, width = 440, 330
        scene = np.zeros((height, width, 3), dtype=np.float32)
        scene[:] = (38, 34, 32)                      # a dark cluttered desk
        scene[20:60, 30:150] = (96, 70, 48)
        scene[60:95, 160:300] = (58, 72, 96)
        scene[118:] = (228, 226, 222)                # a sheet of white paper
        photo = scene.copy()
        photo[70:330, 110:220] = (242, 240, 235)     # the white body of the bottle
        photo[150:300, 110:180] = (244, 124, 38)     # a loud orange label
        photo[150:300, 180:220] = (236, 214, 70)     # and a yellow one
        truth = np.zeros((height, width), dtype=bool)
        truth[70:330, 110:220] = True
        reference = np.clip(scene + rng.normal(0, 2.5, scene.shape), 0, 255).astype(np.uint8)
        photo = np.clip(photo + rng.normal(0, 2.5, photo.shape), 0, 255).astype(np.uint8)

        def found(grow):
            mask = extract_mask(photo, background=reference,
                                config=SilhouetteConfig(method="background",
                                                        refine_edges=False,
                                                        grow_faint_parts=grow))
            return ((mask & truth).sum() / truth.sum(),
                    (mask & ~truth).sum() / (~truth).sum())

        before, _leaked = found(False)
        after, leaked = found(True)
        self.assertLess(before, 0.7, "the scene is not hard enough for this test")
        self.assertGreater(after, 0.95, "the quiet parts of the object were not found")
        self.assertLess(leaked, 0.05, "the growth ran into the background")

    def test_a_scan_of_a_white_bottle_with_a_loud_label_keeps_its_height(self):
        """ the whole way: photos of a white bottle whose label is far easier to see """
        height, radius = 100.0, 30.0
        paper = (224, 222, 218)

        def paint(points):
            colors = np.full(points.shape, (246, 244, 240), dtype=float)
            colors[(points[:, 2] > 30.0) & (points[:, 2] < 75.0)] = (244, 124, 38)
            return colors

        def contains(points):
            return ((points[:, 0] ** 2 + points[:, 1] ** 2 < radius ** 2)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-radius, -radius, 0.0),
                                        (radius, radius, height), resolution=90)
        intrinsics = CameraIntrinsics.from_fov(360, 480, 50.0)
        cameras = turntable_cameras(intrinsics, np.linspace(0.0, 360.0, 12, endpoint=False),
                                    350.0, 200.0, target_z=height / 2)
        photos, _truth = synthetic.render_solid_photos(cameras, points, color_function=paint,
                                                       background_color=paper, noise=2.0)
        empty = np.full_like(photos[0], paper)
        empty = np.clip(empty.astype(float)
                        + np.random.default_rng(5).normal(0, 2.0, empty.shape),
                        0, 255).astype(np.uint8)

        def scan(grow):
            shape = SilhouetteConfig(method="background", refine_edges=False,
                                     grow_faint_parts=grow)
            masks = [extract_mask(photo, background=empty, config=shape)
                     for photo in photos]
            result = reconstruct_from_masks(cameras, masks, (-45.0, -45.0, 0.0),
                                            (45.0, 45.0, 130.0),
                                            config=ReconstructionConfig(resolution=80))
            return result.mesh.size

        before = scan(False)
        after = scan(True)
        # only the label is easy to see, and a model of the label alone is far too short
        self.assertLess(before[2], 70.0, "the scene is not hard enough for this test")
        self.assertGreater(after[2], 90.0, "the white body of the bottle was lost")
        self.assertLess(after[2], 115.0, "the model grew beyond the object")

    def test_the_growth_stops_at_the_noise_of_the_background(self):
        distance = np.zeros((60, 60), dtype=np.float32)
        distance[20:40, 20:40] = 90.0          # the object
        distance += np.random.default_rng(3).uniform(0, 2.0, distance.shape)
        strong = distance > 40.0
        grown = grow_into_faint_parts(distance, strong)
        self.assertEqual(grown.sum(), strong.sum())

    def test_a_growth_that_runs_away_is_dropped(self):
        distance = np.full((60, 60), 30.0, dtype=np.float32)
        distance[25:35, 25:35] = 200.0
        strong = distance > 100.0
        grown = grow_into_faint_parts(distance, strong, limit=4.0)
        # the whole picture would be swallowed, so the clear part is kept instead
        self.assertEqual(grown.sum(), strong.sum())

    def test_a_bright_corner_does_not_win_against_the_object(self):
        photo, expected = self._scene()
        centered = extract_mask(photo, config=SilhouetteConfig(method="chroma"))
        biggest = extract_mask(photo, config=SilhouetteConfig(method="chroma",
                                                              prefer_center=False))
        self.assertGreater(self._agreement(centered, expected), 0.9)
        self.assertLess(self._agreement(biggest, expected), 0.5)

    def test_a_changed_exposure_does_not_swallow_the_photo(self):
        photo, expected = self._scene(exposure=1.12)
        reference, _ = self._scene(with_object=False, exposure=1.0, seed=1)
        config = SilhouetteConfig(method="background", threshold=12.0)
        self.assertGreater(self._agreement(extract_mask(photo, background=reference,
                                                        config=config), expected), 0.9)
        # without the correction the whole photo differs from the reference by more than the
        # threshold, so everything would be taken for the object
        config = SilhouetteConfig(method="background", threshold=12.0, match_exposure=False)
        uncorrected = extract_mask(photo, background=reference, config=config)
        self.assertGreater(uncorrected.mean(), 0.5)

    def test_the_method_is_chosen_automatically(self):
        photo, _ = self._scene()
        reference, _ = self._scene(with_object=False, seed=1)
        method, scores = choose_method([photo], background=reference)
        self.assertEqual(method, "background")
        self.assertGreater(scores["background"], scores["threshold"])

    def test_a_plausible_silhouette_is_rated_higher(self):
        photo, expected = self._scene()
        noise = np.zeros((self.HEIGHT, self.WIDTH), dtype=bool)
        noise[::7, ::5] = True
        self.assertGreater(score_mask(expected), 0.5)
        self.assertLess(score_mask(noise), score_mask(expected))
        self.assertEqual(score_mask(np.zeros_like(expected)), 0.0)

    def test_the_region_in_the_middle_is_kept(self):
        mask = np.zeros((100, 100), dtype=bool)
        mask[35:65, 35:65] = True        # the object in the middle
        mask[0:30, 0:40] = True          # a bigger distraction in the corner
        selected = select_object_component(mask)
        self.assertTrue(selected[50, 50])
        self.assertFalse(selected[10, 10])
        biggest = select_object_component(mask, prefer_center=False)
        self.assertTrue(biggest[10, 10])


@requires_numpy
class TestTexturing(pycam.Test.PycamTestCase):
    """ the UV mapping and the texture that is painted onto it """

    RADIUS = 30.0
    HEIGHT = 90.0

    def _scan(self, count=16, width=240, height=180):
        intrinsics = CameraIntrinsics.from_fov(width, height, 60.0)
        cameras = turntable_cameras(intrinsics, turntable_angles(count), distance=300.0,
                                    height=130.0, target_z=self.HEIGHT / 2)
        photos, masks = synthetic.render_textured_photos(cameras, self.RADIUS, self.HEIGHT)
        result = reconstruct_from_masks(cameras, masks, (-40.0, -40.0, 0.0),
                                        (40.0, 40.0, 100.0),
                                        config=ReconstructionConfig(resolution=70,
                                                                    center_model=False))
        return cameras, photos, masks, result

    @staticmethod
    def _uv_area(mapped, face=0):
        """ the area that one triangle occupies in the texture """
        uv = mapped.uv[mapped.faces[face]]
        first, second = uv[1] - uv[0], uv[2] - uv[0]
        return abs(float(first[0] * second[1] - first[1] * second[0])) / 2.0

    def test_the_side_wall_is_wrapped_around_the_axis(self):
        # an upright triangle: its surface points sideways, so it stays on the cylinder
        mesh = Mesh([(10.0, 0.0, 0.0), (0.0, 10.0, 0.0), (5.0, 5.0, 10.0)], [(0, 1, 2)])
        mapped = cylindrical_uv(mesh)
        self.assertEqual(len(mapped.uv), len(mapped.vertices))
        self.assertTrue((mapped.uv[:, 1] >= 0).all() and (mapped.uv[:, 1] <= 1).all())
        # the height of a vertex decides its vertical texture coordinate
        lowest = np.argmin(mapped.vertices[:, 2])
        self.assertAlmostEqual(float(mapped.uv[lowest, 1]), 0.0)

    def test_the_lid_is_not_smeared_across_the_texture(self):
        # a triangle lying flat: every corner has the same height, so a cylinder alone
        # would squeeze it into a line and it would receive no pixels at all
        mesh = Mesh([(10.0, 0.0, 10.0), (-5.0, 9.0, 10.0), (-5.0, -9.0, 10.0)], [(0, 1, 2)])
        self.assertAlmostEqual(self._uv_area(cylindrical_uv(mesh, cap_angle=0.0)), 0.0)
        mapped = cylindrical_uv(mesh)
        self.assertGreater(self._uv_area(mapped), 0.05)
        self.assertTrue((mapped.uv >= 0).all() and (mapped.uv <= 1).all())

    def test_every_part_of_the_surface_gets_a_similar_share(self):
        _, _, _, result = self._scan(count=12)
        mapped = cylindrical_uv(result.mesh)
        corners = mapped.vertices[mapped.faces]
        space = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0],
                                        corners[:, 2] - corners[:, 0]), axis=1) / 2.0
        usable = space > 1e-12
        density = np.array([self._uv_area(mapped, index) for index in range(len(space))])
        density[usable] /= space[usable]
        share = density[usable] / np.median(density[usable])
        # with the lid on the cylinder a tenth of the triangles used to get almost nothing
        self.assertLess(float((share < 0.1).mean()), 0.01)

    def test_the_seam_does_not_stretch_across_the_texture(self):
        _, _, _, result = self._scan(count=12)
        mapped = cylindrical_uv(result.mesh)
        corners = mapped.uv[mapped.faces][:, :, 0]
        widths = corners.max(axis=1) - corners.min(axis=1)
        # without the split at the seam some triangles would span the whole texture
        self.assertLess(float(widths.max()), 0.5)
        self.assertGreater(len(mapped.vertices), len(result.mesh.vertices))
        self.assertTrue(mapped.is_watertight())

    def test_the_texture_shows_the_photographed_colors(self):
        cameras, photos, masks, result = self._scan()
        mesh = texture_mesh(result.mesh, cameras, photos, masks=masks, grid=result.grid,
                            config=TextureConfig(size=256))
        self.assertTrue(mesh.has_texture)
        size = mesh.texture.shape[0]
        columns = np.clip((np.mod(mesh.uv[:, 0], 1.0) * (size - 1)).round().astype(int),
                          0, size - 1)
        rows = np.clip((mesh.uv[:, 1] * (size - 1)).round().astype(int), 0, size - 1)
        sampled = mesh.texture[rows, columns].astype(float)
        expected = synthetic.cylinder_surface_color(mesh.vertices, self.HEIGHT)
        # the lid is stretched by a cylindrical projection - judge the side wall
        side = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1]) > 0.8 * self.RADIUS
        side &= (mesh.vertices[:, 2] > 10.0) & (mesh.vertices[:, 2] < self.HEIGHT - 10.0)
        self.assertGreater(int(side.sum()), 100)
        error = np.abs(sampled[side] - expected[side]).mean()
        self.assertLess(error, 12.0)

    def test_the_photos_are_balanced_before_they_are_mixed(self):
        cameras, photos, masks, result = self._scan(count=12)
        # a camera that keeps readjusting its exposure between the photos
        drifted = [np.clip(np.asarray(photo, dtype=float) * (1.0 + 0.12 * np.sin(index * 0.9)),
                           0, 255).astype(np.uint8)
                   for index, photo in enumerate(photos)]
        gains = exposure_gains(drifted)
        self.assertEqual(gains.shape, (len(drifted), 3))
        # the measured factors undo the drift of the camera
        corrected = [np.median(np.asarray(photo, dtype=float)[:4]) * gain[0]
                     for photo, gain in zip(drifted, gains)]
        self.assertLess(float(np.std(corrected) / np.mean(corrected)), 0.02)
        errors = {}
        for balance in (False, True):
            mesh = texture_mesh(result.mesh, cameras, drifted, masks=masks, grid=result.grid,
                                config=TextureConfig(size=192, balance_exposure=balance))
            size = mesh.texture.shape[0]
            columns = np.clip((np.mod(mesh.uv[:, 0], 1.0) * (size - 1)).round().astype(int),
                              0, size - 1)
            rows = np.clip((mesh.uv[:, 1] * (size - 1)).round().astype(int), 0, size - 1)
            sampled = mesh.texture[rows, columns].astype(float)
            expected = synthetic.cylinder_surface_color(mesh.vertices, self.HEIGHT)
            side = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1]) > 0.8 * self.RADIUS
            side &= ((mesh.vertices[:, 2] > 10.0)
                     & (mesh.vertices[:, 2] < self.HEIGHT - 10.0))
            errors[balance] = float(np.abs(sampled[side] - expected[side]).mean())
        self.assertLess(errors[True], errors[False] * 0.75)

    def test_a_texture_needs_texture_coordinates(self):
        _, photos, masks, result = self._scan(count=12)
        self.assertRaises(ValueError, bake_texture, result.mesh, [], [])

    def test_the_model_keeps_its_texture_while_it_is_moved(self):
        cameras, photos, masks, result = self._scan(count=12)
        mesh = texture_mesh(result.mesh, cameras, photos, masks=masks, grid=result.grid,
                            config=TextureConfig(size=64))
        moved = mesh.translated((5.0, 0.0, 0.0)).scaled(2.0).centered_on_origin()
        self.assertTrue(moved.has_texture)
        self.assertEqual(len(moved.uv), len(moved.vertices))
        self.assertTrue(np.allclose(moved.uv, mesh.uv))

    def test_writing_an_obj_file_with_its_texture(self):
        cameras, photos, masks, result = self._scan(count=12)
        mesh = texture_mesh(result.mesh, cameras, photos, masks=masks, grid=result.grid,
                            config=TextureConfig(size=64))
        directory = tempfile.mkdtemp()
        try:
            name = mesh.write_obj(os.path.join(directory, "scan.obj"))
            self.assertTrue(os.path.isfile(os.path.join(directory, "scan.mtl")))
            self.assertTrue(os.path.isfile(os.path.join(directory, "scan.png")))
            with open(name) as source:
                content = source.read()
            self.assertIn("mtllib scan.mtl", content)
            self.assertEqual(content.count("\nvt "), len(mesh.vertices))
            # every corner of a triangle refers to its own texture coordinate
            faces = [line for line in content.splitlines() if line.startswith("f ")]
            self.assertEqual(len(faces), len(mesh.faces))
            self.assertIsNotNone(re.match(r"^f (\d+)/\1 (\d+)/\2 (\d+)/\3$", faces[0]))
            with open(os.path.join(directory, "scan.mtl")) as source:
                self.assertIn("map_Kd scan.png", source.read())
        finally:
            shutil.rmtree(directory)


if __name__ == "__main__":
    pycam.Test.main()


class TestPrintability(pycam.Test.PycamTestCase):
    """ the questions a print shop asks before it starts """

    def _grid(self, occupancy, spacing=0.5):
        from pycam.Photogrammetry.carving import VoxelGrid
        return VoxelGrid((0.0, 0.0, 0.0), spacing, occupancy)

    def _block(self, size=(40, 40, 40)):
        return self._grid(np.ones(size, dtype=bool))

    def _plate(self, layers=2):
        occupancy = np.zeros((40, 40, 40), dtype=bool)
        occupancy[:, :, 18:18 + layers] = True
        return self._grid(occupancy)

    def _mesh_of(self, grid):
        from pycam.Photogrammetry.surfacenets import extract_surface
        padded = grid.padded(2)
        return extract_surface(padded.as_field(), iso=0.5,
                               origin=padded.origin + 0.5 * padded.spacing,
                               spacing=padded.spacing)

    def test_a_solid_block_is_thick_enough(self):
        self.assertEqual(thin_share(self._block(), 1.0), 0.0)

    def test_a_thin_plate_is_reported_as_thin(self):
        # 1.0 mm of material measured against a wall of 1.5 mm
        self.assertGreater(thin_share(self._plate(2), 1.5), 0.9)

    def test_a_plate_that_is_thick_enough_passes(self):
        self.assertEqual(thin_share(self._plate(6), 1.0), 0.0)

    def test_the_same_without_scipy(self):
        from pycam.Photogrammetry import printability
        original = printability._get_ndimage
        printability._get_ndimage = lambda: None
        try:
            self.assertEqual(thin_share(self._block(), 1.0), 0.0)
            self.assertGreater(thin_share(self._plate(2), 1.5), 0.9)
        finally:
            printability._get_ndimage = original

    def test_a_carved_block_is_ready_to_print(self):
        report = PrintReport(self._mesh_of(self._block()), grid=self._block(), wall=1.0)
        self.assertTrue(report.watertight)
        self.assertTrue(report.outward)
        self.assertEqual(report.shells, 1)
        self.assertTrue(report.printable, report.problems())

    def test_a_model_that_is_inside_out_is_turned_around(self):
        mesh = self._mesh_of(self._block()).flipped()
        self.assertFalse(PrintReport(mesh).printable)
        fixed, actions = make_printable(mesh)
        self.assertTrue(actions)
        self.assertTrue(PrintReport(fixed).printable)

    def test_loose_pieces_are_counted_and_removed(self):
        occupancy = np.zeros((40, 40, 40), dtype=bool)
        occupancy[4:16, 4:16, 4:16] = True
        occupancy[26:34, 26:34, 26:34] = True
        mesh = self._mesh_of(self._grid(occupancy))
        self.assertEqual(count_shells(mesh), 2)
        self.assertFalse(PrintReport(mesh).printable)
        fixed, actions = make_printable(mesh)
        self.assertEqual(count_shells(fixed), 1)
        self.assertIn("loose", " ".join(actions))

    def test_a_model_that_is_too_big_for_the_printer(self):
        mesh = self._mesh_of(self._block())
        self.assertTrue(PrintReport(mesh, bed=(220.0, 220.0, 250.0)).printable)
        small = PrintReport(mesh, bed=(10.0, 10.0, 10.0))
        self.assertFalse(small.printable)
        self.assertIn("bigger than the printer", " ".join(small.problems()))


class TestChoosingTheMethod(pycam.Test.PycamTestCase):
    """ which way of separating the object from its background is picked """

    @staticmethod
    def _desk(width=400, height=500):
        """ a grey table with a few colored things lying on it """
        photo = np.full((height, width, 3), 212, dtype=np.uint8)
        photo[:, :, 2] = 219
        photo[40:110, 30:90] = (150, 60, 70)
        photo[300:340, 330:380] = (90, 140, 95)
        return photo

    def test_a_mask_that_runs_along_the_whole_frame_is_not_an_object(self):
        """ it used to win against a small object and nothing could be built from it """
        half = np.zeros((500, 400), dtype=bool)
        half[:250, :] = True
        small = np.zeros((500, 400), dtype=bool)
        small[300:440, 180:230] = True
        self.assertGreater(score_mask(small), score_mask(half))

    def test_a_reference_photo_wins_even_when_the_object_is_small(self):
        """ a glue stick covers half a percent of the photo, which rates badly """
        reference = self._desk()
        photos = []
        for offset in (0, 3, -2, 1):
            photo = self._desk()
            photo[250:470, 190 + offset: 248 + offset] = (243, 241, 233)
            photos.append(photo)
        best, scores = choose_method(
            photos, background=reference,
            config=SilhouetteConfig(method="auto"))
        self.assertEqual(best, "background")
        self.assertGreater(len(scores), 1)

    def test_a_reference_photo_that_finds_nothing_does_not_win(self):
        """ an object of the color of the turntable has to be found another way """
        reference = self._desk()
        photos = [self._desk() for _ in range(4)]
        best, _scores = choose_method(
            photos, background=reference,
            config=SilhouetteConfig(method="auto"))
        self.assertNotEqual(best, "background")


class TestTurntableAlignment(pycam.Test.PycamTestCase):
    """ putting the photos of a hand-held scan back onto a turntable """

    def setUp(self):
        radius, height = 10.0, 80.0

        def contains(points):
            return ((points[:, 0] ** 2 + points[:, 1] ** 2 < radius ** 2)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-radius, -radius, 0.0),
                                        (radius, radius, height), resolution=90)
        self.angles = np.linspace(0.0, 360.0, 24, endpoint=False)
        self.cameras = turntable_cameras(CameraIntrinsics.from_fov(480, 640, 60.0),
                                         self.angles, 280.0, 160.0, target_z=40.0)
        self.masks = synthetic.render_masks(self.cameras, points, grow=0)
        self.low, self.high = (-30.0, -30.0, 0.0), (30.0, 30.0, 100.0)

    def _shaky(self, seed=7, sideways=4.0, updown=18.0):
        generator = np.random.default_rng(seed)
        return [alignment.shifted(mask, (round(a), round(b)))
                for mask, a, b in zip(self.masks,
                                      generator.normal(0, sideways, len(self.masks)),
                                      generator.normal(0, updown, len(self.masks)))]

    def _scan(self, masks, align=True):
        result = reconstruct_from_masks(self.cameras, masks, self.low, self.high,
                                        config=ReconstructionConfig(resolution=100,
                                                                    align_photos=align))
        return np.asarray(result.mesh.size, dtype=float)

    def test_a_steady_series_is_left_alone(self):
        shifts = alignment.shifts_for(self.masks, self.angles)
        self.assertLess(np.abs(shifts).max(), 1.5)

    def test_the_angle_of_every_camera_is_recovered(self):
        """ the camera stands opposite to the turn, which is what the sine wave needs """
        found = alignment.turntable_azimuths(self.cameras)
        difference = (found + self.angles + 180.0) % 360.0 - 180.0
        self.assertLess(np.abs(difference).max(), 1e-6)

    def test_a_wandering_phone_is_put_back(self):
        shaky = self._shaky()
        before = self._scan(shaky, align=False)
        after = self._scan(shaky, align=True)
        self.assertLess(before[2], 70.0, "the scene is not hard enough for this test")
        self.assertGreater(after[2], 78.0, "the series was not put back")
        self.assertLess(after[2], 90.0, "the model grew beyond the object")

    def test_a_steady_series_comes_out_the_same_either_way(self):
        plain = self._scan(self.masks, align=False)
        aligned = self._scan(self.masks, align=True)
        for before, after in zip(plain, aligned):
            self.assertAlmostEqual(before, after, delta=0.5)

    def test_photos_that_are_not_a_turn_are_left_alone(self):
        """ the correction is only kept when it explains the photos better """
        generator = np.random.default_rng(3)
        nonsense = []
        for mask in self.masks:
            blob = np.zeros_like(mask)
            row = generator.integers(100, 400)
            column = generator.integers(100, 300)
            blob[row:row + 60, column:column + 60] = True
            nonsense.append(blob)
        warnings = []
        kept, moved = pipeline.align_to_turntable(self.cameras, nonsense, self.low,
                                                  self.high, warnings)
        self.assertIs(kept[0], nonsense[0])
        self.assertEqual(moved, 0.0)


class TestMeasuredTolerance(pycam.Test.PycamTestCase):
    """ the carving decides for itself how many photos may disagree """

    def setUp(self):
        radius, height = 10.0, 80.0

        def contains(points):
            return ((points[:, 0] ** 2 + points[:, 1] ** 2 < radius ** 2)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-radius, -radius, 0.0),
                                        (radius, radius, height), resolution=90)
        self.cameras = turntable_cameras(CameraIntrinsics.from_fov(480, 640, 60.0),
                                         np.linspace(0.0, 360.0, 24, endpoint=False),
                                         280.0, 160.0, target_z=40.0)
        self.masks = synthetic.render_masks(self.cameras, points, grow=0)
        self.low, self.high = (-30.0, -30.0, 0.0), (30.0, 30.0, 100.0)

    def _chosen(self, masks):
        return pipeline.choose_tolerance(self.cameras, masks, self.low, self.high)

    def test_a_clean_series_needs_no_tolerance(self):
        self.assertEqual(self._chosen(self.masks), 0)

    def test_a_series_that_still_wobbles_keeps_the_tolerance(self):
        generator = np.random.default_rng(7)
        shaky = [alignment.shifted(mask, (round(a), round(b)))
                 for mask, a, b in zip(self.masks, generator.normal(0, 4, 24),
                                       generator.normal(0, 18, 24))]
        self.assertGreater(self._chosen(shaky), 0)

    def test_a_photo_in_which_the_object_was_found_badly_is_counted(self):
        spoiled = list(self.masks)
        broken = np.array(self.masks[7])
        broken[:, : broken.shape[1] // 2] = False
        spoiled[7] = broken
        self.assertGreater(self._chosen(spoiled), 0)

    def test_a_box_that_stands_still_is_not_mistaken_for_a_wobble(self):
        """ a shape that is not round shows a different part of itself at every angle

        That swing is the turn, not a nudge, and giving the carving room for it made a
        simulated box of 70 x 50 mm come out as 83 x 72 mm.
        """
        width, depth, height = 35.0, 25.0, 40.0

        def contains(points):
            return ((np.abs(points[:, 0]) < width) & (np.abs(points[:, 1]) < depth)
                    & (points[:, 2] > 0) & (points[:, 2] < height))

        points = synthetic.sample_solid(contains, (-width, -depth, 0.0),
                                        (width, depth, height), resolution=80)
        masks = synthetic.render_masks(self.cameras, points, grow=0)
        self.assertEqual(pipeline.choose_tolerance(self.cameras, masks, self.low,
                                                   self.high), 0)

    def test_the_photos_that_are_out_of_place_are_the_ones_that_were_moved(self):
        angles = alignment.turntable_azimuths(self.cameras)
        self.assertEqual(alignment.photos_out_of_place(self.masks, angles), 0)
        nudged = list(self.masks)
        for index, shift in ((3, (6, -9)), (11, (-7, 8))):
            nudged[index] = alignment.shifted(self.masks[index], shift)
        self.assertEqual(alignment.photos_out_of_place(nudged, angles), 2)

    def test_a_clean_series_comes_out_at_its_true_size(self):
        """ the tolerance used to add 1.5 mm to every side of this object """
        result = reconstruct_from_masks(self.cameras, self.masks, self.low, self.high,
                                        config=ReconstructionConfig(resolution=100,
                                                                    center_model=False))
        size = np.asarray(result.mesh.size, dtype=float)
        self.assertLess(abs(size[0] - 20.0), 1.0, "the model is not 20 mm wide")
        self.assertLess(abs(size[1] - 20.0), 1.0, "the model is not 20 mm deep")
