import { useMutation } from '@tanstack/react-query';
import axios, { AxiosInstance } from 'axios';

import { useBedbaseApi } from '../contexts/api-context';

/** The answer of `POST /bed/umap?cloud=true`. */
export type UmapPlacement = {
  x: number;
  y: number;
  matches: [number, number][] | null; // the file's closest matches on the map, nearest first
  width: number | null; // standard deviation, in map units, of the Gaussian drawn on each match
};

const getBedUmap = async (file: File, axiosInstance: AxiosInstance) => {
  const formData = new FormData();
  formData.append('file', file);

  const { data } = await axiosInstance.post<UmapPlacement>('/bed/umap', formData, {
    params: { cloud: true },
    headers: {
      'Content-Type': 'multipart/form-data',
    },
  });
  return data;
};

export const useBedUmap = () => {
  const { api } = useBedbaseApi();

  return useMutation({
    mutationFn: (file: File) => getBedUmap(file, api),
  });
};

/** A short message for when an uploaded file can't be placed on the map. */
export const umapErrorMessage = (error: unknown) => {
  const lead = 'Could not place your file on the map';
  if (!axios.isAxiosError(error)) return `${lead}.`;
  if (error.response?.status === 422) return `${lead}: too few similar files are on it.`;
  if (error.response?.status === 503) return `${lead}: the service is unavailable. Please try again later.`;
  const detail = error.response?.data?.detail;
  return typeof detail === 'string' ? `${lead}: ${detail}` : `${lead}.`;
};
