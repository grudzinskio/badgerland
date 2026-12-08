// "Trail cam photo": send a photo to the wildlife service, which asks Amazon
// Rekognition what animals are in it; show them outlined on the photo.
import { ApiError, apiJson } from './session';

type Box = { left: number; top: number; width: number; height: number };
type Animal = { name: string; confidence: number; count: number; boxes: Box[] };
type Identification = {
  animals: Animal[];
  labels: { name: string; confidence: number }[];
  photos_left_today: number;
};

const MAX_BYTES = 5 * 1024 * 1024; // Rekognition's limit
const MAX_SIDE = 1920; // big photos are scaled down to this before upload

/** JPEG/PNG under the limit as-is; anything else is redrawn as a smaller JPEG. */
async function preparePhoto(file: File): Promise<Blob> {
  const supported = file.type === 'image/jpeg' || file.type === 'image/png';
  if (supported && file.size <= MAX_BYTES) return file;
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not read the photo'))), 'image/jpeg', 0.85),
  );
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

export function setupWildlife(input: HTMLInputElement, result: HTMLElement): void {
  let objectUrl: string | null = null;

  const close = () => {
    result.hidden = true;
    result.replaceChildren();
    input.value = '';
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  };

  const head = (title: string): HTMLElement => {
    const row = el('div', 'results-head');
    const x = el('button', 'results-close', '×');
    x.type = 'button';
    x.title = 'Close';
    x.setAttribute('aria-label', 'Close photo results');
    x.addEventListener('click', close);
    row.append(el('span', undefined, title), x);
    return row;
  };

  result.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') close();
  });

  input.addEventListener('change', async () => {
    const file = input.files?.[0];
    if (!file) return;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(file);

    const frame = el('div', 'photo-frame');
    const img = el('img');
    img.src = objectUrl;
    img.alt = 'Your trail-camera photo';
    frame.append(img);
    const status = el('p', 'photo-status muted', 'Identifying…');
    result.replaceChildren(head('Trail cam photo'), frame, status);
    result.hidden = false;

    try {
      const photo = await preparePhoto(file);
      const found = await apiJson<Identification>('/api/wildlife/identify', {
        method: 'POST',
        headers: { 'Content-Type': photo.type || 'image/jpeg' },
        body: photo,
      });

      for (const animal of found.animals) {
        for (const b of animal.boxes) {
          const box = el('div', 'photo-box');
          Object.assign(box.style, {
            left: `${b.left * 100}%`,
            top: `${b.top * 100}%`,
            width: `${b.width * 100}%`,
            height: `${b.height * 100}%`,
          });
          box.append(el('span', undefined, animal.name));
          frame.append(box);
        }
      }

      // The best guess, and any other animal outlined in the photo, are "seen"; the
      // rest are the model's other guesses for the same animal (Deer vs Elk).
      const seen = found.animals.filter((a, i) => i === 0 || a.count > 0);
      const guesses = found.animals.filter((a) => !seen.includes(a));
      const pct = (a: Animal) => `${Math.round(a.confidence)}%`;

      const list = el('ul', 'photo-animals');
      if (seen.length === 0) {
        list.append(el('li', 'muted', 'No animals found in this photo.'));
      }
      for (const a of seen) {
        const li = el('li');
        const many = a.count > 1 ? ` · ${a.count} in the photo` : '';
        li.append(el('strong', undefined, a.name), el('span', 'muted', ` ${pct(a)}${many}`));
        list.append(li);
      }
      if (guesses.length) {
        list.append(el('li', 'muted', `Other guesses: ${guesses.map((a) => `${a.name} ${pct(a)}`).join(', ')}`));
      }
      const animalNames = new Set(found.animals.map((a) => a.name));
      const other = found.labels
        .filter((l) => !animalNames.has(l.name) && !['Animal', 'Mammal', 'Wildlife'].includes(l.name))
        .slice(0, 6)
        .map((l) => l.name);
      const footer = el(
        'p',
        'photo-status muted',
        `${other.length ? `Also in the photo: ${other.join(', ')}. ` : ''}Identified by Amazon Rekognition · ${found.photos_left_today} photos left today.`,
      );
      status.replaceWith(list, footer);
    } catch (err) {
      status.textContent =
        err instanceof ApiError ? err.detail : err instanceof Error ? err.message : 'Could not identify the photo.';
      status.classList.add('photo-error');
    }
  });
}
