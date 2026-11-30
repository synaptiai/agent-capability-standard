// Types for check-runs.mjs, for the tests.
import type { ExemptRun, Heading, PageGeometry, Run } from '../src/lib/runs';

/** A run with the headings it lies under (runHeadings), as the sweep measures it. */
export type HeadedRun = Run & { from?: string | null; to?: string | null };

export interface PageResult {
  template: string;
  width: number;
  small?: { top: number; bottom: number }[];
  runs: HeadedRun[];
  missing: ExemptRun[];
}
export interface Summary {
  limit: number;
  /** The limit less RUN_MARGIN_PX: an enforced run whose net height is above it, and at most the limit, is inside the margin. */
  near: number;
  target: number;
  results: {
    url: string;
    template: string;
    enforced: boolean;
    longest: Run | null;
    narrow: Run | null;
    over: Run[];
    small: { top: number; bottom: number }[];
    failing: Run[];
    /** Enforced runs inside the margin. */
    near: HeadedRun[];
  }[];
  missing: string[];
  /** Enforced URLs and exempt-run pages that are not among the pages measured (complete runs only). */
  unmatched: string[];
}
export function standardUrlFrom(redirects: string): string;
export function assertMeasured(paths: string[], results: Summary['results'], failed: string[]): void;
export function collectGeometry(args: {
  entries: (ExemptRun & { key: string; label: string })[];
  selector: string;
  min: { width: number; height: number };
  vh: number;
}): { classes: string[]; geometry: PageGeometry; headings: Heading[]; small: { top: number; bottom: number }[]; missing: string[] } | null;
export function withTemplate<T extends { classes: string[] }>(raw: T | null): (Omit<T, 'classes'> & { template: string }) | null;
export function selfCheck(browser: unknown): Promise<string[]>;
export function runSweep(
  dist: string,
  options?: { only?: string[] | null; concurrency?: number; log?: (m: string) => void },
): Promise<Summary & { failed: string[] }>;
export function summarise(
  pages: Map<string, { wide?: PageResult; narrow?: PageResult }>,
  options?: { complete?: boolean; standardUrl?: string | null },
): Summary;
export function reportLines(summary: Omit<Summary, 'unmatched' | 'near'> & { near?: number; unmatched?: string[] }): string[];
export function nearLines(summary: Pick<Summary, 'limit' | 'near' | 'results'>): string[];
export function nearAnnotation(line: string): string;
