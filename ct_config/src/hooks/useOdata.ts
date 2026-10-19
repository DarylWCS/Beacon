import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { odataApi } from '../api/odata';
import type { OdataViewIn } from '../types/odata';

const VIEWS_KEY = ['odata-views'];
const CANDIDATES_KEY = ['odata-views', 'candidates'];

export function useOdataInfo() {
  return useQuery({ queryKey: ['odata-info'], queryFn: odataApi.info, staleTime: Infinity });
}

export function useOdataViews() {
  return useQuery({ queryKey: VIEWS_KEY, queryFn: odataApi.listViews });
}

/** Reads ClickHouse, so only fetched where the page needs it. */
export function useOdataCandidates(enabled = true) {
  return useQuery({ queryKey: CANDIDATES_KEY, queryFn: odataApi.candidates, enabled, retry: false });
}

export function usePutOdataView() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ view, data }: { view: string; data: OdataViewIn }) => odataApi.putView(view, data),
    onSuccess: () => qc.invalidateQueries({ queryKey: VIEWS_KEY }),
  });
}

export function useDeleteOdataView() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (view: string) => odataApi.deleteView(view),
    onSuccess: () => qc.invalidateQueries({ queryKey: VIEWS_KEY }),
  });
}

export function useSeedOdataDetail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => odataApi.seedDetail(),
    onSuccess: () => qc.invalidateQueries({ queryKey: VIEWS_KEY }),
  });
}
