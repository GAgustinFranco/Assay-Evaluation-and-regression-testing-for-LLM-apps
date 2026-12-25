"use client";
// A server action that cannot reach the server throws, and that would replace the page with its error screen.
// For small saves the page has to stay, so the failure becomes a message next to the button.
import { unstable_rethrow } from "next/navigation";

import { failure, type FormState } from "@/lib/forms.ts";

export type FormAction = (previous: FormState, formData: FormData) => Promise<FormState>;

export function guarded(action: FormAction): FormAction {
  return async (previous, formData) => {
    try {
      return await action(previous, formData);
    } catch (error) {
      unstable_rethrow(error); // redirects travel as errors too
      return failure("Not saved. The server did not answer, so try again.");
    }
  };
}
