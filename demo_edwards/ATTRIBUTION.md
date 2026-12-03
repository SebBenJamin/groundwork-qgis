# Sources and licences

This demo uses only open data. Files marked *derived* were made from the source.

## TEM soundings and ERT (U.S. Geological Survey, public domain)
- Groover, K.D., Ely, C.P., Pappas, K.L., Johnson, C.D., White, E.A., Fenton, N.C., and
  Teague, N.F., 2020, Surface geophysics investigations at Edwards Air Force Research
  Laboratory, Antelope Valley, California, 2018: U.S. Geological Survey data release,
  https://doi.org/10.5066/P9ZGZTA4. Public domain.
- **TEM models** (`data/tem/`): the release's 24 inverted soundings of lines 2, 4 and 5
  (`*_SMOOTH_inv.xyz`, exported from SPIA), unchanged. One of them
  (`L2-40-3_Project59_SMOOTH_inv.xyz`) has a data row one value short and is not read.
- **Preliminary ERT models** (`data/ert/*_Preliminary_processed_ERT.dat`): the release's
  models of lines 2, 4, 5 and 6A (EarthImager 2D), unchanged. The release gives them "for
  informational purposes only". The model of line 5 holds no value below 10 ohm-m.
- **Electrodes** (`data/stations/`, *derived*): the surveyed electrode positions of the
  release's shapefile, moved from WGS 84 to UTM zone 11N, in the file's order, none left out.
  Line 4's shapefile starts at the second electrode of its terrain file and lists two points
  twice; the model is placed 9.47 m before the first surveyed electrode accordingly.
- **Re-inverted ERT models** (`data/ert/*_pygimli_model.txt`, *derived*): the release's raw
  readings of lines 2 and 5 inverted with pyGIMLi 1.6.1 (scripts/invert_edwards.py in the
  plugin's repository), only the cells within the reach of the longest spreads. They are
  not U.S. Geological Survey models and were checked by their fit only.
- On line 5 the three 20 m loop soundings in the east (L5-20-1, L5-20-2, L5-20-3) show less
  than 1 ohm-m below about 40 m; neither ERT model of that line does. The demo shows the
  files as they are.

## USGS 3DEP (public domain)
- `context/dem_3dep_5m.tif` (*derived*: resampled to 5 m and cut to the survey area): U.S.
  Geological Survey, 3D Elevation Program 1 m DEM, project CA SoCal Wildfires B2 2018.

## OpenStreetMap (ODbL)
- The background map: © OpenStreetMap contributors, ODbL,
  https://www.openstreetmap.org/copyright
