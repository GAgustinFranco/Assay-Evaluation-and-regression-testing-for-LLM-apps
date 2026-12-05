import { getApiBaseUrl } from "@/lib/api-url.ts";

export default function HomePage() {
  return (
    <main>
      <h1>Assay</h1>
      <p>Evaluation and regression testing for LLM apps.</p>
      <p>API: {getApiBaseUrl()}</p>
    </main>
  );
}
