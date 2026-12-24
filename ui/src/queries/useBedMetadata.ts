import type { components } from '../../bedbase-types.d.ts';
import { useQuery } from '@tanstack/react-query';
import { useBedbaseApi } from '../contexts/api-context';
import type { PlotNumbers } from '../components/bed-splash-components/plot-specs';

type BedMetadataResponse = components['schemas']['BedMetadataAll'];
type Response = BedMetadataResponse & { stats?: { distributions?: PlotNumbers | null } | null };

type BedMetadataQuery = {
  md5?: string;
  autoRun?: boolean;
  full?: boolean;
};

export const useBedMetadata = (query: BedMetadataQuery) => {
  const { api } = useBedbaseApi();
  const { md5, autoRun, full } = query;
  let enabled = false;
  if (autoRun !== undefined && autoRun && md5) {
    enabled = true;
  }
  let getFull = false;
  if (full !== undefined && full) {
    getFull = true;
  }

  return useQuery({
    queryKey: ['bed-metadata', md5, getFull],
    queryFn: async () => {
      // The full answer has the few KB of numbers that the plots are drawn from (stats.distributions)
      const { data } = await api.get<Response>(`/bed/${md5}/metadata?full=${getFull}`);
      return data;
    },
    enabled: enabled,
    staleTime: 5 * 60 * 1000,
  });
};
