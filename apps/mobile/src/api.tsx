import { createContext, useContext, type ReactNode } from 'react';
import { createApi, type Api } from '@onbusiness/api-client';
import { config } from './config';

let defaultApi: Api | null = null;

function getDefaultApi(): Api {
  defaultApi ??= createApi({ baseUrl: config.apiUrl, timeoutMs: 15000, rankTimeoutMs: 135000 });
  return defaultApi;
}

const ApiContext = createContext<Api | null>(null);

export function ApiProvider({ api, children }: { api?: Api; children: ReactNode }) {
  return <ApiContext.Provider value={api ?? getDefaultApi()}>{children}</ApiContext.Provider>;
}

export function useApi(): Api {
  return useContext(ApiContext) ?? getDefaultApi();
}
