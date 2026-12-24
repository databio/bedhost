import React, { createContext, useContext } from 'react';
import axios, { AxiosError, AxiosInstance } from 'axios';
import { reportRequestFailed } from '../telltale';

type ProviderProps = {
  children: React.ReactNode;
};

// @ts-expect-error - its fine to start with undefined
const AxiosContext = createContext<{ api: AxiosInstance }>(undefined);

export const AxiosProvider = ({ children }: ProviderProps) => {
  // create global axios instance
  // **all** requests should be made via this instance
  const api = axios.create({
    baseURL: import.meta.env.VITE_API_BASE,
  });
  // Report a call that got no answer. No telltale headers are added: they would make the browser ask
  // api.bedbase.org for permission before every plain GET, and the server knows this site by its origin.
  api.interceptors.response.use(undefined, (error: AxiosError) => {
    if (!error.response && error.code !== 'ERR_CANCELED') {
      reportRequestFailed(error.config?.method || 'get', error.config?.url || '');
    }
    return Promise.reject(error);
  });

  return (
    <AxiosContext.Provider
      value={{
        api,
      }}
    >
      {children}
    </AxiosContext.Provider>
  );
};

export const useBedbaseApi = () => {
  const context = useContext(AxiosContext);
  if (context === undefined) {
    throw new Error('useBedbaseApi must be used within a AxiosProvider');
  }
  return context;
};
