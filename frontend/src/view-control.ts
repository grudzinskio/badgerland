// Map control with explicit buttons for the view: reset, rotate, tilt, north-up.
// Mouse/touch rotate and tilt gestures are turned off in main.ts, so these
// buttons are the only way to angle the map (no more accidental tilting).
import type { IControl, LngLatBoundsLike, Map } from 'maplibre-gl';

const ROTATE_STEP = 15; // degrees per click
const TILT_PITCH = 60; // degrees when 3D is on

const ICONS = {
  // House outline.
  reset:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11 12 4l8 7M6 9.5V20h4.5v-5h3v5H18V9.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/></svg>',
  rotateLeft:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 9a8 8 0 1 1 1.5 9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M4 4v5h5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  rotateRight:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 9a8 8 0 1 0-1.5 9" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M20 4v5h-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  // Compass needle: red half points north; rotated to match the map bearing.
  north:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l4 9h-8z" fill="#d63a2f"/><path d="M12 21l-4-9h8z" fill="#8a8a8a"/></svg>',
};

export type ViewControlOptions = {
  /** Where "Reset" goes back to. */
  homeBounds: LngLatBoundsLike;
  /** Extra things to clear on reset (popup, search pin, ...). */
  onReset?: () => void;
};

export class ViewControl implements IControl {
  private map?: Map;
  private container?: HTMLDivElement;
  private tiltButton?: HTMLButtonElement;
  private northIcon?: HTMLSpanElement;
  private readonly options: ViewControlOptions;
  private readonly sync = () => this.update();
  private readonly clearTarget = () => {
    this.target = undefined;
  };

  constructor(options: ViewControlOptions) {
    this.options = options;
  }

  onAdd(map: Map): HTMLElement {
    this.map = map;
    const container = document.createElement('div');
    container.className = 'maplibregl-ctrl maplibregl-ctrl-group view-control';

    container.append(
      this.button(ICONS.reset, 'Reset view (all of Wisconsin, flat, north up)', () => this.reset()),
      this.button(ICONS.rotateLeft, `Rotate left ${ROTATE_STEP}°`, () => this.rotateBy(-ROTATE_STEP)),
      this.button(ICONS.rotateRight, `Rotate right ${ROTATE_STEP}°`, () => this.rotateBy(ROTATE_STEP)),
    );

    this.tiltButton = this.button('', 'Toggle 3D tilt', () => this.toggleTilt());
    this.tiltButton.classList.add('view-control-text');
    container.appendChild(this.tiltButton);

    const north = this.button('', 'North up (straighten the map)', () => this.northUp());
    this.northIcon = document.createElement('span');
    this.northIcon.className = 'view-control-needle';
    this.northIcon.innerHTML = ICONS.north;
    north.appendChild(this.northIcon);
    container.appendChild(north);

    map.on('rotate', this.sync);
    map.on('pitch', this.sync);
    map.on('moveend', this.clearTarget);
    this.update();

    this.container = container;
    return container;
  }

  onRemove(): void {
    this.map?.off('rotate', this.sync);
    this.map?.off('pitch', this.sync);
    this.map?.off('moveend', this.clearTarget);
    this.container?.remove();
    this.map = undefined;
  }

  reset(): void {
    if (!this.map) return;
    this.options.onReset?.();
    this.map.fitBounds(this.options.homeBounds, { bearing: 0, pitch: 0, padding: 20 });
    this.target = { bearing: 0, pitch: 0 };
  }

  // Where the current animation is heading. Buttons build on this rather than
  // the mid-animation angle, so quick repeated clicks add up instead of
  // cancelling each other.
  private target?: { bearing: number; pitch: number };

  private goal(): { bearing: number; pitch: number } {
    const map = this.map!;
    return this.target ?? { bearing: map.getBearing(), pitch: map.getPitch() };
  }

  private easeView(next: { bearing: number; pitch: number }): void {
    // Starting an animation ends the previous one, which fires 'moveend' and
    // clears the target, so record the new target only after easeTo starts.
    this.map?.easeTo(next);
    this.target = next;
  }

  private rotateBy(degrees: number): void {
    if (!this.map) return;
    const g = this.goal();
    this.easeView({ bearing: g.bearing + degrees, pitch: g.pitch });
  }

  private toggleTilt(): void {
    if (!this.map) return;
    const g = this.goal();
    this.easeView({ bearing: g.bearing, pitch: g.pitch > 1 ? 0 : TILT_PITCH });
  }

  private northUp(): void {
    this.easeView({ bearing: 0, pitch: 0 });
  }

  private update(): void {
    if (!this.map) return;
    const tilted = this.map.getPitch() > 1;
    if (this.tiltButton) {
      this.tiltButton.textContent = tilted ? '2D' : '3D';
      this.tiltButton.title = tilted ? 'Flatten the map (2D)' : 'Tilt the map (3D)';
      this.tiltButton.setAttribute('aria-label', this.tiltButton.title);
    }
    if (this.northIcon) {
      this.northIcon.style.transform = `rotateX(${this.map.getPitch()}deg) rotate(${-this.map.getBearing()}deg)`;
    }
  }

  private button(iconSvg: string, label: string, onClick: () => void): HTMLButtonElement {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.title = label;
    btn.setAttribute('aria-label', label);
    btn.innerHTML = iconSvg;
    btn.addEventListener('click', onClick);
    return btn;
  }
}
