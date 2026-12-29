import { useEffect, useState } from 'react';
import { json, setToken } from './api.mjs';

export default function Account({ children }) {
  const [config, configure] = useState(null);
  const [subject, enter] = useState('');
  const [error, warn] = useState('');
  const [busy, wait] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    json('/auth/config', undefined, controller.signal)
      .then(configure)
      .catch(() => {
        if (!controller.signal.aborted) warn('Cannot verify sign-in settings. Reload to retry.');
      });
    return () => controller.abort();
  }, []);
  if (config?.mode === 'local') return children('');
  if (subject) return children(subject);
  if (!config) return <p role="status">{error || 'Connecting to SIA…'}</p>;

  async function login(event) {
    event.preventDefault();
    const form = event.currentTarget;
    wait(true);
    warn('');
    try {
      if (config.mode !== 'supabase' || !config.url.startsWith('https://')) throw Error();
      const response = await fetch(config.url + '/auth/v1/token?grant_type=password', {
        method: 'POST', redirect: 'error', signal: AbortSignal.timeout(12000),
        headers: { apikey: config.key, 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (!data.access_token || !data.user?.id || data.user.is_anonymous) throw Error();
      setToken(data.access_token);
      enter(data.user.id);
    } catch {
      warn('Sign-in failed. Check your account and connection.');
    } finally {
      form.reset();
      wait(false);
    }
  }
  return <main style={{maxWidth:'24rem',margin:'10vh auto',padding:'1rem'}}>
    <h1>Sign in to SIA</h1>
    <form onSubmit={login} style={{display:'grid',gap:'1rem'}}>
      <label>Email <input type="email" name="email" autoComplete="username" required /></label>
      <label>Password <input type="password" name="password" autoComplete="current-password" required /></label>
      <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      {error && <p role="alert">{error}</p>}
    </form>
  </main>;
}
