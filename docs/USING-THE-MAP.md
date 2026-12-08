# Using the map

Open the web app (<http://localhost:5173> locally) and sign in. The map and every API need a
signed-in user.

The map fits to the loaded parcels and is locked to Wisconsin: you can't pan or zoom out past the state. Parcel outlines appear at zoom 13
and above, and owner names are written on the parcels from zoom 14 (turn them off with the **Owner names** switch under **Map**). Click a parcel for owner, acreage, parcel ID, county and the public/private flag.

Getting around:

- **Search** (on Enter, never per keystroke) finds three kinds of results side by side:
  - **Public land**: DNR properties by name (`northern highland`), from the public-land service.
    Picking one zooms to it and outlines the whole property in orange.
  - **Parcels** by owner name, site address or parcel ID, in any word order (`smith john`,
    `123 main st`), from the parcel service. Picking one zooms to it, outlines it and opens its popup.
  - **Places**: towns, lakes and roads in Wisconsin, via OpenStreetMap's free Nominatim geocoder.

  Or paste coordinates such as `45.95, -89.52`, `45.95N 89.52W` or `-89.52 45.95` to drop a pin.
- **Public land nearby**: DNR properties around the map center, nearest first, within 5–50 miles,
  optionally only land open to hunting, fishing or trapping. Each result shows the distance and the
  acres open to that activity; click one to zoom to and outline it.
- **Trail cameras**: **Place a camera on the map**, then click where it hangs. A camera icon
  appears; drag it to move it. Click it to open the camera: rename (✎) or delete (🗑) it, and
  **Upload photos** (up to 10 at a time). Amazon Rekognition finds the animals in each photo; the
  photo shows them outlined with their confidence and what else is in the scene, and is kept with
  the camera. Older photos are thumbnails below. The side panel lists your cameras with their photo
  count and the last animal seen. Only you see your cameras. Identifying photos needs AWS
  credentials where the service runs (the IAM role on the AWS deployment); without them it says so.
- **Map**: the basemap (Streets, Topo, Satellite), the **Owner names** switch, and **Jump to county**.
  **Legend** explains the colors. Each section of the panel folds open and closed, and the panel
  remembers which are open; the arrow at the top right hides the whole panel.
- **View buttons** (top right, under zoom): **reset** (house icon; back to all of Wisconsin, flat and
  north-up, and clears the popup and search pin), **rotate** left/right 15°, **3D/2D** tilt toggle, and a
  **compass** that shows north and straightens the map when clicked. Mouse and touch gestures no longer
  rotate or tilt the map, so it can't end up at an odd angle by accident.
- **My location** and **fullscreen** buttons (top right).
- The URL keeps the current view (`#zoom/lat/lon`), so reloads stay put and links can be shared.
- Bottom right shows the cursor's lat/lon. Click it to copy the last clicked point.
- At low zoom, click the "Parcels show from zoom 13" hint under **Map** to zoom in.
- **⋮ menu** (top of the panel): who's signed in, **Usage stats** for admins (requests, errors,
  denied requests and latency for every endpoint), and **Sign out**.

If the gateway isn't on `localhost:8080`, copy `frontend/.env.example` to `frontend/.env.local` and set
`VITE_API_URL`.

## Screenshots

From the AWS deployment.

![Sign-in screen](images/01-sign-in.png)

![The whole state, with public land in green](images/02-statewide.png)

![Owner names on parcels](images/03-owner-names.png)

![A parcel's details](images/04-parcel-popup.png)

![Search results for "northern highland"](images/05-search.png)

![Public land open to hunting within 25 miles](images/06-public-land-nearby.png)

![Parcel lines over the satellite basemap](images/07-satellite.png)

![A trail camera and its photo, with the deer identified](images/10-trail-cam-photo.png)

![Usage statistics (admin)](images/08-usage-stats.png)
