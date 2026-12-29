"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { Issue, SourceKind } from "@/data/types";
import { formatDotWeek } from "@/lib/utils";
import { isPublicKeyNum } from "@/lib/keynums";
import { markRead } from "@/lib/saved";
import { SubscribeForm } from "@/components/home/SubscribeForm";

const KIND: Record<SourceKind, string> = {
  hot: "🔥",
  talk: "💬",
  rt: "🔁",
  doc: "📄",
  news: "📰",
};

const KIND_LABEL: Record<SourceKind, string> = {
  hot: "널리 퍼진 글",
  talk: "댓글이 많이 붙은 글",
  rt: "리트윗 비중이 높은 글",
  doc: "공식 문서",
  news: "언론 보도",
};

// P22 (5차 평가 P4a): origin_url은 발행처 홈페이지 URL이라 경로가 없다.
// 경로가 있는 기사 단위 URL일 때만 직행 링크로 쓰고, 홈페이지형이면
// Google News 중계 링크(s.url)를 유지한다 — 무조건 교체하면 근거 기사에
// 도달할 수 없게 된다.
function sourceHref(s: { url: string; origin_url?: string }): string {
  try {
    if (s.origin_url && new URL(s.origin_url).pathname !== "/") {
      return s.origin_url;
    }
  } catch {
    // malformed origin_url → s.url로 폴백
  }
  return s.url;
}

function shortTitle(title: string) {
  const t = title.replace(/^\d+\.\s*/, "").replace(/^🆕\s*/, "");
  return t.length > 22 ? `${t.slice(0, 20)}…` : t;
}

function withCode(text: string) {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, i) =>
    part.startsWith("`") && part.endsWith("`") ? <code key={i}>{part.slice(1, -1)}</code> : <span key={i}>{part}</span>,
  );
}

