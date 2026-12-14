import { useMemo } from 'react';
import { createApi } from '@onbusiness/api-client';
import { Catalog } from './Catalog';

export function App() {
  const api = useMemo(() => createApi({ baseUrl: window.location.origin }), []);
  return (
    <div className="shell">
      <header className="topbar">
        <h1>OnBusiness catalog admin</h1>
      </header>
      <main>
        <Catalog api={api} />
      </main>
    </div>
  );
}
