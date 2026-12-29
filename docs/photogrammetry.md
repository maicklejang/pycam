# 3D scanning with a camera

PyCAM can build a 3D model from a series of photos of a real object.  Put the object onto a
turntable, take a photo after every step of the rotation and let PyCAM intersect the outlines
("silhouettes") of all photos.  The result is a watertight STL file that can be loaded into
PyCAM for toolpath generation.

This method is called *shape from silhouette*.  It needs no special hardware, it works with
objects that have no texture at all and it is fast - but it cannot see dents and holes that
never show up in an outline (see [limitations](#limitations)).


## Quick start without a camera

The following command reconstructs a virtual object.  It verifies that everything is installed
correctly and it shows what the result looks like:

```
pycam-photo3d demo --output pawn.stl
```


## The capture setup

```
        camera                        rotation axis
          [O]                              |
            \  distance                    |
             \--------------------------[object]
                                        =========  turntable
```

* Place the object in the middle of a turntable (a lazy susan, a potter's wheel or a cake
  stand will do).
* Use an evenly colored background: a sheet of white or colored paper behind and below the
  object works very well.  The bigger the contrast between object and background, the better.
* Fix the camera on a tripod so that it does not move between the photos.  Everything has to
  stay identical: position, zoom, focus, exposure and white balance.
* Aim the camera slightly downwards (about 20 to 40 degrees).  Otherwise the top of the object
  is never seen from above and the result will be too high.
* Keep the object completely inside the frame in every photo.
* 24 to 36 photos per full turn are a good compromise between accuracy and processing time.
* Take one additional photo of the *empty* turntable before you place the object.  This
  reference photo makes the separation of object and background much more reliable.
* Measure the distance between camera and rotation axis as well as the height of the camera
  above the turntable surface.  These two numbers define the scale of the model.


## Taking the photos

### with a camera that is connected to the computer

```
pycam-photo3d capture ~/scans/pawn --count 24 --distance 300 --height 150
```

The program asks you to turn the table between the photos.  Use `pycam-photo3d devices` to list
the available cameras and `--device` to select one of them.

### with a phone or a system camera

Copy the photos of one full turn into a directory (the alphabetical order of the file names has
to match the order of the rotation) and describe the setup:

```
pycam-photo3d prepare ~/scans/pawn --distance 300 --height 150 \
    --object-diameter 90 --object-height 120 --background empty.jpg
```

This writes a `session.json` file into the directory.  It can be edited with any text editor -
for example to correct a single angle of a photo.

A few details are worth knowing when the photos come from a phone:

* Do not turn the phone between the photos - all photos of a session must have the same size.
  The rotation stored in the EXIF header is applied while loading, so portrait photos work
  just as well as landscape ones.
* `--fov` refers to the *horizontal* field of view of the photo as you see it.  A phone held
  upright therefore needs the smaller of the two angles (roughly 50 degrees for the main
  camera of a typical phone, rather than the 65 degrees of a landscape photo).
* Turn off any "portrait mode", automatic HDR bracketing and beauty filters.  Lock the
  exposure and the focus if your camera application offers it.
* iPhones store photos as HEIC by default.  Either switch the format to "most compatible"
  (JPEG) in the camera settings, or install the additional decoder `pillow-heif`.
* Photos are shrunk to `--max-image-size` (900 pixels) before they are analyzed, so there is
  no need to reduce the resolution of the photos yourself.


## Building the model

```
pycam-photo3d reconstruct ~/scans/pawn --output pawn.stl --resolution 200
```

The most important options:

| Option | Meaning |
| --- | --- |
| `--resolution` | number of voxels along the longest axis - more detail, but slower |
| `--object-diameter` / `--object-height` | the volume that is searched for the object |
| `--target-z` | the height that the camera is aimed at (default: measured, see below) |
| `--method` | how the object is separated from the background (`background`, `chroma`, `threshold`) |
| `--object-size` | scale the result until its largest horizontal extent matches a measured value |
| `--true-height` | the measured height of the object, which cuts off the cap a high camera leaves |
| `--wall` | the thinnest wall the printer can make (1 mm by default) |
| `--max-missing-views` | how many photos may disagree about a point ("auto" by default: one in eight, at most three; `0` for a strict intersection) |
| `--texture` / `--no-texture` | paint the photos onto the model (see [below](#colors-and-uv-mapping)) |
| `--debug-directory` | write the detected silhouettes as images - the first thing to look at when a result is wrong |

The reconstruction reports warnings whenever something looks suspicious, e.g. when the object
touches the border of a photo or when it does not fit into the search volume.


## Colors and UV mapping

With an OBJ file as the output the photos are painted onto the model:

```
pycam-photo3d reconstruct ~/scans/pawn --output pawn.obj
```

Three files are written: `pawn.obj` with the model and its texture coordinates, `pawn.mtl`
with the material and `pawn.png` with the texture itself.  They belong together - copy all
three.  An STL file can only store the shape, so `--texture` has no effect for it.

The side wall of the object is unwrapped as a cylinder around the rotation axis of the
turntable: the horizontal axis of the texture follows the rotation, the vertical one the
height.  The top and the bottom of the object would be smeared into long streaks by that,
so everything that faces up or down gets its own square area of the texture instead,
projected straight down.  The texture therefore shows three parts: the side wall as a wide
band, the lid and the bottom as squares above it.  Their sizes follow the surface they
carry, so every triangle receives about the same number of pixels.  The seams - the one at
the back of the object and the ones around the lids - are split properly, so no triangle is
stretched across the texture and the model stays closed.

For every pixel of the texture the photos that really see that point are picked - those
that look at it from the front and are not blocked by another part of the object - and
their colors are mixed.  The brightness of the photos is evened out beforehand (a camera
keeps readjusting its exposure, which would otherwise show up as patches on the model).
Parts that no photo has seen (the bottom, deep dents) are filled in from their surroundings.

| Option | Meaning |
| --- | --- |
| `--texture-size` | edge length of the texture in pixels (1024 by default) |
| `--texture-views` | how many photos are mixed for one point of the surface |

The shape of the model is not affected by any of this.


## When the model does not look like the object

Nearly every disappointing result comes from the separation of object and background, not
from the geometry.  Let PyCAM tell you what it sees:

```
pycam-photo3d diagnose ~/scans/pawn
```

The command rates every photo and writes two images per photo into a `debug` directory: the
bare silhouette and an overlay of the silhouette on the photo.  Look at a few overlays - the
red outline has to follow the object.  Typical findings:

| What the overlay shows | What to do |
| --- | --- |
| the shadow next to the object is marked as well | light the object more evenly, or move it further away from the background |
| a bright window, a lamp or the edge of the table is marked | take a reference photo of the empty turntable and pass it as `--background` |
| the outline is far too big, sometimes the whole photo | the background is not uniform enough; a reference photo helps most |
| the outline runs into the edge of the photo | move the phone further away - a photo can only carve where it looks, so the model keeps whatever lies beyond its frame |
| only a part of the object is marked | increase the contrast to the background (a different sheet of paper); a dark object in front of white paper used to be mistaken for its own shadow - raise `shadow_tolerance` only if a shadow still gets in |
| everything looks right, but the model is still wrong | check `--distance`, `--height` and `--fov`, see below |

The following is done automatically and needs no options: the method is chosen by trying all
of them on a few photos, the exposure drift between the photos is compensated, shadows are
removed, the region in the *middle* of the photo is preferred over the biggest one, and
single photos whose silhouette does not fit to the rest of the series are ignored.

A photo only states that there is no object where it *looks*.  As long as the silhouette
keeps a distance to the edge, the object clearly ends inside the picture; once it runs into
the edge, the object continues outside and this photo must not carve there.  That is decided
per photo (`outside_is_background="auto"`).  Measured on a flat object that leaves the frame
in 14 of 16 photos: the old rule cut the model down to 78 % of the object, the new one keeps
93 %.  Photos that show the whole object give exactly the same model as before.
`--allow-cropped-photos` switches the carving outside of every frame off by hand.

The direction of the photos and the field of view belong together: the angle of a camera is
given across the width of a picture, so a picture that is turned by a quarter needs the
converted angle.  A 50 degree lens on a 640 x 480 sensor sees 38.6 degrees across the
turned picture; using 50 anyway shrank a 60 x 60 x 90 mm object to 39 x 39 x 17 mm.

An object whose parts differ from the background very differently needs more than one
threshold.  A white bottle with a loud orange label is the usual case: the label stands out
by 170 levels, the white body by 20, and a threshold that fits the label drops the body, the
cap and the lid.  The silhouette is therefore grown from the clearly recognized parts into
everything that still rises above the noise of the background and hangs together with them;
a growth that would swallow the picture, and anything that looks like the shadow of the
object, are left out.  Measured on a rendered scan of such a bottle: the silhouette went
from 1.6 % to 4.0 % of each photo and the model from 63 x 63 x 48 mm to 63 x 63 x 107 mm,
where the object is 60 x 60 x 100 mm.

The growth needs the faint part to be visible at all.  A white object on white paper differs
from it by a few levels, which is less than the noise of the camera - there a background of
another color is the only remedy, and the reference photo is what makes the growth work in
the first place.

A strict intersection needs every photo to be right.  Photos taken by hand are not: the
object is nudged while it is turned, the phone is held a little higher than before, one
silhouette catches a shadow.  Since the carving intersects all of them, a single wrong photo
out of twenty-four cuts into the object everywhere it disagrees, and what is left is a small
lopsided remnant.  Measured on a rendered glue stick of 20 x 20 x 80 mm, photographed by a
shaky hand: 14 x 19 x 38 mm with a strict intersection and 20 x 22 x 63 mm with the
tolerance that `--max-missing-views auto` picks (one photo in eight, at most three).  On
clean photos the same tolerance costs about half a millimetre.

The reconstruction also measures how much the object jumps around between the photos.  On a
turntable the camera does not move, so the top and the bottom of the object stay at the same
height in every photo; when they do not, the object was pushed or the phone was moved, and
no tolerance makes up for that.

## Photos that were not taken on a turntable

The reconstruction assumes a camera that stands still while the object turns.  A scan by
hand is not that: the object is nudged while it is turned and the phone is held a little
higher than before.  Since the carving intersects all the photos, a photo in which the
object sits somewhere else cuts into the model.

The photos are therefore put back where a turntable would have put them.  The camera does
not move on a turntable, so the object touches the table at the same row in every photo,
and the middle of its silhouette follows a sine wave of the turntable angle - an object
that does not sit exactly on the axis swings from side to side as it is turned, and that
is all it may do.  Everything on top of that is the object being pushed around, and
shifting the silhouette back by it says no more than that the object stood somewhere else
for that photo.  The correction is kept only when the carving then explains the
silhouettes better than the original photos do.

Measured on a rendered glue stick of 20 x 20 x 80 mm, photographed by a shaky hand:
19 x 21 x 62 mm before, 22 x 21 x 84 mm after, with the share of the silhouettes that the
carving explains rising from 71 % to 100 %.  A steady series comes out the same either
way, and photos that are not a turn at all are left alone.

The angle of each photo is a different matter.  Turning the object in uneven steps was
measured to cost almost nothing: on a flat plate of 56 x 12 x 70 mm, turns that were off
by 6 degrees gave 58.6 x 21.0 mm where the true angles gave 58.8 x 19.9 mm.  Searching for
the real angles afterwards made the estimate worse rather than better, so the
reconstruction does not try.  Turn the object roughly evenly, but do not fuss over it -
keeping it in the same spot is what matters.

## How many photos may disagree, and what it costs

A photo in which the object sat somewhere else cuts into the model, so a voxel is kept
even when a few photos do not vote for it.  That tolerance has a price, which was measured
on a rendered glue stick of 20 x 20 x 80 mm, photographed cleanly from 24 angles:

| photos allowed to disagree | model |
| --- | --- |
| none | 20.2 x 20.2 x 81.4 mm |
| one | 20.9 x 20.9 x 81.5 mm |
| three (one in eight) | 21.5 x 21.5 x 82.1 mm |

Three quarters of the error of a clean scan was the tolerance itself.  It is therefore
measured rather than assumed, from what the photos show once they have been put back onto
the turntable:

  - how many photos sit somewhere a turntable cannot explain.  This is the question the
    carving actually asks, and it is not the same as how much the series moves on average.
    The limit is 5 % of the height of the object, which is where the measurements leave
    room for it: a steady series was off by 0.3 % at worst, a photo that lost half of the
    object by 6.5 %, and three photos that were nudged by 9.8 %.
  - how far the alignment had to move the series.  When every photo is off by a pixel or
    two, no single photo is to blame and only the tolerance helps - on a hand-held scan
    that was the difference between 18.2 mm and 21.0 mm.  A hand-held series had to be
    moved by 37 % of the height of the object and still wanted room, three nudged photos
    by 12 % and did not.

The turn is taken out with four waves before a photo is called out of place, because an
object that is not round moves its own silhouette while it turns: a box does so with a
period of 90 degrees, and counting that as a nudge made a simulated box of 70 x 50 mm come
out as 83 x 72 mm.

Measured on the same glue stick, the choice matches the best setting of every series: a
steady series comes out at 20.2 mm, a series with three nudged photos at 20.1 mm, a
hand-held series at 19.8 mm, and a series with one spoiled photo at 20.2 mm instead of the
12.3 mm that no tolerance would have left of it.

## Six objects, photographed and measured

The pipeline was run end to end on six rendered scenes - an object on a grey desk with a
shadow, clutter in the background, 24 photos and a reference photo of the empty table - at
the normal detail level the application uses:

| object | true size | model | error |
| --- | --- | --- | --- |
| bottle | 60 x 60 x 100 mm | 63.8 x 64.3 x 101.9 mm | +3.8 / +4.3 / +1.9 |
| fan | 90 x 70 x 155 mm | 93.3 x 70.0 x 156.8 mm | +3.3 / -0.0 / +1.8 |
| mug with a handle | 104 x 80 x 95 mm | 105.8 x 82.0 x 99.5 mm | +1.8 / +2.0 / +4.5 |
| figure | 50 x 53 x 83 mm | 50.6 x 50.6 x 83.2 mm | +0.6 / -2.4 / +0.2 |
| parcel | 70 x 50 x 40 mm | 82.8 x 71.8 x 41.8 mm | +12.8 / +21.8 / +1.8 |
| glue stick | 20 x 21 x 80 mm | 21.9 x 21.9 x 19.3 mm | +1.9 / +0.9 / -60.7 |

Everything a visual hull can reach comes out within a few millimetres.  The two that do
not are worth knowing about:

  - **a hard shadow that touches the object.**  The silhouette of the parcel swallowed its
    own shadow in some photos and not in others, which is what makes it 20 mm too deep.
    Raising the shadow suppression from 18 % to 28 % removes that shadow but then eats
    30 pixels of the box itself, so the setting was left alone.  Soft light, or a sheet of
    paper under the object, is worth more than any setting here.
  - **a white object on a grey table.**  One side of the glue stick had exactly the
    brightness of the table, so ten of its 24 photos were thrown away and the model is a
    stump.  Its diameter is right to a millimetre.  A darker table, or a reference photo
    taken in the same light, is what this case needs.

## What the detail level should spend on

The exactness of a model was measured to follow the photos rather than the voxels.  On a
rendered sphere of 60 mm with exact silhouettes, the surface sat 0.18 mm from the truth
with photos of 480 pixels and 0.09 mm with photos of 960 - and the voxel size, from 0.71 mm
down to 0.25 mm, changed nothing at all while it made the reconstruction seven times
slower.  The levels therefore spend on pixels and keep the voxels at what the shape needs:

| level | voxels | pixels | a cylinder of 60 x 60 x 90 mm | time | triangles |
| --- | --- | --- | --- | --- | --- |
| fast | 90 | 800 | 59.7 x 59.9 x 90.9 mm | 3.7 s | 46000 |
| normal | 110 | 1200 | 59.2 x 59.2 x 91.0 mm | 7.0 s | 70000 |
| fine | 130 | 1600 | 59.7 x 59.2 x 91.1 mm | 8.7 s | 98000 |

The photos are kept smaller for painting the texture than for finding the silhouettes: the
shape deserves every pixel, a texture of 1024 pixels does not, and two dozen photos at full
size is what runs a phone out of memory.

## The height of the model, and how to get it right

Photos taken from a single height cannot cut the top off an object.  A camera that looks
down at it sees the top face from above, so the upper edge of the silhouette belongs to the
far rim, and the plane through it passes above the object.  Intersecting those planes from
all sides leaves a cap of about `radius * tan(angle)` that no number of photos removes.
Measured on a rendered cylinder 40 mm across and 70 mm tall, 20 photos per ring:

| the camera looks down by | the model comes out |
| --- | --- |
| 0 degrees | 72.4 mm |
| 10 degrees | 71.9 mm |
| 20 degrees | 75.6 mm (+8 %) |
| 35 degrees | 81.0 mm (+16 %) |

A second ring of photos from higher up does not help - only a *lower* camera does, since
the lowest ring gives the tightest bound.  On a sphere 60 mm across, where the cap is
`2 * radius / cos(angle)`, 27 degrees gave 66.6 mm and 48 degrees 88.9 mm.  Width and depth
are not affected: the same scans came out 59.9 to 60.3 mm across.

So put the camera at the middle of the object.  Where that is not possible, measure the
object with a ruler and pass `--true-height`: the carved volume always contains the object,
so everything above its real top is certainly not part of it and is simply cut away.  The
25 degree scan above went from 77.2 mm to 70.5 mm that way.

## Printing the model

`pycam-photo3d reconstruct` ends with a verdict for a 3D printer: whether the surface is
closed, whether it is turned the right way out, how many separate pieces it consists of,
how much material it takes, and how much of it is thinner than `--wall` (1 mm by default).
A place is thin when no ball of that diameter fits inside the model there - that is what a
printer cannot make.  A model that is inside out or has loose pieces is repaired
automatically; the report says what was done.

## People and faces

The method cannot do them, and no setting changes that.  A silhouette carving keeps every
point that lies inside the outline of every photo, so a dent that never shows up on an
outline is invisible to it - and a face is mostly dents.  Measured on a rendered head of
144 x 182 x 190 mm, photographed from 24 sides:

![a rendered head beside its scan](img/photogrammetry-head-scan.png)

| | the real head | the scan |
| --- | --- | --- |
| size | 144 x 182 x 190 mm | 156 x 186 x 196 mm |
| the tip of the nose | y = -92 mm | y = -93.2 mm |
| the eye socket | y = -56 mm | y = -82.6 mm |
| the depth of that socket | 12 mm | 4.3 mm |

The outline and everything that sticks out come back within a millimetre; the eye sockets
and the hollow under the chin are filled in.  A whole person adds a second limit: at 1.8 m
and the finest setting one voxel is 10 mm, which is wider than a finger.  A person also has
to stand still for the whole series.

Faces need a method that matches points between the photos (structure from motion) or a
depth camera.  A texture makes a scanned head *look* like a face, since the colors of the
photos are painted onto the surface, but the surface underneath stays an egg.

A flat object needs a low camera.  The thickness of an object can only be seen from the
side: with the phone 7 degrees above a 35 mm thick object the model comes out as 38 mm,
at 28 degrees it is already 55 mm.  Stand the phone at about the height of the object.

The shadow removal has a limit: a dark object darkens all three color channels in exactly
the way a shadow does, so the two cannot be told apart pixel by pixel.  A shadow is a fringe
beside the object, which is why the removal is dropped as soon as it would take away more
than 40 % of the silhouette (`shadow_limit`) - what it found is then the object itself.

If the silhouettes are fine, the geometry of the setup is wrong.  The three numbers that
matter are `--distance`, `--height` and `--fov`; they decide the scale and the proportions of
the model.  The height that the camera is aimed at is measured from the photos themselves
(switch it off with `--no-auto-aim`, or state it with `--target-z`).  Its value used to be
derived from `--object-height`, so a generously chosen search volume made the model too high.
If you know the size of the real object, `--object-size` fixes the scale afterwards.


## The Android application

The same reconstruction runs on a phone: the app photographs the object, builds the model and
stores it next to the photos - as an STL file and, with the texture switched on, additionally
as `model.obj`, `model.mtl` and `model.png`.

The interface of the app is Korean on a phone whose fonts can draw Hangul, and English
otherwise.  The live image shows what the app recognizes - the area that would be used is tinted while
the phone is being aimed - and it is turned upright, because the camera sensor of a phone is
built in sideways.  The reference photo of the empty background is its first step, because that is
what makes the difference between a usable scan and a pile of background: after every photo
the app reports what it recognized.  The finished model can be written into the folder of
the scan or into the Downloads or Documents folder of the phone.

The finished APK of the last build can be installed directly, without a GitHub account:

```
https://github.com/maicklejang/pycam/releases/download/android-scanner/pycam-3d-scanner.apk
```  See [android/README.md](../android/README.md)
for the build instructions - the APK is built by the workflow "Build the Android app".

The app can also be started on a desktop computer, which is the easiest way of looking at it:

```
pip install "kivy[base]" numpy pillow
python3 android/main.py --demo
```


## The graphical application

```
pycam-photo3d gui
```

The window guides through the whole process: live camera image with the detected silhouette,
one button per photo, the parameters of the setup and a preview of the finished model, which
can then be saved as STL or OBJ.

The graphical application needs `python3-tk`; the direct camera access needs `python3-opencv`.


## Calibrating the camera (optional)

The reconstruction uses the field of view of the camera (`--fov`, 60 degrees by default).  A
real calibration is more accurate: print a chessboard, take 10 to 20 photos of it from
different angles and run:

```
pycam-photo3d calibrate ~/scans/chessboard --pattern 9x6 --session ~/scans/pawn
```


## Using the model in PyCAM

The resulting STL file can be opened by PyCAM like any other model.  Inside of your own scripts
the detour via a file is not necessary:

```python
from pycam.Photogrammetry import reconstruct_session

result = reconstruct_session("~/scans/pawn")
model = result.mesh.to_pycam_model()
```


## Limitations

* Only the *visual hull* of the object is reconstructed.  Concave details that never appear in
  an outline - the inside of a cup, a drilled hole, a groove in the top surface - are filled up.
  For machining a mold or a relief this is often exactly what you want.
* The bottom of the object (the side that stands on the turntable) is not visible and is closed
  with a flat face.
* Transparent, mirroring and very dark objects are hard to separate from the background.
* The scale of the model depends on the values of `--distance` and `--height`.  If you did not
  measure them, use `--object-size` with a value that you measured on the real object.


## Requirements

| Package | Needed for |
| --- | --- |
| `python3-numpy` | everything (required) |
| `python3-opencv` | camera access, calibration, faster image processing |
| `python3-pil` | reading and writing image files (alternative to OpenCV) |
| `pillow-heif` | reading the HEIC photos of recent iPhones |
| `python3-tk` | the graphical application |
