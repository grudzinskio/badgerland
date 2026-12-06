// Client for the public-land service (services/public-land). See its /docs page for the API.

const PUBLIC_LAND_API_URL = (import.meta.env.VITE_PUBLIC_LAND_API_URL ?? 'http://localhost:8002').replace(/\/$/, '');

export type MultiPolygon = { type: 'MultiPolygon'; coordinates: number[][][][] };

export type Activity = 'hunting' | 'fishing' | 'trapping' | 'passive_use';

export type PropertySummary = {
  id: number;
  name: string;
  admin_program: string | null;
  parcels: number;
  gis_acres: number | null;
  hunting_acres: number;
  fishing_acres: number;
  trapping_acres: number;
  passive_use_acres: number;
  center: [number, number];
  bbox: [number, number, number, number];
};

export type NearbyProperty = PropertySummary & { distance_km: number };

async function get<T>(path: string, params: Record<string, string>, signal: AbortSignal): Promise<T> {
  const res = await fetch(`${PUBLIC_LAND_API_URL}${path}?${new URLSearchParams(params)}`, { signal });
  if (!res.ok) throw new Error(`public-land ${path} failed (${res.status})`);
  return (await res.json()) as T;
}

export async function searchProperties(query: string, signal: AbortSignal, limit = 5) {
  return get<{ results: PropertySummary[]; has_more: boolean }>(
    '/properties/search',
    { q: query.trim(), limit: String(limit) },
    signal,
  );
}

export async function nearbyProperties(
  lngLat: [number, number],
  radiusKm: number,
  activity: Activity | null,
  signal: AbortSignal,
  limit = 15,
) {
  const params: Record<string, string> = {
    lon: lngLat[0].toFixed(6),
    lat: lngLat[1].toFixed(6),
    radius_km: String(radiusKm),
    limit: String(limit),
  };
  if (activity) params.activity = activity;
  return get<{ results: NearbyProperty[]; has_more: boolean }>('/properties/nearby', params, signal);
}

/** The property's merged outline (simplified to ~10 m). */
export async function propertyOutline(id: number, signal: AbortSignal): Promise<MultiPolygon | null> {
  const p = await get<{ geometry: MultiPolygon | null }>(`/properties/${id}`, { geometry: 'true' }, signal);
  return p.geometry;
}

/** Acres of the property open to the activity (all acres when no activity is chosen). */
export function activityAcres(p: PropertySummary, activity: Activity | null): number {
  if (!activity) return p.gis_acres ?? 0;
  return p[`${activity}_acres`];
}
