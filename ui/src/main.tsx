import React from 'react';
import ReactDOM from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router-dom';
import { AxiosProvider } from './contexts/api-context.tsx';
import { QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReactQueryDevtools } from '@tanstack/react-query-devtools';
import { BedCartProvider } from './contexts/bedcart-context.tsx';
import toast, { Toaster } from 'react-hot-toast';
import { Home_alt3 } from './pages/home_alt3.tsx';
import { Home } from './pages/home.tsx';
import { HomeAlt2 } from './pages/home_alt2.tsx';
import { Metrics } from './pages/metrics.tsx';
import { BEDUmap } from './pages/bed-umap.tsx';
import { BEDAnalytics } from './pages/bed-analytics.tsx';
import init from '@databio/gtars';
import { HelmetProvider } from 'react-helmet-async';
import { MosaicCoordinatorProvider } from './contexts/mosaic-coordinator-context.tsx';

// telltale (error reports and feedback notes)
import { errDetail, initTelltale, report, setRoute } from './telltale.ts';
import { RouteError } from './components/common/route-error.tsx';

// css stuff
import 'bootstrap/dist/css/bootstrap.min.css';
import 'bootstrap/dist/js/bootstrap.bundle.min.js';
import 'bootstrap-icons/font/bootstrap-icons.css';
import 'highlight.js/styles/a11y-light.min.css';
import './custom.scss';
import './components/umap/embedding-styles.scss';

// import the pages
import { BedSplash } from './pages/bed-splash.tsx';
import { BedsetSplash } from './pages/bedset-splash.tsx';
import { BedCart } from './pages/bed-cart.tsx';
import { SearchPage } from './pages/search.tsx';
import { Downloads } from './pages/downloads.tsx';
import { AnalysisFiles } from './pages/analysis-files.tsx';

// before React renders, so an error thrown while mounting is reported too
initTelltale();

// create the query client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
    },
  },
  queryCache: new QueryCache({
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    onError: (error: any) => {
      // An upload the server refused (too large, not a BED file, or refused by the
      // embedding server): show its reason.
      const detail = error.response?.data?.detail;
      if ([413, 415, 422].includes(error.response?.status) && typeof detail === 'string') {
        toast.error(detail);
        return;
      }
      // Failed axios calls are reported by the axios interceptor (api-context.tsx);
      // report any other query error here.
      if (!error?.isAxiosError) {
        report('query_error', { message: error?.message, detail: errDetail(error) });
      }
      //
      // console.error(error);
      // toast.error(`Something went wrong: ${error.message}`);
    },
  }),
});

// create the router
const routes = [
  {
    path: '/',
    element: <Home />,
  },
  {
    path: '/home_alt',
    element: <Home_alt3 />,
  },
  {
    path: '/home_alt2',
    element: <HomeAlt2 />,
  },
  {
    path: '/bed/:id',
    element: <BedSplash />,
  },
  {
    path: '/bedset/:id',
    element: <BedsetSplash />,
  },
  {
    path: '/cart',
    element: <BedCart />,
  },
  {
    path: '/search',
    element: <SearchPage />,
  },
  {
    path: '/metrics',
    element: <Metrics />,
  },
  {
    path: '*',
    element: <div>Not Found</div>,
  },
  {
    path: '/umap',
    element: <BEDUmap />,
  },
  {
    path: '/analyze',
    element: <BEDAnalytics />,
  },
  {
    path: '/downloads',
    element: <Downloads />,
  },
  {
    path: '/files',
    element: <AnalysisFiles />,
  },
];

const router = createBrowserRouter(routes.map((r) => ({ ...r, errorElement: <RouteError /> })));

// telltale wants the route pattern ('/bed/:id'), never the real URL
const reportRoute = (state: typeof router.state) => {
  setRoute(state.matches[state.matches.length - 1]?.route.path || '/');
};
reportRoute(router.state);
router.subscribe(reportRoute);

// initialize gtars:
init();

// entry point
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <HelmetProvider>
      <AxiosProvider>
        <QueryClientProvider client={queryClient}>
          <BedCartProvider>
            <MosaicCoordinatorProvider>
              <RouterProvider router={router} />
              <Toaster position='top-center' containerStyle={{zIndex: 999999}} />
            </MosaicCoordinatorProvider>
          </BedCartProvider>
          <ReactQueryDevtools initialIsOpen={true} />
        </QueryClientProvider>
      </AxiosProvider>
    </HelmetProvider>
  </React.StrictMode>,
);
