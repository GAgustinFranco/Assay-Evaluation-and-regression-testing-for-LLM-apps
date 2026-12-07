import type { Metadata } from "next";

import { safeNextPath } from "@/lib/auth/tokens.ts";

import { LoginForm } from "./login-form.tsx";

export const metadata: Metadata = { title: "Sign in · Assay" };

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const { next } = await searchParams;
  return (
    <main className="login-page">
      <h1>Assay</h1>
      <p className="muted">Sign in to evaluate your LLM apps.</p>
      <LoginForm next={safeNextPath(next)} />
    </main>
  );
}
