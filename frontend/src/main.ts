import 'maplibre-gl/dist/maplibre-gl.css';
import './style.css';
import {
  FullscreenControl,
  GeolocateControl,
  Map,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
  type LngLatBoundsLike,
  type LngLatLike,
  type GeoJSONSource,
  type MapGeoJSONFeature,
  type ExpressionSpecification,
  type StyleSpecification,
} from 'maplibre-gl';
import { formatLngLat, setupCountyMenu, setupSearch } from './nav';
import { ViewControl } from './view-control';
import type { ParcelResult } from './parcel-api';
import { propertyOutline, type MultiPolygon, type PropertySummary } from './public-land-api';
import { setupNearby } from './nearby';
import { isPlacingCamera, setupCameras } from './cameras';
import { ensureSignedIn } from './login';
import { API_URL, apiFetch, getSession, signOut } from './session';
import { setupAdminStats } from './admin-stats';
// MapLibre 6 finds its worker relative to its own file, which breaks once Vite
// pre-bundles it ("Worker failed to load"; vector tiles never draw). Point it at
// the real worker file explicitly; ?url makes Vite serve it in dev and emit it in builds.
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';

setWorkerUrl(maplibreWorkerUrl);

// Everything goes through the gateway, which requires a signed-in user.
// Nothing below runs until there is a session.
const session = await ensureSignedIn();

// Vector tiles from Martin, via the gateway.
const TILES_URL = `${API_URL}/tiles`;

// Parcels are only drawn from this zoom up, so the map stays fast.
const PARCEL_MIN_ZOOM = 13;

// Owner names are written on parcels from this zoom up (further out, they'd be unreadable).
const OWNER_LABEL_MIN_ZOOM = 14;
const OWNER_LABELS_KEY = 'badgerland.ownerLabels';

// Fonts for map text (glyphs), from MapLibre's free demo server. Like the basemaps, no API key.
const GLYPHS_URL = 'https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf';
const LABEL_FONT = ['Noto Sans Bold'];

// DNR land switches from the merged overview to individual parcels here.
const DNR_DETAIL_MIN_ZOOM = 10;

// Used when Martin reports no bounds (e.g. tables are still empty).
const WISCONSIN_BOUNDS: LngLatBoundsLike = [
  [-92.9, 42.5],
  [-86.8, 47.1],
];

// The map can't be panned or zoomed out past Wisconsin (state extent incl. its
// Lake Michigan/Superior waters: -92.89..-86.25, 42.49..47.31, plus a small margin).
const MAX_BOUNDS: LngLatBoundsLike = [
  [-93.4, 42.2],
  [-86.0, 47.5],
];

// ---- Basemaps (all free, no API key) ---------------------------------------

type Basemap = { id: string; label: string; tiles: string; maxzoom: number; attribution: string; dark: boolean };

const BASEMAPS: Basemap[] = [
  {
    id: 'osm',
    label: 'Streets',
    tiles: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    maxzoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    dark: false,
  },
  {
    id: 'usgs-topo',
    label: 'Topo',
    tiles: 'https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}',
    maxzoom: 16,
    attribution: 'USGS The National Map',
    dark: false,
  },
  {
    id: 'usgs-imagery',
    label: 'Satellite',
    tiles: 'https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}',
    maxzoom: 16,
    attribution: 'USGS The National Map',
    dark: true,
  },
];

const COLORS = {
  dnr: '#2f8f4e',
  dnrNoHunting: '#3f7cac',
  mask: '#e4e1da',
  stateBorder: '#4a4a4a',
  county: '#7a7a7a',
  public: '#8a4fd1',
  parcelOnLight: '#3a3a3a',
  parcelOnDark: '#ffd84d',
  highlight: '#e8590c',
};

// DNR land is green where hunting is allowed and blue where it isn't
// (decoded from DNR's easement-use code; see db/init/03_dnr_public_land.sql).
const DNR_FILL_COLOR: ExpressionSpecification = [
  'case',
  ['==', ['get', 'hunting_allowed'], false],
  COLORS.dnrNoHunting,
  COLORS.dnr,
];

