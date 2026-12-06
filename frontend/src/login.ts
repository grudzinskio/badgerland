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
      <form class="login-card" novalidate>
        <h1>BadgerLand Map</h1>
        <p class="login-tagline">Every Wisconsin parcel and owner, and the public land you can use.</p>
        <label>Email <input name="email" type="email" autocomplete="username" required /></label>
        <label>Password <input name="password" type="password" autocomplete="current-password" required minlength="8" /></label>
        <p class="login-error" role="alert" hidden></p>
        <button type="submit" class="login-submit">Sign in</button>
        <p class="login-switch"><span>New here?</span> <button type="button" class="link-btn">Create an account</button></p>
      </form>`;
    document.body.appendChild(screen);

    const form = screen.querySelector('form')!;
    const email = form.elements.namedItem('email') as HTMLInputElement;
    const password = form.elements.namedItem('password') as HTMLInputElement;
    const error = form.querySelector<HTMLParagraphElement>('.login-error')!;
    const submit = form.querySelector<HTMLButtonElement>('.login-submit')!;
    const switchText = form.querySelector('.login-switch span')!;
    const switchBtn = form.querySelector<HTMLButtonElement>('.login-switch button')!;
    let creating = false;

    const setMode = (create: boolean) => {
      creating = create;
      submit.textContent = create ? 'Create account' : 'Sign in';
      switchText.textContent = create ? 'Have an account?' : 'New here?';
      switchBtn.textContent = create ? 'Sign in' : 'Create an account';
      password.autocomplete = create ? 'new-password' : 'current-password';
      password.placeholder = create ? 'At least 8 characters' : '';
      error.hidden = true;
    };
    switchBtn.addEventListener('click', () => setMode(!creating));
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
      }
    });
  });
}
