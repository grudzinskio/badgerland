// Client for the parcel service (services/parcel). See its /docs page for the API.

const PARCEL_API_URL = (import.meta.env.VITE_PARCEL_API_URL ?? 'http://localhost:8001').replace(/\/$/, '');

export type ParcelResult = {
  id: number;
  parcel_id: string | null;
  owner_name_1: string | null;
  owner_name_2: string | null;
  site_address: string | null;
  county_name: string | null;
  gis_acres: number | null;
  likely_public: boolean;
  center: [number, number];
  bbox: [number, number, number, number];
};

export type ParcelSearch = { results: ParcelResult[]; has_more: boolean };

/** True when the service would accept the query (it needs a word of 3+ characters). */
export function isParcelQuery(query: string): boolean {
  return query.trim().length >= 3 && query.split(/[\s,]+/).some((w) => w.length >= 3);
}

export async function searchParcels(query: string, signal: AbortSignal, limit = 8): Promise<ParcelSearch> {
  const params = new URLSearchParams({ q: query.trim(), limit: String(limit) });
  const res = await fetch(`${PARCEL_API_URL}/parcels/search?${params}`, { signal });
  if (!res.ok) throw new Error(`parcel search failed (${res.status})`);
  return (await res.json()) as ParcelSearch;
}
