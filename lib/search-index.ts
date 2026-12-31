import { createHash } from "node:crypto";
import { ISSUES } from "@/data/news";
import { CATALOG, deepDiveSlug } from "@/data/catalog";
import { REPOS } from "@/data/repos";

const newsIndex = ISSUES.map((i) => ({
  date: i.date,
  title: i.title,
  heroline: i.heroline,
  dek: i.dek,
  intro: i.intro,
  briefing: i.briefing.map((b) => `${b.headline} ${b.summary}`).join(" "),
  analysis: i.analysis.map((a) => `${a.title} ${a.takeaway}`).join(" "),
  sections: [
    ...i.briefing.map((b) => ({ id: b.id, title: b.headline, text: b.summary })),
    ...i.analysis.map((a) => ({ id: a.id, title: a.title, text: `${a.bullets.join(" ")} ${a.body.join(" ")} ${a.takeaway}` })),
  ],
}));
const repoIndex = [
  ...REPOS.map((r) => ({
    slug: r.slug,
    name: r.name,
    repo: r.repo,
    oneLiner: r.oneLiner,
    subcategory: r.subcategory,
  })),
  ...CATALOG.flatMap((c) =>
    c.subs.flatMap((s) =>
      s.items
        .filter((item) => !deepDiveSlug(item.slug))
        .map((item) => ({
          slug: item.slug,
          name: item.name,
          repo: item.gh ?? item.name,
          oneLiner: item.use || item.one || s.title,
          subcategory: s.title,
        })),
    ),
  ),
];
// The page and static GET use the same projection, including historical articles and repos.
export const searchJSON = JSON.stringify({ newsIndex, repoIndex });
export const searchVersion = createHash("sha256").update(searchJSON).digest("hex");
