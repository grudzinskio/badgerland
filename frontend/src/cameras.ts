// Trail cameras: camera icons on the map. Place one, drag it to move it, click it to
// upload photos; the wildlife service has Amazon Rekognition find the animals in each
// photo and keeps the photos with the camera. Every user sees only their own cameras.
import { Marker, Popup, type Map } from 'maplibre-gl';
import { ApiError, apiFetch, apiJson } from './session';
import { el, photoView, preparePhoto, type Identification } from './photo-view';

type Camera = {
  id: number;
  name: string;
  lon: number;
  lat: number;
  photo_count: number;
  last_photo_at: string | null;
  last_animal: string | null;
};
type Photo = Identification & { id: number; camera_id: number; uploaded_at: string };
type Uploaded = Photo & { photos_left_today: number };

const API = '/api/wildlife';
const MAX_FILES = 10; // per upload, to keep a slip of the mouse from sending a whole SD card
const STRIP = 24; // thumbnails shown per camera

const CAMERA_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2"
  stroke-linejoin="round"><rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7l1.5-3h5L16 7"/>
  <circle cx="12" cy="13.5" r="3.5"/></svg>`;

let placing = false;
/** True while the next map click places a camera (the parcel popup stays closed then). */
export function isPlacingCamera(): boolean {
  return placing;
}

function message(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  return err instanceof Error ? err.message : 'Something went wrong';
}

function summary(c: Camera): string {
  if (c.photo_count === 0) return 'No photos yet';
  const photos = `${c.photo_count} photo${c.photo_count === 1 ? '' : 's'}`;
  return c.last_animal ? `${photos} · last seen: ${c.last_animal}` : photos;
}

// Photos come from the API with the session's token, so they are fetched and shown
// from blob: URLs, kept for the page's lifetime.
const imageUrls = new globalThis.Map<number, Promise<string>>();
function imageUrl(photoId: number): Promise<string> {
  let url = imageUrls.get(photoId);
  if (!url) {
    url = apiFetch(`${API}/photos/${photoId}/image`)
      .then((r) => r.blob())
      .then((b) => URL.createObjectURL(b));
    url.catch(() => imageUrls.delete(photoId));
    imageUrls.set(photoId, url);
  }
  return url;
}

export function setupCameras(map: Map, addButton: HTMLButtonElement, hint: HTMLElement, list: HTMLUListElement): void {
  const markers = new globalThis.Map<number, { camera: Camera; marker: Marker }>();
  const popup = new Popup({ maxWidth: '320px', offset: 20, className: 'camera-popup-wrap', focusAfterOpen: false });
  let openCameraId: number | null = null;
  popup.on('close', () => {
    openCameraId = null;
  });

  /** Pan the map so the whole popup is on screen (it grows when a photo loads). */
  const keepInView = () => {
    const box = popup.getElement()?.getBoundingClientRect();
    const mapBox = map.getContainer().getBoundingClientRect();
    if (!box) return;
    const margin = 12;
    let dy = 0;
    if (box.top < mapBox.top + margin) dy = box.top - mapBox.top - margin;
    else if (box.bottom > mapBox.bottom - margin) dy = Math.min(box.bottom - mapBox.bottom + margin, box.top - mapBox.top - margin);
    if (dy !== 0) map.panBy([0, dy], { duration: 300 });
  };

  // ---- the list in the side panel ---------------------------------------------------

  const renderList = () => {
    const cams = [...markers.values()].map((m) => m.camera);
    if (cams.length === 0) {
      list.replaceChildren(el('li', 'muted', 'No cameras yet.'));
      return;
    }
    list.replaceChildren(
      ...cams.map((c) => {
        const li = el('li');
        const btn = el('button');
        btn.type = 'button';
        btn.append(el('span', undefined, c.name), el('small', undefined, summary(c)));
        btn.addEventListener('click', () => {
          map.flyTo({ center: [c.lon, c.lat], zoom: Math.max(map.getZoom(), 15) });
          openPopup(c.id);
        });
        li.append(btn);
        return li;
      }),
    );
  };

  // ---- markers ----------------------------------------------------------------------

  const upsert = (camera: Camera) => {
    const existing = markers.get(camera.id);
    if (existing) {
      existing.camera = camera;
      existing.marker.setLngLat([camera.lon, camera.lat]);
      existing.marker.getElement().title = camera.name;
      return;
    }
    const elem = el('div', 'camera-marker');
    elem.innerHTML = CAMERA_ICON;
    elem.title = camera.name;
    elem.setAttribute('role', 'button');
    elem.setAttribute('aria-label', `Camera ${camera.name}`);
    // Clicks on the icon are for the camera, not the parcel underneath.
    elem.addEventListener('click', (e) => {
      e.stopPropagation();
      openPopup(camera.id);
    });
    const marker = new Marker({ element: elem, draggable: true }).setLngLat([camera.lon, camera.lat]).addTo(map);
    marker.on('dragend', async () => {
      const { lng, lat } = marker.getLngLat();
      try {
        const moved = await apiJson<Camera>(`${API}/cameras/${camera.id}`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ lon: lng, lat }),
        });
        upsert(moved);
        if (openCameraId === moved.id) popup.setLngLat([moved.lon, moved.lat]);
      } catch (err) {
        const c = markers.get(camera.id)!.camera;
        marker.setLngLat([c.lon, c.lat]); // put it back
        alert(`Couldn't move the camera: ${message(err)}`);
      }
    });
    markers.set(camera.id, { camera, marker });
  };

  const refresh = async () => {
    try {
      const cams = await apiJson<Camera[]>(`${API}/cameras`);
      for (const c of cams) upsert(c);
      for (const id of [...markers.keys()]) {
        if (!cams.some((c) => c.id === id)) {
          markers.get(id)!.marker.remove();
          markers.delete(id);
        }
      }
      renderList();
    } catch (err) {
      list.replaceChildren(el('li', 'muted', `Cameras unavailable: ${message(err)}`));
    }
  };

  // ---- placing a camera -------------------------------------------------------------

  const stopPlacing = () => {
    placing = false;
    hint.hidden = true;
    addButton.classList.remove('active');
    map.getCanvas().style.cursor = '';
  };

  addButton.addEventListener('click', () => {
    if (placing) {
      stopPlacing();
      return;
    }
    placing = true;
    hint.hidden = false;
    addButton.classList.add('active');
    map.getCanvas().style.cursor = 'crosshair';
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && placing) stopPlacing();
  });

  map.on('click', async (e) => {
    if (!placing) return;
    stopPlacing();
    try {
      const camera = await apiJson<Camera>(`${API}/cameras`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: `Camera ${markers.size + 1}`, lon: e.lngLat.lng, lat: e.lngLat.lat }),
      });
      upsert(camera);
      renderList();
      openPopup(camera.id);
    } catch (err) {
      alert(`Couldn't place the camera: ${message(err)}`);
    }
  });

  // ---- the camera's popup -----------------------------------------------------------

  async function openPopup(cameraId: number): Promise<void> {
    const entry = markers.get(cameraId);
    if (!entry) return;
    const camera = entry.camera;

    const root = el('div', 'camera-popup');
    const head = el('div', 'camera-head');
    const name = el('strong', 'camera-name', camera.name);
    const rename = el('button', 'camera-icon-btn', '✎');
    rename.type = 'button';
    rename.title = 'Rename';
    const remove = el('button', 'camera-icon-btn', '🗑');
    remove.type = 'button';
    remove.title = 'Delete camera';
    head.append(name, rename, remove);

    const info = el('div', 'camera-info muted', summary(camera));
    const pick = el('label', 'photo-pick');
    const input = el('input');
    input.type = 'file';
    input.accept = 'image/jpeg,image/png,image/webp';
    input.multiple = true;
    pick.append(input, el('span', undefined, 'Upload photos…'));
    const status = el('p', 'photo-status muted');
    status.hidden = true;
    const view = el('div', 'camera-view');
    const strip = el('div', 'photo-strip');
    root.append(head, info, pick, status, view, strip);
    popup.setLngLat([camera.lon, camera.lat]).setDOMContent(root).addTo(map);
    openCameraId = cameraId; // after addTo: re-opening the popup fires 'close' for the previous camera

    let photos: Photo[] = [];

    const show = async (photo: Photo) => {
      for (const t of strip.children) t.classList.toggle('selected', (t as HTMLElement).dataset.id === String(photo.id));
      const when = new Date(photo.uploaded_at).toLocaleString();
      const del = el('button', 'camera-link', 'Delete photo');
      del.type = 'button';
      del.addEventListener('click', async () => {
        if (!confirm('Delete this photo?')) return;
        try {
          await apiFetch(`${API}/photos/${photo.id}`, { method: 'DELETE' });
          photos = photos.filter((p) => p.id !== photo.id);
          renderStrip();
          view.replaceChildren();
          if (photos[0]) void show(photos[0]);
          void refresh();
        } catch (err) {
          alert(message(err));
        }
      });
      try {
        const src = await imageUrl(photo.id);
        const v = photoView(src, photo, `Uploaded ${when}.`);
        v.append(del);
        view.replaceChildren(v);
        const img = v.querySelector('img');
        if (img && !img.complete) await new Promise((r) => img.addEventListener('load', r, { once: true }));
        keepInView();
      } catch (err) {
        view.replaceChildren(el('p', 'photo-status photo-error', message(err)));
      }
    };

    const renderStrip = () => {
      strip.replaceChildren(
        ...photos.slice(0, STRIP).map((p) => {
          const t = el('button', 'photo-thumb');
          t.type = 'button';
          t.dataset.id = String(p.id);
          t.title = p.animals[0]?.name ?? 'No animals';
          const img = el('img');
          img.alt = t.title;
          void imageUrl(p.id).then((u) => (img.src = u)).catch(() => undefined);
          t.append(img, el('span', undefined, p.animals[0]?.name ?? '—'));
          t.addEventListener('click', () => void show(p));
          return t;
        }),
      );
    };

    rename.addEventListener('click', () => {
      const field = el('input', 'camera-rename');
      field.value = camera.name;
      field.maxLength = 60;
      name.replaceWith(field);
      field.focus();
      field.select();
      const save = async () => {
        const value = field.value.trim();
        if (!value || value === camera.name) {
          field.replaceWith(name);
          return;
        }
        try {
          const updated = await apiJson<Camera>(`${API}/cameras/${camera.id}`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: value }),
          });
          upsert(updated);
          camera.name = updated.name;
          name.textContent = updated.name;
          renderList();
        } catch (err) {
          alert(message(err));
        }
        field.replaceWith(name);
      };
      field.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') void save();
        if (e.key === 'Escape') field.replaceWith(name);
      });
      field.addEventListener('blur', () => void save(), { once: true });
    });

    remove.addEventListener('click', async () => {
      const n = markers.get(camera.id)?.camera.photo_count ?? 0;
      if (!confirm(`Delete ${camera.name}${n ? ` and its ${n} photo${n === 1 ? '' : 's'}` : ''}?`)) return;
      try {
        await apiFetch(`${API}/cameras/${camera.id}`, { method: 'DELETE' });
        popup.remove();
        await refresh();
      } catch (err) {
        alert(message(err));
      }
    });

    input.addEventListener('change', async () => {
      const files = [...(input.files ?? [])].slice(0, MAX_FILES);
      input.value = '';
      if (files.length === 0) return;
      status.hidden = false;
      status.classList.remove('photo-error');
      for (const [i, file] of files.entries()) {
        status.textContent =
          files.length > 1 ? `Identifying photo ${i + 1} of ${files.length}…` : 'Identifying animals…';
        try {
          const blob = await preparePhoto(file);
          const photo = await apiJson<Uploaded>(`${API}/cameras/${camera.id}/photos`, {
            method: 'POST',
            headers: { 'Content-Type': blob.type || 'image/jpeg' },
            body: blob,
          });
          imageUrls.set(photo.id, Promise.resolve(URL.createObjectURL(blob)));
          photos.unshift(photo);
          renderStrip();
          await show(photo);
          status.textContent = `Identified by Amazon Rekognition · ${photo.photos_left_today} photos left today.`;
        } catch (err) {
          status.textContent = `${file.name}: ${message(err)}`;
          status.classList.add('photo-error');
          if (err instanceof ApiError && err.status === 429) break; // out of photos for now
        }
      }
      await refresh();
      info.textContent = summary(markers.get(camera.id)?.camera ?? camera);
    });

    try {
      photos = await apiJson<Photo[]>(`${API}/cameras/${camera.id}/photos`);
      if (openCameraId !== cameraId) return;
      renderStrip();
      if (photos[0]) await show(photos[0]);
      else keepInView();
    } catch (err) {
      view.replaceChildren(el('p', 'photo-status photo-error', message(err)));
    }
  }

  void refresh();
}