// Owner-name text: dark on the street and topo maps, white on satellite imagery.
const LABEL_PAINT_LIGHT = { 'text-color': '#1f1f1f', 'text-halo-color': 'rgba(255,255,255,0.9)', 'text-halo-width': 1.5 };
const LABEL_PAINT_DARK = { 'text-color': '#ffffff', 'text-halo-color': 'rgba(0,0,0,0.8)', 'text-halo-width': 1.5 };

// ---- Style -----------------------------------------------------------------

const style: StyleSpecification = {
  version: 8,
  glyphs: GLYPHS_URL,
  sources: {
    // Outline of the DNR property picked in search or "Public land nearby".
    'property-highlight': { type: 'geojson', data: { type: 'FeatureCollection', features: [] } },
    ...Object.fromEntries(
      BASEMAPS.map((b) => [
        b.id,
        { type: 'raster', tiles: [b.tiles], tileSize: 256, maxzoom: b.maxzoom, attribution: b.attribution },
      ]),
    ),
    dnr_public_land: {
      type: 'vector',
      tiles: [`${TILES_URL}/dnr_public_land/{z}/{x}/{y}`],
      minzoom: DNR_DETAIL_MIN_ZOOM,
      maxzoom: 16,
    },
    wisconsin_mask: {
      type: 'vector',
      tiles: [`${TILES_URL}/wisconsin_mask/{z}/{x}/{y}`],
      maxzoom: 14,
    },
    counties: {
      type: 'vector',
      tiles: [`${TILES_URL}/counties/{z}/{x}/{y}`],
      maxzoom: 14,
    },
    dnr_public_land_overview: {
      type: 'vector',
      tiles: [`${TILES_URL}/dnr_public_land_overview/{z}/{x}/{y}`],
      maxzoom: DNR_DETAIL_MIN_ZOOM,
    },
    parcels: {
      type: 'vector',
      tiles: [`${TILES_URL}/parcels/{z}/{x}/{y}`],
      minzoom: PARCEL_MIN_ZOOM,
      maxzoom: 16,
    },
    // One point per parcel with the owner's name (db/init/08_parcel_labels.sql).
    parcel_labels: {
      type: 'vector',
      tiles: [`${TILES_URL}/parcel_labels/{z}/{x}/{y}`],
      minzoom: OWNER_LABEL_MIN_ZOOM,
      maxzoom: 16,
    },
  },
  layers: [
    ...BASEMAPS.map((b, i) => ({
      id: `basemap-${b.id}`,
      type: 'raster' as const,
      source: b.id,
      layout: { visibility: i === 0 ? ('visible' as const) : ('none' as const) },
    })),
    {
      // Greys out everything outside Wisconsin.
      id: 'outside-wisconsin',
      type: 'fill',
      source: 'wisconsin_mask',
      'source-layer': 'wisconsin_mask',
      paint: { 'fill-color': COLORS.mask, 'fill-opacity': 1 },
    },
    {
      id: 'county-lines',
      type: 'line',
      source: 'counties',
      'source-layer': 'counties',
      paint: {
        'line-color': COLORS.county,
        'line-width': ['interpolate', ['linear'], ['zoom'], 6, 0.6, 12, 1.5],
        'line-dasharray': [3, 2],
      },
    },
    {
      id: 'dnr-overview-fill',
      type: 'fill',
      source: 'dnr_public_land_overview',
      'source-layer': 'dnr_public_land_overview',
      maxzoom: DNR_DETAIL_MIN_ZOOM,
      paint: { 'fill-color': DNR_FILL_COLOR, 'fill-opacity': 0.45 },
    },
    {
      id: 'dnr-fill',
      type: 'fill',
      source: 'dnr_public_land',
      'source-layer': 'dnr_public_land',
      minzoom: DNR_DETAIL_MIN_ZOOM,
      paint: { 'fill-color': DNR_FILL_COLOR, 'fill-opacity': 0.35 },
    },
    {
      id: 'dnr-outline',
      type: 'line',
      source: 'dnr_public_land',
      'source-layer': 'dnr_public_land',
      minzoom: DNR_DETAIL_MIN_ZOOM,
      paint: { 'line-color': DNR_FILL_COLOR, 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 0.5, 15, 1.5] },
    },
    {
      // Invisible fill so the whole parcel is clickable, not just its outline.
      id: 'parcels-hit',
      type: 'fill',
      source: 'parcels',
      'source-layer': 'parcels',
      minzoom: PARCEL_MIN_ZOOM,
      paint: { 'fill-color': '#000', 'fill-opacity': 0 },
    },
    {
      id: 'parcels-public-fill',
      type: 'fill',
      source: 'parcels',
      'source-layer': 'parcels',
      minzoom: PARCEL_MIN_ZOOM,
      filter: ['==', ['get', 'likely_public'], true],
      paint: { 'fill-color': COLORS.public, 'fill-opacity': 0.35 },
    },
    {
      // Outline of the clicked parcel; the filter is updated on click.
      id: 'parcels-selected',
      type: 'line',
      source: 'parcels',
      'source-layer': 'parcels',
      minzoom: PARCEL_MIN_ZOOM,
      filter: ['==', ['get', 'id'], -1],
      paint: { 'line-color': '#e8590c', 'line-width': 3 },
    },
    {
      id: 'parcels-outline',
      type: 'line',
      source: 'parcels',
      'source-layer': 'parcels',
      minzoom: PARCEL_MIN_ZOOM,
      paint: {
        'line-color': COLORS.parcelOnLight,
        'line-width': ['interpolate', ['linear'], ['zoom'], 13, 0.4, 17, 1.5],
      },
    },
    {
      id: 'state-border',
      type: 'line',
      source: 'wisconsin_mask',
      'source-layer': 'wisconsin_mask',
      paint: { 'line-color': COLORS.stateBorder, 'line-width': 1.5 },
    },
    {
      id: 'property-highlight-fill',
      type: 'fill',
      source: 'property-highlight',
      paint: { 'fill-color': COLORS.highlight, 'fill-opacity': 0.12 },
    },
    {
      id: 'property-highlight-line',
      type: 'line',
      source: 'property-highlight',
      paint: { 'line-color': COLORS.highlight, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 1.5, 14, 3] },
    },
    {
      // Owner names, on top of everything. Where names would overlap, the bigger parcel's wins.
      id: 'owner-labels',
      type: 'symbol',
      source: 'parcel_labels',
      'source-layer': 'parcel_labels',
      minzoom: OWNER_LABEL_MIN_ZOOM,
      layout: {
        visibility: localStorage.getItem(OWNER_LABELS_KEY) === 'off' ? 'none' : 'visible',
        'text-field': ['get', 'owner'],
        'text-font': LABEL_FONT,
        'text-size': ['interpolate', ['linear'], ['zoom'], 14, 9.5, 18, 13],
        'text-max-width': 8,
        'text-padding': 6,
        'text-letter-spacing': 0.03,
        'symbol-sort-key': ['-', 0, ['coalesce', ['get', 'gis_acres'], 0]],
      },
      paint: { ...LABEL_PAINT_LIGHT },
    },
  ],
};

