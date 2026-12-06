// Navigation helpers: owner/place/coordinate search, jump-to-county, cursor coordinates.
import type { LngLatBoundsLike, Map } from 'maplibre-gl';
import { isParcelQuery, searchParcels, type ParcelResult } from './parcel-api';
import { searchProperties, type PropertySummary } from './public-land-api';
import { formatAcres } from './nearby';

type Bbox = [number, number, number, number];

const WI_VIEWBOX = '-92.9,47.31,-86.25,42.48'; // left,top,right,bottom for Nominatim

// ---- Coordinates -----------------------------------------------------------

/**
 * Parse decimal coordinates such as "45.95, -89.52", "45.95N 89.52W" or "-89.52 45.95".
 * Returns [lon, lat] or null. Order: a value beyond ±90, or the only negative value,
 * is the longitude (this is a Wisconsin map: north latitude, west longitude);
 * otherwise "lat, lon" is assumed, as in Google Maps. A bare 86–93 longitude
 * ("46 89.5") is taken as west.
 */
export function parseCoordinates(input: string): [number, number] | null {
  if (!/^[\s\d.,°NSEWnsew-]+$/.test(input)) return null;
  const nums = input.match(/-?\d+(?:\.\d+)?/g);
  if (!nums || nums.length !== 2) return null;
  const [a, b] = nums.map(Number);
  const aIsLon = Math.abs(a) > 90 || (a < 0 && b >= 0);
  let [lat, lon] = aIsLon ? [b, a] : [a, b];
  if (lon > 0 && (/w/i.test(input) || (lon >= 86 && lon <= 93))) lon = -lon;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return [lon, lat];
}

export function formatLngLat(lng: number, lat: number): string {
  return `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
}

// ---- Place search (OpenStreetMap Nominatim, free, no key) -------------------

type NominatimResult = { display_name: string; lat: string; lon: string; boundingbox: [string, string, string, string] };

async function geocode(query: string, signal: AbortSignal): Promise<NominatimResult[]> {
  const params = new URLSearchParams({
    q: query,
    format: 'jsonv2',
    countrycodes: 'us',
    viewbox: WI_VIEWBOX,
    bounded: '1',
    limit: '6',
  });
  const res = await fetch(`https://nominatim.openstreetmap.org/search?${params}`, { signal });
  if (!res.ok) throw new Error(`search failed (${res.status})`);
  return (await res.json()) as NominatimResult[];
}

export function setupSearch(
  map: Map,
  form: HTMLFormElement,
  input: HTMLInputElement,
  results: HTMLUListElement,
  handlers: {
    onCoordinates: (lngLat: [number, number]) => void;
    onParcel: (parcel: ParcelResult) => void;
    onProperty: (property: PropertySummary) => void;
  },
): void {
  let controller: AbortController | null = null;

  const message = (msg: string): HTMLLIElement => {
    const li = document.createElement('li');
    li.className = 'muted';
    li.textContent = msg;
    return li;
  };
  const heading = (title: string): HTMLLIElement => {
    const li = document.createElement('li');
    li.className = 'group';
    li.textContent = title;
    return li;
  };
  const choice = (label: string, detail: string, onPick: () => void): HTMLLIElement => {
    const li = document.createElement('li');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = label;
    if (detail) {
      const small = document.createElement('small');
      small.textContent = detail;
      btn.appendChild(small);
    }
    btn.addEventListener('click', () => {
      onPick();
      results.hidden = true;
    });
    li.appendChild(btn);
    return li;
  };
  const show = (items: HTMLLIElement[]) => {
    results.replaceChildren(...items);
    results.hidden = false;
  };

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const query = input.value.trim();
    if (!query) return;

    const coords = parseCoordinates(query);
    if (coords) {
      results.hidden = true;
      handlers.onCoordinates(coords);
      return;
    }

    // Nominatim's usage policy: no autocomplete, at most one request per second.
    // Searching only on submit keeps us well inside that.
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;
    show([message('Searching…')]);

    const searchable = isParcelQuery(query); // both services need a word of 3+ characters
    const [properties, parcels, places] = await Promise.allSettled([
      searchable ? searchProperties(query, signal) : Promise.resolve(null),
      searchable ? searchParcels(query, signal) : Promise.resolve(null),
      geocode(query, signal),
    ]);
    if (signal.aborted) return;

    const items: HTMLLIElement[] = [];
    if (properties.status === 'fulfilled' && properties.value && properties.value.results.length > 0) {
      items.push(heading('Public land'));
      for (const p of properties.value.results) {
        const detail = [p.admin_program, `${formatAcres(p.gis_acres ?? 0)} acres`].filter(Boolean).join(' · ');
        items.push(choice(p.name, detail, () => handlers.onProperty(p)));
      }
    }
    if (parcels.status === 'fulfilled' && parcels.value && parcels.value.results.length > 0) {
      items.push(heading('Parcels'));
      for (const p of parcels.value.results) {
        const owner = p.owner_name_1 ?? '(no owner listed)';
        const detail = [p.site_address, p.county_name && `${p.county_name} Co.`].filter(Boolean).join(' · ');
        items.push(choice(owner, detail, () => handlers.onParcel(p)));
      }
      if (parcels.value.has_more) items.push(message('More parcels match; add words to narrow it down.'));
    }
    if (places.status === 'fulfilled' && places.value.length > 0) {
      items.push(heading('Places'));
      for (const r of places.value) {
        items.push(
          choice(r.display_name.replace(/, United States$/, ''), '', () => {
            const [s, n, w, ea] = r.boundingbox.map(Number);
            map.fitBounds([[w, s], [ea, n]], { padding: 40, maxZoom: 15 });
          }),
        );
      }
    }
    if (items.length === 0) items.push(message('No public land, parcels or places found in Wisconsin.'));
    if (properties.status === 'rejected') items.push(message('Public-land search is unavailable (is the public-land service running?).'));
    if (parcels.status === 'rejected') items.push(message('Owner search is unavailable (is the parcel service running?).'));
    if (places.status === 'rejected') items.push(message('Place search is unavailable right now.'));
    show(items);
  });

  input.addEventListener('input', () => {
    if (!input.value.trim()) results.hidden = true;
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      results.hidden = true;
      input.blur();
    }
  });
}

// ---- Jump to county --------------------------------------------------------

type County = { name: string; bbox: Bbox; parcels: number };

/** Fill the county menu from counties.json (written by scripts/export-county-index.sh). */
export async function setupCountyMenu(map: Map, select: HTMLSelectElement): Promise<void> {
  let counties: County[] = [];
  try {
    const res = await fetch(`${import.meta.env.BASE_URL}counties.json`, { cache: 'no-cache' });
    if (res.ok) counties = (await res.json()) as County[];
  } catch {
    // No index yet: leave the menu hidden.
  }
  if (counties.length === 0) return;

  for (const c of counties) {
    const opt = document.createElement('option');
    opt.value = c.name;
    opt.textContent = c.name;
    select.appendChild(opt);
  }
  select.closest('section')!.hidden = false;

  select.addEventListener('change', () => {
    const c = counties.find((x) => x.name === select.value);
    if (!c) return;
    const [w, s, e, n] = c.bbox;
    const bounds: LngLatBoundsLike = [[w, s], [e, n]];
    map.fitBounds(bounds, { padding: 30 });
    select.selectedIndex = 0;
  });
}
