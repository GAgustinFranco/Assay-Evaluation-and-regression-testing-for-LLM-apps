// Pages must not show a failed request as an empty list. These throw instead, and error.tsx takes over.
import { notFound } from "next/navigation";

interface ApiResult<T> {
  data?: T;
  response: Response;
}

/** The data of a request that has to work, or an error for the nearest error.tsx. */
export function expectData<T>({ data, response }: ApiResult<T>): T {
  if (data === undefined) throw new Error(`The API answered HTTP ${response.status}`);
  return data;
}

/** Like expectData, but an item that does not exist (or an id that is not one) is a "not found" page. */
export function expectFound<T>(result: ApiResult<T>): T {
  if (result.response.status === 404 || result.response.status === 422) notFound();
  return expectData(result);
}
