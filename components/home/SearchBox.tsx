"use client";

import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useRouter } from "next/navigation";
import { allTokensIn, highlightTerms, tokenize } from "@/lib/search";

import { getSearchIndex, MissingSearchVersion, type Index } from "@/lib/load-search-index";

export function SearchBox({ version }: { version: string }) {
  const [index, setIndex] = useState<Index | null>(null);
  const useLatest = useRef(false);
  const [failure, setFailure] = useState<"retry" | "refresh" | null>(null);
  const pendingEnter = useRef<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [q, setQ] = useState("");
  const [chips, setChips] = useState<string[]>([]);
  const [active, setActive] = useState(-1);
  const input = useRef<HTMLInputElement>(null);
  const restoreKeyboardFocus = (detail: number) => {
    pendingEnter.current = null;
    if (detail === 0) input.current?.focus();
  };
  const prefix = useId();
  const listId = prefix + "-list";
  const router = useRouter();

  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("q");
    if (fromUrl && fromUrl.trim().length >= 2) setQ(fromUrl.trim());
  }, []);

  const query = [...chips, q.trim()].filter(Boolean).join(" ");
  const tokens = tokenize(query);
  const searching = query.replace(/\s/g, "").length >= 2;
  useEffect(() => {
    if (searching) setAttempt((n) => n || 1);
  }, [searching]);

  useEffect(() => {
    if (!attempt) return;
    setFailure(null);
    const controller = new AbortController();
    let active = true;
    const timeout = window.setTimeout(() => controller.abort(), 20000);
    getSearchIndex(version, useLatest.current, controller.signal)
      .then((data) => { if (active) setIndex(data); })
      .catch((err: unknown) => {
        if (active) {
          pendingEnter.current = null;
          setFailure(err instanceof MissingSearchVersion ? "refresh" : "retry");
        }
      })
      .finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [attempt, version]);

  const results = useMemo(() => {
    if (!searching || !index) return [];
    const { newsIndex, repoIndex } = index;
    const news: {
      kind: "뉴스";
      title: string;
      snippet: string;
      href: string;
      sec?: string;
    }[] = [];
    for (const i of newsIndex) {
      let best: { href: string; snippet: string; sec?: string } | null = null;
      for (const sec of i.sections ?? []) {
        const blob = `${sec.title} ${sec.text}`.toLowerCase();
        if (!allTokensIn(blob, tokens)) continue;
        best = {
          href: `/news/${i.date}#sec-${sec.id}`,
          snippet: sec.text.slice(0, 140),
          sec: sec.title.replace(/^\d+\.\s*/, ""),
        };
        break;
      }
      if (!best) {
        const blob = `${i.title} ${i.heroline} ${i.dek} ${i.intro} ${i.briefing} ${i.analysis}`.toLowerCase();
        if (allTokensIn(blob, tokens)) {
          best = { href: `/news/${i.date}`, snippet: i.dek };
        }
      }
      if (best) {
        news.push({ kind: "뉴스", title: `${i.date} ${i.title}`, ...best });
      }
      if (news.length >= 6) break;
    }
    const repos = repoIndex
      .filter((r) => allTokensIn(`${r.name} ${r.repo} ${r.oneLiner} ${r.subcategory}`.toLowerCase(), tokens))
      .slice(0, 4)
      .map((h) => ({ kind: "레포" as const, title: h.name, snippet: h.oneLiner, href: `/repos/${h.slug}`, sec: undefined as string | undefined }));
    return [...news, ...repos];
  }, [searching, tokens, index]);

  const activeId = active >= 0 && results[active] ? listId + "-" + active : undefined;
  useEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
  }, [activeId]);

  const go = (href: string) => {
    setQ("");
    setChips([]);
    setActive(-1);
    router.push(href);
  };

  // A quick Enter on a slow connection is honored only while the same query is still focused.
  useEffect(() => {
    if (!index || pendingEnter.current === null) return;
    const term = pendingEnter.current;
    pendingEnter.current = null;
    if (term === query && document.activeElement === input.current && results[0]) {
      setQ("");
      setChips([]);
      setActive(-1);
      router.push(results[0].href);
    }
  }, [index, query, results, router]);

  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (e.key !== "Enter" || e.shiftKey) pendingEnter.current = null;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!results.length) return;
      e.preventDefault();
      setActive((i) => {
        const next = e.key === "ArrowDown" ? i + 1 : i - 1;
        if (next < 0) return results.length - 1;
        if (next >= results.length) return 0;
        return next;
      });
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (e.shiftKey) {
        const term = q.trim();
        if (term.length >= 2 && !chips.includes(term)) {
          setActive(-1);
          setChips((c) => [...c, term]);
          setQ("");
        }
        return;
      }
      if (active >= 0 && results[active]) {
        go(results[active].href);
        return;
      }
      if (results[0]) go(results[0].href);
      else if (!index && !failure && searching) pendingEnter.current = query;
      return;
    }
    if (e.key === "Backspace" && !q && chips.length) {
      setActive(-1);
      setChips((c) => c.slice(0, -1));
    }
    if (e.key === "Escape") {
      setQ("");
      setChips([]);
      setActive(-1);
    }
  };

  return (
    <div className="side-card site-search" id="site-search">
      <div className="section-label">
        <label htmlFor="search-input">기사·레포 검색</label>
      </div>
      <div style={{ position: "relative" }}>
        <input
          ref={input}
          id="search-input"
          type="search"
          placeholder="기사 본문 · 레포 검색"
          autoComplete="off"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={results.length > 0}
          aria-controls={results.length ? listId : undefined}
          aria-describedby={prefix + "-help"}
          aria-activedescendant={activeId}
          value={q}
          onBlur={() => { pendingEnter.current = null; }}
          onChange={(e) => {
            pendingEnter.current = null;
            setQ(e.target.value);
            setActive(-1);
          }}
          onKeyDown={onKey}
        />
        {q || chips.length ? (
          <button
            type="button"
            className="search-clear"
            aria-label="검색어 지우기"
            onClick={(e) => {
              restoreKeyboardFocus(e.detail);
              setQ("");
              setChips([]);
              setActive(-1);
            }}
          >
            ×
          </button>
        ) : null}
      </div>
      <p id={prefix + "-help"} className="sr-only">
        위아래 화살표로 결과를 고르고 Enter로 엽니다. Shift+Enter는 지금 검색어를 고정하고 그 결과 안에서 다시 찾습니다.
      </p>
      {chips.length ? (
        <div className="search-chips">
          {chips.map((c) => (
            <button key={c} type="button" className="search-chip" onClick={(e) => { restoreKeyboardFocus(e.detail); setActive(-1); setChips((all) => all.filter((x) => x !== c)); }}>
              {c} ×
            </button>
          ))}
          <span className="search-scope">이 결과 안에서 다시 찾습니다</span>
        </div>
      ) : null}
      {q.trim().length >= 2 ? (
        <div className="search-meta-row">
          <button
            type="button"
            className="search-refine"
            title="Shift+Enter"
            onClick={(e) => {
              const term = q.trim();
              if (term.length >= 2 && !chips.includes(term)) {
                restoreKeyboardFocus(e.detail);
                setActive(-1);
                setChips((c) => [...c, term]);
                setQ("");
              }
            }}
          >
            이 결과 안에서 좁히기
          </button>
        </div>
      ) : null}
      {searching && !index ? (
        <div role="status">
          {failure ? (
            <>
              {failure === "refresh" ? "검색 데이터가 갱신되었거나 일시적으로 연결할 수 없습니다." : "검색 데이터를 불러오지 못했습니다."}{" "}
              <button type="button" className="search-refine" onClick={(e) => {
                restoreKeyboardFocus(e.detail);
                if (failure === "refresh") useLatest.current = true;
                setFailure(null);
                setAttempt((n) => n + 1);
              }}>{failure === "refresh" ? "최신 데이터로 다시 시도" : "다시 시도"}</button>
            </>
          ) : "검색 데이터를 불러오는 중입니다."}
        </div>
      ) : null}
      {searching && index && results.length === 0 ? (
        <div id="search-empty" style={{ marginTop: 10, fontSize: 13, color: "var(--color-muted)", textAlign: "center", padding: "12px 0" }}>
          검색 결과 없음
        </div>
      ) : null}
      {results.length > 0 ? (
        <div className="search-results" id={listId} role="listbox">
          {results.map((r, i) => (
            <button
              key={r.href + r.title}
              type="button"
              className="search-hit search-opt"
              role="option"
              id={listId + "-" + i}
              tabIndex={-1}
              aria-selected={i === active}
              onClick={() => go(r.href)}
            >
              <span className="k">{r.kind}</span>
              <span className="t">
                {highlightTerms(r.title, tokens).map((p, idx) =>
                  p.hit ? (
                    <mark className="search-mark" key={idx}>
                      {p.t}
                    </mark>
                  ) : (
                    <span key={idx}>{p.t}</span>
                  ),
                )}
              </span>
              {r.sec ? <span className="search-sec">▸ {r.sec}</span> : null}
              <span className="s">{r.snippet}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