const map = new Map({
  container: 'map',
  style,
  bounds: WISCONSIN_BOUNDS,
  maxBounds: MAX_BOUNDS,
  maxZoom: 19,
  // Keep the view in the URL (#zoom/lat/lon) so reloads and shared links return here.
  hash: true,
  // No rotate/tilt gestures (right-drag, Ctrl-drag, two-finger twist/tilt):
  // they made it easy to end up at an odd angle by accident. Use the
  // rotate/tilt buttons in ViewControl instead.
  dragRotate: false,
  pitchWithRotate: false,
  touchPitch: false,
  // Send the session's token with tile requests to the gateway (not with basemap or font requests).
  transformRequest: (url) =>
    url.startsWith(`${TILES_URL}/`)
      ? { url, headers: { Authorization: `Bearer ${getSession()?.token ?? session.token}` } }
      : undefined,
});
map.touchZoomRotate.disableRotation();
map.keyboard.disableRotation();

// Dev only: expose the map for debugging in the browser console (`map.getStyle()` etc.).
if (import.meta.env.DEV) (window as unknown as { map: Map }).map = map;

// Tile, source and style failures only surface through this event; log them so
// a broken layer shows up in the browser console instead of silently not drawing.
map.on('error', (e) => {
  // A 401 on a tile means the session expired: back to the login screen.
  if ((e.error as { status?: number } | undefined)?.status === 401) signOut();
  console.error('[map]', e.error?.message ?? e.error ?? e);
});

