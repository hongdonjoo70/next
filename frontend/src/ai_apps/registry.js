import { lazy } from 'react';
import PlaceholderApp from './PlaceholderApp';

// Register per-service lazy chunks here without touching core files:
export const APP_REGISTRY = {
  'app-01': lazy(() => import('./StoryTreeApp')),
  'app-02': lazy(() => import('./ArtDocentApp')),
  'app-03': lazy(() => import('./StockCheckApp')),
  'app-04': lazy(() => import('./InterviewCoachApp')),
  'app-05': lazy(() => import('./SmartSchedulerApp')),
  'app-06': lazy(() => import('./DailyPauseApp')),
  'app-07': lazy(() => import('./SquadDefenseApp')),  
  'app-08': lazy(() => import('./AquaQuestApp')),
  'app-09': lazy(() => import('./PictureDiaryApp')),
  'app-10': lazy(() => import('./ReadingClubApp')),
  'app-11': lazy(() => import('./EnglishStudyApp')),
  'app-12': lazy(() => import('./BrainCheckApp')),
  'app-13': lazy(() => import('./FrenchStudyApp')),
  'app-14': lazy(() => import('./JapaneseStudyApp')),
  'app-15': lazy(() => import('./SpanishStudyApp')),
};

export function resolveAppComponent(slug) {
  return APP_REGISTRY[slug] || PlaceholderApp;
}
