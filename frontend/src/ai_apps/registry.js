import { lazy } from 'react';
import PlaceholderApp from './PlaceholderApp';

// Register per-service lazy chunks here without touching core files:
export const APP_REGISTRY = {
  'app-01': lazy(() => import('./StoryTreeApp')),
  'app-03': lazy(() => import('./StockCheckApp')),
};

export function resolveAppComponent(slug) {
  return APP_REGISTRY[slug] || PlaceholderApp;
}
