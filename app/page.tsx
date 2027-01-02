import { Archive } from "@/components/home/Archive";
import { FaqList } from "@/components/home/FaqList";
import { Feed } from "@/components/home/Feed";
import { Hero } from "@/components/home/Hero";
import { KeyStrip } from "@/components/home/KeyStrip";
import { SearchBox } from "@/components/home/SearchBox";
import { SubscribeForm } from "@/components/home/SubscribeForm";
import { Welcome } from "@/components/home/Welcome";
import { ISSUES, citationCount, coverImage, issuesByMonth, latestIssue } from "@/data/news";
import { searchVersion } from "@/lib/search-index";

export default function HomePage() {
  const latest = latestIssue();
  return (
    <main className="main" id="main-content" tabIndex={-1}>
      <Welcome />
      <SearchBox key={searchVersion} version={searchVersion} />
      <Hero
        date={latest.date}
        tag={latest.tag}
        heroline={latest.heroline}
        dek={latest.dek}
        title={latest.title}
        sections={latest.briefing.length}
        citations={citationCount(latest)}
        readMin={latest.readMin}
      />
      <KeyStrip />
      <SubscribeForm />
      <Feed
        issues={ISSUES.map((i) => {
          const cover = coverImage(i);
          return {
            date: i.date,
            title: i.title,
            heroline: i.heroline,
            dek: i.dek,
            tag: i.tag,
            readMin: i.readMin,
            thumb: cover ? { src: cover.src, alt: cover.alt } : undefined,
          };
        })}
      />
      <Archive
        total={ISSUES.length}
        months={issuesByMonth().map(({ month, items }) => ({
          month,
          items: items.map((i) => ({ date: i.date, title: i.title })),
        }))}
      />
      <FaqList />
      <p className="sr-only">최신 호 {latest.date}</p>
    </main>
  );
}
