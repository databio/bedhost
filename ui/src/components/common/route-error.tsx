import { useEffect } from 'react';
import { useRouteError } from 'react-router-dom';
import { errDetail, report } from '../../telltale';
import { FeedbackButton } from './feedback-button';

// Shown when a page crashes: the router catches what a page throws while rendering.
export const RouteError = () => {
  const error = useRouteError() as Error;
  useEffect(() => {
    report('render_crash', { message: error?.message, detail: errDetail(error) });
  }, [error]);
  return (
    <div role="alert" className="container mt-5 text-center">
      <h1>Something went wrong</h1>
      <p>
        Sorry, this page could not be shown. <a href="/">Go to the home page</a>
      </p>
      <FeedbackButton label="Tell us what happened" />
    </div>
  );
};
