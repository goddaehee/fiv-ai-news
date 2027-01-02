type Section = { id: string; title: string; text: string };
type NewsHit = {
  date: string;
  title: string;
  heroline: string;
  dek: string;
  intro: string;
  briefing: string;
  analysis: string;
  sections?: Section[];
};
type RepoHit = {
  slug: string;
  name: string;
  repo: string;
  oneLiner: string;
  subcategory: string;
};

export type Index = { newsIndex: NewsHit[]; repoIndex: RepoHit[] };

// The query is exclusively client-side. Fetch only the public content, never a query or referrer.
const options = { credentials: "same-origin", referrerPolicy: "no-referrer", mode: "same-origin", redirect: "error" } as const;
export class MissingSearchVersion extends Error {}
const validVersion = (s: unknown): s is string => typeof s === "string" && /^[a-f0-9]{64}$/.test(s);

export async function getSearchIndex(expected: string, useLatest: boolean, signal: AbortSignal): Promise<Index> {
  if (useLatest) {
    // Explicit recovery when a previous deployment's immutable asset is no longer served.
    const res = await fetch("/search-index/current-v1", { ...options, signal, cache: "no-store" });
    if (!res.ok) throw new Error("unavailable");
    const manifest = await res.json();
    if (!validVersion(manifest?.version)) throw new Error("invalid manifest");
    expected = manifest.version;
  }
  if (!validVersion(expected)) throw new Error("invalid version");
  // Same-origin session permits a protected preview without adding credentials to URLs.
  const packed = typeof DecompressionStream !== "undefined";
  const res = await fetch(`/search-index/${expected}${packed ? ".gz" : ""}`, { ...options, signal });
  if (res.status === 404 || res.status === 410) throw new MissingSearchVersion();
  if (!res.ok) throw new Error("unavailable");
  const bytes = packed && res.body
    ? await new Response(res.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer()
    : await res.arrayBuffer();
  // Hash the decoded UTF-8 bytes before parsing: truncated, altered, and stale payloads never render.
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const actual = Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
  if (actual !== expected) throw new MissingSearchVersion();
  const data: Index = JSON.parse(new TextDecoder().decode(bytes));
  if (!Array.isArray(data?.newsIndex) || !Array.isArray(data.repoIndex)) throw new Error("invalid index");
  return data;
}
