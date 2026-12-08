// A trail-camera photo with the animals Rekognition found outlined on it, and the list
// of what it saw. Used by the camera popups (cameras.ts).

export type Box = { left: number; top: number; width: number; height: number };
export type Animal = { name: string; confidence: number; count: number; boxes: Box[] };
export type Label = { name: string; confidence: number };
export type Identification = { animals: Animal[]; labels: Label[] };

const MAX_BYTES = 1.5 * 1024 * 1024; // smaller photos are sent as they are
const MAX_SIDE = 1600; // bigger ones are scaled down to this first (Rekognition's limit is 5 MB)

/** A JPEG/PNG small enough to send and store; anything else is redrawn as a JPEG. */
export async function preparePhoto(file: File): Promise<Blob> {
  const supported = file.type === 'image/jpeg' || file.type === 'image/png';
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  if (supported && file.size <= MAX_BYTES && scale === 1) {
    bitmap.close();
    return file;
  }
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not read the photo'))), 'image/jpeg', 0.85),
  );
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** The photo with outlines and labels, then the animals list and the rest of the scene. */
export function photoView(src: string, found: Identification, footer?: string): HTMLElement {
  const root = el('div', 'photo-view');
  const frame = el('div', 'photo-frame');
  const img = el('img');
  img.src = src;
  img.alt = found.animals[0] ? `Trail-camera photo: ${found.animals[0].name}` : 'Trail-camera photo';
  frame.append(img);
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

  // The best guess, and any other animal outlined in the photo, are "seen"; the rest
  // are the model's other guesses for the same animal (Deer vs Elk).
  const seen = found.animals.filter((a, i) => i === 0 || a.count > 0);
  const guesses = found.animals.filter((a) => !seen.includes(a));
  const pct = (a: Animal) => `${Math.round(a.confidence)}%`;
  const list = el('ul', 'photo-animals');
  if (seen.length === 0) list.append(el('li', 'muted', 'No animals in this photo.'));
  for (const a of seen) {
    const li = el('li');
    const many = a.count > 1 ? ` · ${a.count} in the photo` : '';
    li.append(el('strong', undefined, a.name), el('span', 'muted', ` ${pct(a)}${many}`));
    list.append(li);
  }
  if (guesses.length) {
    list.append(el('li', 'muted', `Other guesses: ${guesses.map((a) => `${a.name} ${pct(a)}`).join(', ')}`));
  }
  const names = new Set(found.animals.map((a) => a.name));
  const scene = found.labels
    .filter((l) => !names.has(l.name) && !['Animal', 'Mammal', 'Wildlife'].includes(l.name))
    .slice(0, 6)
    .map((l) => l.name);
  const note = [scene.length ? `Also in the photo: ${scene.join(', ')}.` : '', footer ?? ''].filter(Boolean).join(' ');
  root.append(frame, list);
  if (note) root.append(el('p', 'photo-status muted', note));
  return root;
}
