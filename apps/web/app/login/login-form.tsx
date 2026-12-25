"use client";

import { useActionState } from "react";

import { login, type LoginState } from "./actions.ts";

const INITIAL_STATE: LoginState = { error: null, email: "" };

export function LoginForm({ next }: { next: string }) {
  // useActionState wires the form to the server action and keeps its last returned state.
  const [state, formAction, pending] = useActionState(login, INITIAL_STATE);

  return (
    <form action={formAction} className="login-form">
      <input type="hidden" name="next" value={next} />
      <label>
        Email
        {/* React resets the form after every submit, back to each input's default value: the email returns, the
            password empties. */}
        <input
          name="email"
          type="email"
          autoComplete="email"
          spellCheck={false}
          defaultValue={state.email}
          required
        />
      </label>
      <label>
        Password
        <input name="password" type="password" autoComplete="current-password" required />
      </label>
      <button type="submit" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
      {/* Always there, with its line reserved in CSS, so the message moves nothing when it arrives. */}
      <p role="alert" className="form-error">
        {state.error}
      </p>
    </form>
  );
}