map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
map.addControl(
  new ViewControl({
    homeBounds: WISCONSIN_BOUNDS,
    onReset: () => {
      popup.remove();
      searchMarker.remove();
      clearPropertyHighlight();
      document.getElementById('nearby-results')!.hidden = true;
      const input = document.getElementById('search-input') as HTMLInputElement;
      input.value = '';
      document.getElementById('search-results')!.hidden = true;
    },
  }),
  'top-right',
);
map.addControl(
  new GeolocateControl({ positionOptions: { enableHighAccuracy: true }, trackUserLocation: true }),
  'top-right',
);
map.addControl(new FullscreenControl(), 'top-right');
map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-left');

// ---- Start on the loaded county --------------------------------------------

async function fitToLoadedParcels(): Promise<void> {
  try {
    const res = await apiFetch('/tiles/parcels');
    const tilejson = (await res.json()) as { bounds?: [number, number, number, number] };
    const b = tilejson.bounds;
    // Martin reports the whole world when it can't compute bounds (empty table).
    if (!b || b[2] - b[0] > 30) return;
    map.fitBounds(
      [
        [b[0], b[1]],
        [b[2], b[3]],
      ],
      { padding: 40, duration: 0 },
    );
  } catch {
    // Martin not reachable: keep the Wisconsin view.
  }
}
// A position in the URL (reload or shared link) wins over fitting to the data.
const hasHashPosition = /^#\d/.test(window.location.hash);
if (!hasHashPosition) void fitToLoadedParcels();

// ---- Basemap switcher ------------------------------------------------------

const basemapButtons = document.getElementById('basemaps')!;
for (const [i, b] of BASEMAPS.entries()) {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.textContent = b.label;
  btn.setAttribute('aria-pressed', String(i === 0));
  btn.addEventListener('click', () => setBasemap(b.id));
  basemapButtons.appendChild(btn);
}

function setBasemap(id: string): void {
  BASEMAPS.forEach((b, i) => {
    map.setLayoutProperty(`basemap-${b.id}`, 'visibility', b.id === id ? 'visible' : 'none');
    basemapButtons.children[i].setAttribute('aria-pressed', String(b.id === id));
  });
  // Dark outlines vanish on imagery, so switch to a bright color there.
  const dark = BASEMAPS.find((b) => b.id === id)?.dark ?? false;
  map.setPaintProperty('parcels-outline', 'line-color', dark ? COLORS.parcelOnDark : COLORS.parcelOnLight);
  const label = dark ? LABEL_PAINT_DARK : LABEL_PAINT_LIGHT;
  map.setPaintProperty('owner-labels', 'text-color', label['text-color']);
  map.setPaintProperty('owner-labels', 'text-halo-color', label['text-halo-color']);
}

// ---- Owner names toggle ----------------------------------------------------

