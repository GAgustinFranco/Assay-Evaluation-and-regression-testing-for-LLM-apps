"use client";

import { useActionState, useEffect, useRef, useState } from "react";

import { login, type LoginState } from "./actions.ts";

const INITIAL_STATE: LoginState = { error: null, email: "" };

export function LoginForm({ next }: { next: string }) {
  // useActionState wires the form to the server action and keeps its last returned state.
  const [state, formAction, pending] = useActionState(login, INITIAL_STATE);
  const [showPassword, setShowPassword] = useState(false);
  const passwordRef = useRef<HTMLInputElement>(null);

  // Every failed attempt returns a new state object. The password was emptied, so typing continues there.
  useEffect(() => {
    if (state.error) passwordRef.current?.focus();
  }, [state]);

  const describedBy = state.error ? "login-error" : undefined;

  return (
    <form action={formAction} className="login-form">
      <input type="hidden" name="next" value={next} />
      <div className="login-field">
        <label htmlFor="login-email">Email</label>
        {/* React resets the form after every submit, back to each input's default value: the email returns, the
            password empties. */}
        <input
          id="login-email"
          name="email"
          type="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          defaultValue={state.email}
          aria-describedby={describedBy}
          required
        />
      </div>
      <div className="login-field">
        <label htmlFor="login-password">Password</label>
        <div className="password-field">
          <input
            ref={passwordRef}
            id="login-password"
            name="password"
            type={showPassword ? "text" : "password"}
            autoComplete="current-password"
            autoCapitalize="none"
            spellCheck={false}
            enterKeyHint="go"
            aria-describedby={describedBy}
            required
          />
          <button
            type="button"
            className="password-toggle"
            aria-controls="login-password"
            onClick={() => setShowPassword(!showPassword)}
          >
            {showPassword ? "Hide" : "Show"}
            <span className="visually-hidden"> password</span>
          </button>
        </div>
      </div>
      <button type="submit" className="button" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
      {/* Always there, with its line reserved in CSS, so the message moves nothing when it arrives. */}
      <p id="login-error" role="alert" className="form-error">
        {state.error}
      </p>
    </form>
  );
}
