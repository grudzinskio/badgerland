// "Public land nearby": DNR properties around the map center, from the public-land service.
import type { Map } from 'maplibre-gl';
import { activityAcres, nearbyProperties, type Activity, type PropertySummary } from './public-land-api';

const KM_PER_MILE = 1.609344;

export function formatAcres(acres: number): string {
  return acres >= 10 ? Math.round(acres).toLocaleString() : acres.toFixed(1);
}

export function setupNearby(
  map: Map,
  form: HTMLFormElement,
  activitySelect: HTMLSelectElement,
  radiusSelect: HTMLSelectElement,
  results: HTMLUListElement,
  onProperty: (p: PropertySummary) => void,
): void {
  let controller: AbortController | null = null;

  const message = (msg: string): HTMLLIElement => {
    const li = document.createElement('li');
    li.className = 'muted';
    li.textContent = msg;
    return li;
  };

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    controller?.abort();
    controller = new AbortController();
    const { signal } = controller;

    const activity = (activitySelect.value || null) as Activity | null;
    const radiusMiles = Number(radiusSelect.value);
    const center = map.getCenter();
    results.replaceChildren(message('Searching…'));
    results.hidden = false;

    try {
      const found = await nearbyProperties([center.lng, center.lat], radiusMiles * KM_PER_MILE, activity, signal);
      if (found.results.length === 0) {
        results.replaceChildren(message(`No DNR land within ${radiusMiles} miles of the map center.`));
        return;
      }
      const what = activity === 'passive_use' ? 'open to the public' : activity ? `open to ${activity}` : 'total';
      const items = found.results.map((p) => {
        const li = document.createElement('li');
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.textContent = p.name;
        const small = document.createElement('small');
        const miles = p.distance_km / KM_PER_MILE;
        const distance = miles < 0.05 ? 'here' : `${miles < 10 ? miles.toFixed(1) : Math.round(miles)} mi`;
        small.textContent = `${distance} · ${formatAcres(activityAcres(p, activity))} acres ${what}`;
        btn.appendChild(small);
        btn.addEventListener('click', () => onProperty(p));
        li.appendChild(btn);
        return li;
      });
      if (found.has_more) items.push(message('Showing the nearest 15.'));
      results.replaceChildren(...items);
    } catch (err) {
      if ((err as Error).name === 'AbortError') return;
      results.replaceChildren(message('Public-land search is unavailable (is the public-land service running?).'));
    }
  });
}