const ownerLabelsToggle = document.getElementById('owner-labels') as HTMLInputElement;
ownerLabelsToggle.checked = localStorage.getItem(OWNER_LABELS_KEY) !== 'off';
ownerLabelsToggle.addEventListener('change', () => {
  const on = ownerLabelsToggle.checked;
  map.setLayoutProperty('owner-labels', 'visibility', on ? 'visible' : 'none');
  localStorage.setItem(OWNER_LABELS_KEY, on ? 'on' : 'off');
});

// ---- Zoom hint -------------------------------------------------------------

const zoomHint = document.getElementById('zoom-hint') as HTMLButtonElement;
zoomHint.addEventListener('click', () => map.easeTo({ zoom: PARCEL_MIN_ZOOM + 0.5 }));
const updateZoomHint = () => {
  zoomHint.hidden = map.getZoom() >= PARCEL_MIN_ZOOM;
};
map.on('zoom', updateZoomHint);
updateZoomHint();

// ---- Parcel popup (reads vector tile properties) ---------------------------

function text(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  return String(value);
}

function definitionList(rows: [string, string | HTMLElement][]): HTMLDListElement {
  const dl = document.createElement('dl');
  for (const [label, value] of rows) {
    const dt = document.createElement('dt');
    dt.textContent = label;
    const dd = document.createElement('dd');
    if (typeof value === 'string') dd.textContent = value;
    else dd.appendChild(value);
    dl.append(dt, dd);
  }
  return dl;
}

function acres(value: unknown): string {
  return typeof value === 'number' ? value.toLocaleString(undefined, { maximumFractionDigits: 2 }) : text(value);
}

function parcelSection(f: MapGeoJSONFeature): HTMLElement {
  const p = f.properties;
  const section = document.createElement('section');

  const title = document.createElement('h3');
  title.textContent = text(p.owner_name_1);
  section.appendChild(title);

  const isPublic = p.likely_public === true || p.likely_public === 'true';
  const badge = document.createElement('span');
  badge.className = `badge ${isPublic ? 'badge-public' : 'badge-private'}`;
  badge.textContent = isPublic ? 'Likely public' : 'Private';

  const rows: [string, string | HTMLElement][] = [];
  if (p.owner_name_2) rows.push(['Owner 2', text(p.owner_name_2)]);
  rows.push(
    ['Acres', acres(p.gis_acres)],
    ['Parcel ID', text(p.parcel_id)],
    ['County', text(p.county_name)],
    ['Address', text(p.site_address)],
    ['Ownership', badge],
  );
  section.appendChild(definitionList(rows));
  return section;
}

function yesNo(value: unknown): string {
  if (value === true || value === 'true') return 'Yes';
  if (value === false || value === 'false') return 'No';
  return '—';
}

function dnrSection(f: MapGeoJSONFeature): HTMLElement {
  const p = f.properties;
  const overview = f.layer.id === 'dnr-overview-fill';
  const section = document.createElement('section');
  section.className = 'popup-dnr';

  const label = document.createElement('div');
  label.className = 'popup-kicker';
  label.textContent = 'DNR managed land';
  const title = document.createElement('h3');
  title.textContent = text(p.prop_name);
  section.append(label, title);

  const hunting = document.createElement('span');
  const huntingOk = p.hunting_allowed === true || p.hunting_allowed === 'true';
  hunting.className = `badge ${huntingOk ? 'badge-hunt' : 'badge-nohunt'}`;
  hunting.textContent = huntingOk ? 'Hunting allowed' : 'No hunting';

  const rows: [string, string | HTMLElement][] = [
    ['Interest', text(p.interest_type)],
    ['Hunting', hunting],
  ];
  if (!overview) {
    rows.push(
      ['Fishing', yesNo(p.fishing_allowed)],
      ['Trapping', yesNo(p.trapping_allowed)],
      ['Hiking etc.', yesNo(p.passive_use_allowed)],
      ['Tract acres', acres(p.gis_acres)],
    );
  } else {
    rows.push(['Acres', acres(p.gis_acres)]);
  }
  section.appendChild(definitionList(rows));

  const note = document.createElement('p');
  note.className = 'popup-note';
  note.textContent = overview
    ? 'Zoom in for fishing, trapping and tract details. Seasons and property rules still apply.'
    : 'From DNR records. Seasons and property-specific rules still apply.';
  section.appendChild(note);
  return section;
}

