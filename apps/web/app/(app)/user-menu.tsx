"use client";

import { useFormStatus } from "react-dom";

import { logout } from "../login/actions.ts";
import { Menu } from "./menu.tsx";

/** Account button at the foot of the sidebar. The email is cut there, so the panel shows it in full. */
export function UserMenu({ email }: { email: string }) {
  return (
    <Menu
      className="user-menu"
      trigger={
        <>
          <span className="avatar" aria-hidden="true">
            {email.charAt(0).toUpperCase()}
          </span>
          <span className="visually-hidden">Account: </span>
          <span className="user-menu-email" translate="no">
            {email}
          </span>
          <svg className="icon" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true" focusable="false">
            <path d="M3 7.5 6 4.5l3 3" />
          </svg>
        </>
      }
    >
      <p className="menu-caption">Signed in as</p>
      <p className="menu-email" translate="no">
        {email}
      </p>
      <form action={logout} className="menu-section">
        <SignOutButton />
      </form>
    </Menu>
  );
}

function SignOutButton() {
  const { pending } = useFormStatus(); // state of the <form> around this component
  return (
    <button type="submit" className="menu-item" data-menu-item disabled={pending}>
      {pending ? "Signing out…" : "Sign out"}
    </button>
  );
}
