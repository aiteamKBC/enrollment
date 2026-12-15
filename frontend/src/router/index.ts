import { createElement, Suspense } from 'react';
import { useRoutes } from 'react-router-dom';
import { enrollmentRoutes } from './enrollmentRoutes';
import { RouteLoadingSkeleton } from '@/components/feature/RouteLoadingSkeleton';

export function AppRoutes() {
  const element = useRoutes(enrollmentRoutes);
  return createElement(Suspense, { fallback: createElement(RouteLoadingSkeleton) }, element);
}
