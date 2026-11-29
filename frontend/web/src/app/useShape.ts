// Shared dashboard-shape loading: one request per mode and shape, whichever tabs ask.
import { useEffect, useMemo, useState } from 'react';
import { useApp } from '@/app/context';
import { companyNames } from '@/lib/companies';
import { getShape, type Mode, type Sourced } from '@/lib/source';
import type { ShapeName, Shapes } from '@/lib/types';

const cache = new Map<string, Promise<Sourced<unknown>>>();
const NO_NAMES: Map<string, string> = new Map();

function load(name: ShapeName, mode: Mode): Promise<Sourced<unknown>> {
  const key = `${mode}:${name}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const pending: Promise<Sourced<unknown>> = getShape(name, mode);
  cache.set(key, pending);
  if (mode === 'live') {
    // A live request that fell back to the snapshot is retried by the next mount.
    void pending.then((r) => {
      if (r.origin === 'recorded' && r.error !== null && cache.get(key) === pending) cache.delete(key);
    });
  }
  return pending;
}

export function useShape<N extends ShapeName>(name: N): Sourced<Shapes[N]> | null {
  const { mode } = useApp();
  const key = `${mode}:${name}`;
  const [state, setState] = useState<{ key: string; value: Sourced<unknown> } | null>(null);
  useEffect(() => {
    let active = true;
    void load(name, mode).then((value) => {
      if (active) setState({ key, value });
    });
    return () => {
      active = false;
    };
  }, [name, mode, key]);
  return state !== null && state.key === key ? (state.value as Sourced<Shapes[N]>) : null;
}

export function useCompanyNames(): Map<string, string> {
  const kg = useShape('kg');
  return useMemo(() => (kg ? companyNames(kg.data) : NO_NAMES), [kg]);
}
