// Sign-in / create-account screen shown before the map loads.
import { getSession, register, signIn, type Session } from './session';

/** Resolves with a session: the stored one, or a new one once the user signs in. */
export function ensureSignedIn(): Promise<Session> {
  const existing = getSession();
  if (existing) return Promise.resolve(existing);

  return new Promise((resolve) => {
    const screen = document.createElement('div');
    screen.className = 'login-screen';
    screen.innerHTML = `
      ${TOPO_SVG}
      <div class="login-shell">
        <section class="login-brand" aria-hidden="true">
          <div class="login-logo">${LOGO_SVG}<span>BadgerLand</span></div>
          <h2>Know whose land you're on.</h2>
          <ul class="login-features">
            <li><span>●</span>Every parcel and owner in Wisconsin, searchable by name or address</li>
            <li><span>●</span>DNR public land and what you may do there: hunt, fish, trap, hike</li>
            <li><span>●</span>Public land nearest any spot on the map</li>
          </ul>
          <p class="login-stat" hidden></p>
        </section>
        <form class="login-card" novalidate>
          <h1>Sign in</h1>
          <p class="login-tagline">Welcome back. Sign in to open the map.</p>
          <label><span class="login-email-label">Email or username</span>
            <input name="email" type="text" autocomplete="username" required /></label>
          <label>Password
            <span class="login-password">
              <input name="password" type="password" autocomplete="current-password" required minlength="8" />
              <button type="button" class="login-reveal" aria-label="Show password">Show</button>
            </span></label>
          <p class="login-error" role="alert" hidden></p>
          <button type="submit" class="login-submit">Sign in</button>
          <p class="login-switch"><span>New here?</span> <button type="button" class="link-btn">Create an account</button></p>
        </form>
      </div>`;
    document.body.appendChild(screen);

    const form = screen.querySelector('form')!;
    const email = form.elements.namedItem('email') as HTMLInputElement;
    const password = form.elements.namedItem('password') as HTMLInputElement;
    const error = form.querySelector<HTMLParagraphElement>('.login-error')!;
    const submit = form.querySelector<HTMLButtonElement>('.login-submit')!;
    const switchText = form.querySelector('.login-switch span')!;
    const switchBtn = form.querySelector<HTMLButtonElement>('.login-switch button')!;
    const emailLabel = form.querySelector('.login-email-label')!;
    const heading = form.querySelector('h1')!;
    const tagline = form.querySelector<HTMLParagraphElement>('.login-tagline')!;
    const reveal = form.querySelector<HTMLButtonElement>('.login-reveal')!;
    let creating = false;

    const setMode = (create: boolean) => {
      creating = create;
      submit.textContent = create ? 'Create account' : 'Sign in';
      heading.textContent = create ? 'Create an account' : 'Sign in';
      tagline.textContent = create ? 'Free, and it takes a few seconds.' : 'Welcome back. Sign in to open the map.';
      emailLabel.textContent = create ? 'Email' : 'Email or username';
      email.type = create ? 'email' : 'text';
      switchText.textContent = create ? 'Have an account?' : 'New here?';
      switchBtn.textContent = create ? 'Sign in' : 'Create an account';
      password.autocomplete = create ? 'new-password' : 'current-password';
      password.placeholder = create ? 'At least 8 characters' : '';
      error.hidden = true;
    };
    switchBtn.addEventListener('click', () => setMode(!creating));
    reveal.addEventListener('click', () => {
      const show = password.type === 'password';
      password.type = show ? 'text' : 'password';
      reveal.textContent = show ? 'Hide' : 'Show';
      reveal.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      password.focus();
    });
    showParcelCount(screen.querySelector<HTMLParagraphElement>('.login-stat')!);
    email.focus();

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      error.hidden = true;
      if (creating && password.value.length < 8) {
        error.textContent = 'Use at least 8 characters for the password.';
        error.hidden = false;
        return;
      }
      submit.disabled = true;
      submit.textContent = creating ? 'Creating account…' : 'Signing in…';
      try {
        if (creating) await register(email.value.trim(), password.value);
        const session = await signIn(email.value.trim(), password.value);
        screen.remove();
        resolve(session);
      } catch (err) {
        const message = err instanceof Error ? err.message : '';
        error.textContent =
          err instanceof TypeError
            ? 'Can’t reach the server. Is the gateway running (docker compose up -d)?'
            : message || 'Something went wrong.';
        error.hidden = false;
      } finally {
        submit.disabled = false;
        submit.textContent = creating ? 'Create account' : 'Sign in';
      }
    });
  });
}

/** "3,500,000 parcels in 72 counties", from the county index the map uses anyway (static file). */
async function showParcelCount(el: HTMLParagraphElement): Promise<void> {
  try {
    const counties: { parcels: number }[] = await (await fetch('/counties.json')).json();
    const parcels = counties.reduce((sum, c) => sum + (c.parcels || 0), 0);
    if (!parcels) return;
    el.textContent = `${parcels.toLocaleString()} parcels · ${counties.length} counties`;
    el.hidden = false;
  } catch {
    // Decoration only.
  }
}

const LOGO_SVG = `
  <svg viewBox="0 0 32 32" width="32" height="32" aria-hidden="true">
    <rect width="32" height="32" rx="8" fill="#fff" fill-opacity="0.14"/>
    <path d="M16 5 L23 15 H19.5 L25 23 H7 L12.5 15 H9 Z" fill="#cfe8c4"/>
    <rect x="14.5" y="23" width="3" height="4" rx="1" fill="#cfe8c4"/>
  </svg>`;

// Background: loose topographic contour lines.
const TOPO_SVG = (() => {
  const blob = 'M0,-100 C60,-105 110,-55 100,5 C92,62 40,102 -15,96 C-75,90 -110,40 -100,-15 C-92,-68 -55,-96 0,-100 Z';
  const rings = (cx: number, cy: number, n: number, rot: number) =>
    Array.from({ length: n }, (_, i) => {
      const k = 0.35 + i * 0.45;
      return `<path d="${blob}" transform="translate(${cx} ${cy}) rotate(${rot + i * 7}) scale(${k} ${k * 0.8})"/>`;
    }).join('');
  return `<svg class="login-topo" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
    <g fill="none" stroke="currentColor" vector-effect="non-scaling-stroke">
      ${rings(260, 220, 9, -10)}${rings(1350, 780, 10, 25)}${rings(1250, 120, 5, 60)}${rings(180, 900, 6, 140)}
    </g></svg>`;
})();