export function ArticleView({
  issue,
  newer,
  older,
}: {
  issue: Issue;
  newer?: { date: string; title: string };
  older?: { date: string; title: string };
}) {
  const article = useRef<HTMLElement>(null);
  const [progress, setProgress] = useState(0);
  // P34 (6라운드 개선 3번): 목차는 모바일에서 기본 접힘 + 토글. 데스크톱은
  // CSS(display:contents)라 기존처럼 전부 펼쳐진다.
  const [tocOpen, setTocOpen] = useState(false);
  // 미검증(초안 · 교차검증 전) 수치와 플레이스홀더는 공개 지면에 노출하지 않는다
  const publicKeynums = issue.keynums.filter(isPublicKeyNum);
  const firstId = issue.analysis[0]?.id ?? issue.briefing[0]?.id;
  const analysisIds = new Set(issue.analysis.map((a) => a.id));

  useEffect(() => {
    markRead(issue.date);
    const page = article.current;
    const header = document.querySelector<HTMLElement>(".topbar");
    let frame = 0;
    let settlingUntil = 0;
    const measure = () => {
      page?.style.setProperty("--article-header-height", `${header?.getBoundingClientRect().height ?? 0}px`);
    };
    const align = () => {
      let id: string;
      try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
      const target = id ? document.getElementById(id) : null;
      if (target?.matches("section[id], aside[id]") && page?.contains(target)) {
        target.scrollIntoView({ block: "start", behavior: "instant" });
      }
    };
    const queueAlign = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(align);
    };
    const jump = () => {
      settlingUntil = performance.now() + 500;
      measure();
      queueAlign();
    };
    const cancelSettle = () => { settlingUntil = 0; cancelAnimationFrame(frame); };
    const observer = new ResizeObserver(() => {
      measure();
      if (performance.now() < settlingUntil) queueAlign();
    });
    if (header) observer.observe(header);
    window.addEventListener("wheel", cancelSettle, { passive: true });
    window.addEventListener("touchstart", cancelSettle, { passive: true });
    window.addEventListener("keydown", cancelSettle);
    const onScroll = () => {
      const el = document.documentElement;
      const max = el.scrollHeight - el.clientHeight;
      setProgress(max > 0 ? (el.scrollTop / max) * 100 : 0);
    };
    onScroll();
    jump();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("hashchange", jump);
    return () => {
      observer.disconnect();
      cancelSettle();
      window.removeEventListener("wheel", cancelSettle);
      window.removeEventListener("touchstart", cancelSettle);
      window.removeEventListener("keydown", cancelSettle);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("hashchange", jump);
    };
  }, [issue.date]);

  return (
    <article className="prose-page" ref={article}>
      <div className="read-rail" style={{ width: `${progress}%` }} />
      <p className="issue-eyebrow">
        오늘의 AI 브리핑 · <time dateTime={issue.date}>{formatDotWeek(issue.date)}</time>
      </p>
      <h1>{issue.heroline}</h1>

      <nav className={`issue-toc${tocOpen ? " open" : ""}`} aria-label="이 호 목차">
        <button
          type="button"
          className="issue-toc-toggle"
          aria-expanded={tocOpen}
          onClick={() => setTocOpen((v) => !v)}
        >
          목차 · 분석 {issue.analysis.length}개 <span aria-hidden="true">{tocOpen ? "▴" : "▾"}</span>
        </button>
        <div className="issue-toc-links" onClick={() => setTocOpen(false)}>
          <a href="#brief">5분 브리핑</a>
          {issue.analysis.map((sec, idx) => (
            <a key={sec.id} href={`#sec-${sec.id}`}>
              {idx + 1}. {shortTitle(sec.title)}
            </a>
          ))}
          <a href="#mood">감정·온도</a>
          <a href="#tips">실무 팁</a>
        </div>
      </nav>

      <section className="news-brief" id="brief" aria-labelledby="brief-heading">
        <div className="brief-top">
          <h2 id="brief-heading">5분 브리핑</h2>
          <span>
            약 {issue.briefMin}분 · {issue.briefing.length}개 흐름 (전체 분석 {issue.readMin}분)
          </span>
        </div>
        <p className="brief-intro">핵심만 먼저 읽고, 궁금한 소식은 본문으로 이어 보세요. 화살표가 없는 항목은 브리핑만 있습니다.</p>
        {firstId ? (
          <a className="brief-jump" href={`#sec-${firstId}`}>
            전체 분석 {issue.readMin}분으로 바로 가기 ↓
          </a>
        ) : null}
        <ol className="brief-list">
          {issue.briefing.map((item) => {
            const hasBody = analysisIds.has(item.id);
            return (
              <li key={item.id}>
                {hasBody ? (
                  <a href={`#sec-${item.id}`}>
                    {item.headline} <span aria-hidden="true">↗</span>
                  </a>
                ) : (
                  <strong>
                    {item.headline} <span className="brief-only">브리핑</span>
                  </strong>
                )}
                <p>{item.summary}</p>
              </li>
            );
          })}
        </ol>
        <div className="brief-end">
          <strong>오늘의 브리핑은 여기까지.</strong>
          {firstId ? (
            <a className="site-button" href={`#sec-${firstId}`}>
              전체 분석 {issue.readMin}분 읽기 ↓
            </a>
          ) : null}
          <a href="#subscribe">다음 브리핑 메일로 받기 ↓</a>
        </div>
      </section>

      <div className="key-box">
        <p>
          <strong>주요 키워드</strong>
          <span>{issue.keywords.join(" · ")}</span>
        </p>
        <p>
          <strong>메인 이벤트</strong>
          <span>{issue.mainEvent}</span>
        </p>
      </div>

      {publicKeynums.length ? (
        <div className="keynum">
          {publicKeynums.map((k) => (
            <div className="kn-cell" key={k.lab + k.val}>
              <div className="kn-val">{k.val}</div>
              <div className="kn-lab">{k.lab}</div>
              <div className="kn-sub">{k.sub}</div>
            </div>
          ))}
        </div>
      ) : null}

      <p className="issue-intro">{issue.intro}</p>

      <div className="timeline">
        {issue.timeline.map((t) => (
          <div className="tl-item" key={t.t + t.d}>
            <div className="tl-label">{t.t}</div>
            <div className="tl-desc">{t.d}</div>
          </div>
        ))}
      </div>

      <hr className="hr" />

      {issue.analysis.map((sec, idx) => (
        <section className="article-sec" id={`sec-${sec.id}`} key={sec.id}>
          <h2>{sec.title.startsWith(`${idx + 1}.`) ? sec.title : `${idx + 1}. ${sec.title}`}</h2>
          <ul>
            {sec.bullets.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
          {sec.images?.map((img) => (
            <figure className="ai-fig" key={img.src}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={img.src}
                alt={img.alt}
                loading="lazy"
                width={img.width}
                height={img.height}
                onError={(e) => {
                  (e.target as HTMLImageElement).closest("figure")?.remove();
                }}
              />
              <figcaption className="ai-cap">{img.caption}</figcaption>
            </figure>
          ))}
          {sec.body.map((p, pi) => (
            <div key={p.slice(0, 24)}>
              {pi === 0 ? <h3 className="body-sub">무슨 일인가</h3> : null}
              {pi === 1 ? <h3 className="body-sub">배경과 맥락</h3> : null}
              {pi === 2 ? <h3 className="body-sub">한계와 반론</h3> : null}
              <p>{p}</p>
            </div>
          ))}
          {sec.extra ? <p>{sec.extra}</p> : null}
          <blockquote className="bq-take">
            <p>
              <strong>왜 중요한가:</strong> {sec.takeaway}
            </p>
            {sec.tags?.filter((t) => t?.trim()).length ? (
              <p>
                <code>#{sec.tags.filter((t) => t?.trim()).join(" #")}</code>
              </p>
            ) : null}
          </blockquote>
          <p className="src-row">
            <span className="src-lab">출처 {sec.sources.length}</span>
            {/* 1차 출처 = kind "doc" (공식 문서·발표)인 직행 링크만. 언론 보도와
                Google News 중계 링크는 kind "news"라 배지를 받지 않는다 (P19). */}
            {sec.sources.some((s) => s.kind === "doc") ? (
              <span className="src-trust" title="공식 문서·발표 포함">1차 출처 포함</span>
            ) : null}
            {sec.sources.map((s) => (
              <a
                key={sourceHref(s) + s.handle}
                href={sourceHref(s)}
                target="_blank"
                rel="noopener noreferrer"
                title={KIND_LABEL[s.kind]}
              >
                {KIND[s.kind]} {s.handle}
              </a>
            ))}
          </p>
          <hr className="hr" />
        </section>
      ))}

      <section className="article-sec" id="mood">
        <h2>오늘의 감정·온도</h2>
        <div className="gauge-wrap">
          <div className="gauge-bar" aria-hidden="true">
            <span className="gpin g-blue">전환</span>
            <span className="gpin g-green">성장</span>
            <span className="gpin g-amber">주의</span>
            <span className="gpin g-red">과열</span>
          </div>
          <div className="gauge-ends">
            <span>차분 ←</span>
            <span>과열</span>
          </div>
        </div>
        <div className="gauge-rows">
          <div className="grow">
            <span className="gdot" style={{ background: "#4773c0" }} />
            <div>
              <b>전환</b> — {issue.mood.shift}
            </div>
          </div>
          <div className="grow">
            <span className="gdot" style={{ background: "#3a9d63" }} />
            <div>
              <b>성장</b> — {issue.mood.grow}
            </div>
          </div>
          <div className="grow">
            <span className="gdot" style={{ background: "#d99a2b" }} />
            <div>
              <b>주의</b> — {issue.mood.caution}
            </div>
          </div>
          <div className="grow">
            <span className="gdot" style={{ background: "#d3543f" }} />
            <div>
              <b>과열</b> — {issue.mood.heat}
            </div>
          </div>
        </div>
      </section>

      <hr className="hr" />

      <section className="article-sec" id="tips">
        <h2>오늘의 실무 팁 — 쉽게 풀어 쓴 사용법 {issue.tips.length}가지</h2>
        {issue.tips.map((tip, i) => (
          <p key={tip.title}>
            <strong>
              {i + 1}. {tip.title}
            </strong>
            <br />
            {withCode(tip.body)}
            {tip.via && !/^(파이프라인|pipeline|debug|test)$/i.test(tip.via.trim()) ? ` — (${tip.via})` : null}
          </p>
        ))}
      </section>

      <hr className="hr" />
      <p>
        <strong>📦 확인 방식</strong>
      </p>
      <p>{issue.method}</p>
      <p>
        <strong>🏷 라벨 가이드</strong> — 🔥 널리 퍼진 글 · 💬 댓글이 많이 붙은 글 · 🔁 리트윗 비중이 높은 글
      </p>

      <aside className="reader-subscribe" id="subscribe">
        <p className="issue-eyebrow">내일 아침에도</p>
        <p className="reader-subscribe-title">AI 흐름을 메일함에서 이어 보세요.</p>
        <p>무료 이메일 구독 · 언제든 해지할 수 있어요. 이 데모는 브라우저에만 저장합니다.</p>
        <SubscribeForm compact />
      </aside>

      <nav className="prevnext" aria-label="다른 호 둘러보기">
        {older ? (
          <Link href={`/news/${older.date}`}>
            <span className="k">← 이전 호</span>
            <span>{older.title}</span>
          </Link>
        ) : (
          <span />
        )}
        {newer ? (
          <Link href={`/news/${newer.date}`}>
            <span className="k">다음 호 →</span>
            <span>{newer.title}</span>
          </Link>
        ) : null}
      </nav>
      <p style={{ textAlign: "center", marginTop: 24, fontSize: 13 }}>
        <Link href="/#archive-all-h" style={{ color: "var(--color-muted)", textDecoration: "none" }}>
          전체 아카이브 보기 (지난 호 전체) →
        </Link>
      </p>
    </article>
  );
}