const popup = new Popup({ maxWidth: '300px' });
const CLICKABLE_LAYERS = ['parcels-hit', 'dnr-fill', 'dnr-overview-fill'];

function selectParcel(id: unknown): void {
  map.setFilter('parcels-selected', ['==', ['get', 'id'], typeof id === 'number' ? id : -1]);
}

/** Popup for whatever is drawn at lngLat. preferParcelId picks that parcel if several overlap. */
function showPopupAt(lngLat: LngLatLike, preferParcelId?: number): void {
  const features = map.queryRenderedFeatures(map.project(lngLat), { layers: CLICKABLE_LAYERS });
  const parcels = features.filter((f) => f.layer.id === 'parcels-hit');
  const parcel = parcels.find((f) => f.properties.id === preferParcelId) ?? parcels[0];
  const dnr = features.find((f) => f.layer.id === 'dnr-fill' || f.layer.id === 'dnr-overview-fill');
  if (!parcel && !dnr) {
    popup.remove();
    return;
  }
  const root = document.createElement('div');
  root.className = 'popup';
  if (parcel) root.appendChild(parcelSection(parcel));
  if (dnr) root.appendChild(dnrSection(dnr));
  selectParcel(parcel?.properties.id);
  popup.setLngLat(lngLat).setDOMContent(root).addTo(map);
}

map.on('click', (e) => {
  if (!isPlacingCamera()) showPopupAt(e.lngLat);
});

/** Zoom to a parcel from owner search, highlight it and open its popup. */
function goToParcel(p: ParcelResult): void {
  popup.remove();
  const [w, s, e, n] = p.bbox;
  const camera = map.cameraForBounds([[w, s], [e, n]], { padding: 60, maxZoom: 17 });
  // Parcels are only drawn from zoom 13, so very large parcels still zoom in that far.
  const zoom = Math.max(camera?.zoom ?? 15, PARCEL_MIN_ZOOM);
  map.once('moveend', () => {
    map.once('idle', () => showPopupAt(p.center, p.id));
  });
  map.flyTo({ center: camera?.center ?? p.center, zoom, bearing: 0, pitch: 0 });
}

popup.on('close', () => selectParcel(null));

for (const layer of CLICKABLE_LAYERS) {
  map.on('mouseenter', layer, () => {
    map.getCanvas().style.cursor = 'pointer';
  });
  map.on('mouseleave', layer, () => {
    map.getCanvas().style.cursor = '';
  });
}

// ---- Public land highlight ---------------------------------------------------

let outlineRequest: AbortController | null = null;

function setPropertyHighlight(geometry: MultiPolygon | null): void {
  const source = map.getSource<GeoJSONSource>('property-highlight');
  source?.setData({
    type: 'FeatureCollection',
    features: geometry ? [{ type: 'Feature', properties: {}, geometry }] : [],
  });
}

function clearPropertyHighlight(): void {
  outlineRequest?.abort();
  setPropertyHighlight(null);
}

/** Zoom to a DNR property and outline it (the outline comes from the public-land service). */
function goToProperty(p: PropertySummary): void {
  popup.remove();
  clearPropertyHighlight();
  const [w, s, e, n] = p.bbox;
  map.fitBounds([[w, s], [e, n]], { padding: 50, maxZoom: 15, bearing: 0, pitch: 0 });
  outlineRequest = new AbortController();
  propertyOutline(p.id, outlineRequest.signal)
    .then(setPropertyHighlight)
    .catch((err: Error) => {
      if (err.name !== 'AbortError') console.error('[public-land]', err.message);
    });
}

// ---- Search, county menu, coordinates, panel --------------------------------

const searchMarker = new Marker({ color: '#e8590c' });

