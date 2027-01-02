import { gzipSync } from "node:zlib";
import { searchJSON, searchVersion } from "@/lib/search-index";

export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return [{ version: searchVersion }, { version: searchVersion + ".gz" }, { version: "current-v1" }];
}

export async function GET(_: Request, { params }: { params: Promise<{ version: string }> }) {
  const { version } = await params;
  // This name is a compatibility contract: incompatible projections must use current-v2, not repoint v1.
  if (version === "current-v1") {
    return Response.json({ version: searchVersion }, {
      headers: { "Cache-Control": "no-store", "X-Robots-Tag": "noindex" },
    });
  }
  const packed = version === searchVersion + ".gz";
  if (!packed && version !== searchVersion) return new Response(null, { status: 404 });
  // Static route hosts can strip Content-Encoding. The .gz is a file decoded by the client.
  const body = packed ? new Uint8Array(gzipSync(searchJSON, { level: 9 })) : searchJSON;
  return new Response(body, {
    headers: {
      "Content-Type": packed ? "application/gzip" : "application/json; charset=utf-8",
      "Cache-Control": "public, max-age=31536000, immutable", "X-Robots-Tag": "noindex",
    },
  });
}
