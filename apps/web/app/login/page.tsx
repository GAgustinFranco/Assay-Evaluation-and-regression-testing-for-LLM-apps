import type { Metadata } from "next";

import { safeNextPath } from "@/lib/auth/tokens.ts";

import { BrandLockup } from "../_components/brand.tsx";
import { LoginForm } from "./login-form.tsx";

export const metadata: Metadata = { title: "Sign in · Assay" };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return (
    <div className="login-page">
      {/* Touchstone panel: brand and what the product does. Hidden on narrow screens. */}
      <aside className="login-aside">
        <BrandLockup />
        <div className="login-aside-body">
          <p className="login-tagline">Automated tests for AI systems.</p>
          <p className="login-aside-text">
            Datasets, versioned prompts and repeated runs, scored by checks and judges with confidence
            intervals, and a regression gate on every pull request.
          </p>
        </div>
      </aside>
      <main className="login-main">
        <div className="login-panel">
          <span className="login-brand">
            <BrandLockup />
          </span>
          <h1>Sign in</h1>
          <p className="muted">Sign in to evaluate your LLM apps.</p>
          <LoginForm next={safeNextPath(next)} />
        </div>
      </main>
    </div>
  );
}