setupSearch(
  map,
  document.getElementById('search') as HTMLFormElement,
  document.getElementById('search-input') as HTMLInputElement,
  document.getElementById('search-results') as HTMLUListElement,
  {
    onCoordinates: (lngLat) => {
      searchMarker.setLngLat(lngLat).addTo(map);
      map.flyTo({ center: lngLat, zoom: Math.max(map.getZoom(), 15) });
    },
    onParcel: goToParcel,
    onProperty: goToProperty,
  },
);

setupNearby(
  map,
  document.getElementById('nearby') as HTMLFormElement,
  document.getElementById('nearby-activity') as HTMLSelectElement,
  document.getElementById('nearby-radius') as HTMLSelectElement,
  document.getElementById('nearby-results') as HTMLUListElement,
  goToProperty,
);

setupCameras(
  map,
  document.getElementById('camera-add') as HTMLButtonElement,
  document.getElementById('camera-hint') as HTMLElement,
  document.getElementById('camera-list') as HTMLUListElement,
);

void setupCountyMenu(map, document.getElementById('county-select') as HTMLSelectElement);

// ---- Account -------------------------------------------------------------------

// The ⋮ menu in the panel header: who's signed in, usage stats (admins), sign out.
const accountButton = document.getElementById('account-btn') as HTMLButtonElement;
const accountMenu = document.getElementById('account-menu')!;
document.getElementById('account-email')!.textContent =
  session.user.role === 'admin' ? `${session.user.email} · admin` : session.user.email;
const setMenu = (open: boolean) => {
  accountMenu.hidden = !open;
  accountButton.setAttribute('aria-expanded', String(open));
};
accountButton.addEventListener('click', (e) => {
  e.stopPropagation();
  setMenu(accountMenu.hidden !== false);
});
accountMenu.addEventListener('click', (e) => {
  if ((e.target as HTMLElement).closest('button')) setMenu(false); // a choice was made
});
document.addEventListener('click', (e) => {
  if (!accountMenu.hidden && !accountMenu.contains(e.target as Node)) setMenu(false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !accountMenu.hidden) {
    setMenu(false);
    accountButton.focus();
  }
});
document.getElementById('sign-out')!.addEventListener('click', signOut);
if (session.user.role === 'admin') setupAdminStats(document.getElementById('admin-stats') as HTMLButtonElement);

// Panel groups (Public land nearby, Trail cameras, Map, Legend) remember whether they're open.
const GROUPS_KEY = 'badgerland.panelGroups';
const groupState: Record<string, boolean> = JSON.parse(localStorage.getItem(GROUPS_KEY) ?? '{}');
for (const group of document.querySelectorAll<HTMLDetailsElement>('details.group')) {
  const name = group.dataset.group!;
  if (name in groupState) group.open = groupState[name];
  group.addEventListener('toggle', () => {
    groupState[name] = group.open;
    localStorage.setItem(GROUPS_KEY, JSON.stringify(groupState));
  });
}

const coords = document.getElementById('coords')!;
map.on('mousemove', (e) => {
  coords.textContent = formatLngLat(e.lngLat.lng, e.lngLat.lat);
});
map.on('mouseout', () => {
  coords.textContent = '';
});
// Click the readout to copy the coordinates of the last clicked map point.
let lastClick = '';
map.on('click', (e) => {
  lastClick = formatLngLat(e.lngLat.lng, e.lngLat.lat);
});
coords.addEventListener('click', () => {
  if (lastClick) void navigator.clipboard?.writeText(lastClick);
});

const panelToggle = document.getElementById('panel-toggle') as HTMLButtonElement;
const panelBody = document.getElementById('panel-body')!;
panelToggle.addEventListener('click', () => {
  const open = panelBody.hidden;
  panelBody.hidden = !open;
  panelToggle.setAttribute('aria-expanded', String(open));
  panelToggle.title = open ? 'Hide panel' : 'Show panel';
});
