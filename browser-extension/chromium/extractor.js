(() => {
  const clean = (s) =>
    String(s || "")
      .replace(/\s+/g, " ")
      .trim();

  const meta = (sel) => {
    const el = document.querySelector(sel);
    return clean(el?.getAttribute("content") || el?.textContent || "");
  };

  const urlObj = new URL(location.href);
  const host = urlObj.hostname.replace(/^www\./, "").toLowerCase();

  const isX = host === "x.com" || host === "twitter.com";
  const isReddit = host === "reddit.com" || host.endsWith(".reddit.com");
  const isHN = host === "news.ycombinator.com";
  const isSubstack =
    host.endsWith(".substack.com") ||
    Boolean(document.querySelector('meta[name="generator"][content*="Substack" i], .available-content .body.markup'));
  const isMedium =
    host === "medium.com" ||
    host.endsWith(".medium.com") ||
    Boolean(document.querySelector('meta[property="al:ios:app_name"][content="Medium"]'));
  const isWikipedia = host.endsWith(".wikipedia.org") || host === "wikipedia.org";
  const isDocs =
    Boolean(
      document.querySelector(
        ".markdown-body, .theme-doc-markdown, .rst-content, .vp-doc, .md-content article, #main-content article"
      )
    ) || /(^docs\.|developer\.mozilla\.org|readthedocs)/i.test(host);

  // Resolve canonical URL
  let finalUrl = location.href;
  const canonicalHref = document.querySelector('link[rel="canonical"]')?.getAttribute("href");
  if (canonicalHref && !isHN && !isX) {
    try {
      const resolved = new URL(canonicalHref, location.href);
      if (resolved.protocol === "http:" || resolved.protocol === "https:") {
        finalUrl = resolved.href;
      }
    } catch {}
  }

  // Respect access restrictions: detect paywall markers WITHOUT bypassing anything.
  let paywalled = false;
  try {
    const ldScripts = document.querySelectorAll('script[type="application/ld+json"]');
    for (const s of ldScripts) {
      const raw = s.textContent || "";
      if (/"isAccessibleForFree"\s*:\s*(false|"False"|"false")/i.test(raw)) {
        paywalled = true;
        break;
      }
    }
  } catch {}
  if (!paywalled) {
    const gate = document.querySelector(
      '.paywall, [data-paywall="true"], [data-testid="paywall"], .meteredContent .paywall, .paywall-title, .subscriber-only-wall'
    );
    if (gate && gate.offsetParent !== null) {
      paywalled = true;
    }
  }

  // Title extraction
  let rawTitle = "";
  if (isHN) {
    rawTitle = clean(document.querySelector(".titleline > a, .storylink")?.textContent) || clean(document.title);
  } else if (isWikipedia) {
    rawTitle = clean(document.querySelector("#firstHeading")?.textContent) || clean(document.title);
  } else if (isX) {
    rawTitle =
      clean(document.querySelector('[data-testid="twitter-article-title"]')?.textContent) ||
      meta('meta[property="og:title"]') ||
      clean(document.title);
  } else {
    rawTitle =
      meta('meta[property="og:title"]') ||
      meta('meta[name="twitter:title"]') ||
      clean(document.querySelector("article h1, main h1, h1")?.textContent) ||
      clean(document.title);
  }
  const title =
    rawTitle.replace(/\s+[|\u2014\u2013-]\s+[^|\u2014\u2013-]{2,42}$/, "").trim() ||
    rawTitle ||
    host;

  // Source / publication
  let source =
    meta('meta[property="og:site_name"]') ||
    meta('meta[name="application-name"]') ||
    host;
  if (isX) source = "X";
  else if (isHN) source = "Hacker News";
  else if (isWikipedia) source = "Wikipedia";
  else if (isReddit) {
    const m = urlObj.pathname.match(/^\/r\/([^/]+)/i);
    source = m ? "r/" + m[1] : "Reddit";
  } else if (isSubstack && (!source || source === host)) {
    source = "Substack";
  } else if (isMedium && (!source || source === host)) {
    source = "Medium";
  }

  // Author
  let author =
    meta('meta[name="author"]') ||
    meta('meta[property="article:author"]') ||
    meta('meta[name="twitter:creator"]') ||
    clean(document.querySelector('[rel="author"], .byline-name, .author-name')?.textContent);
  if (author && /^https?:\/\//i.test(author)) author = "";
  if (isX && !author) {
    const m = urlObj.pathname.match(/^\/([^/]+)\/(?:status|article)\//i);
    if (m) author = "@" + m[1];
  } else if (isHN && !author) {
    author = clean(document.querySelector(".hnuser")?.textContent);
  }

  // Lead image
  const rawImg =
    meta('meta[property="og:image"]') ||
    meta('meta[name="twitter:image"]') ||
    document.querySelector("article img[src], main img[src], .mw-parser-output img[src]")?.getAttribute("src") ||
    "";
  let leadImage = "";
  if (rawImg) {
    try {
      const u = new URL(rawImg, location.href);
      if (u.protocol === "http:" || u.protocol === "https:") leadImage = u.href;
    } catch {}
  }

  const summary =
    meta('meta[property="og:description"]') ||
    meta('meta[name="description"]') ||
    "";

  const extractBlocks = (root) => {
    if (!root) return "";
    const clone = root.cloneNode(true);
    clone
      .querySelectorAll(
        'script,style,noscript,nav,footer,aside,form,button,svg,iframe,canvas,[role="navigation"],[role="complementary"],[aria-hidden="true"],.comments,#comments,.related,.newsletter,.share,.social,.mw-editsection,.navbox,.reflist,.toc,.hatnote,.sidebar,.table-of-contents'
      )
      .forEach((n) => n.remove());

    const parts = [];
    const seen = new Set();
    const nodes = clone.querySelectorAll("p, h2, h3, blockquote, pre, li");
    let totalLen = 0;
    for (const node of nodes) {
      if (node.closest("nav, footer, aside")) continue;
      const text = clean(node.innerText || node.textContent);
      if (text.length < 24) continue;
      if (seen.has(text)) continue;
      seen.add(text);
      parts.push(text);
      totalLen += text.length + 2;
      if (totalLen > 36000) break;
    }
    if (parts.length >= 2) return parts.join("\n\n").slice(0, 38000);
    return clean(clone.innerText || clone.textContent).slice(0, 38000);
  };

  let body = "";
  if (paywalled) {
    // Do not attempt to scrape behind paywall; capture only visible public summary.
    body = summary;
  } else if (isX) {
    const xRoot =
      document.querySelector('[data-testid="twitterArticleReadView"]') ||
      document.querySelector("article");
    const tweets = Array.from(document.querySelectorAll('[data-testid="tweetText"]'))
      .map((n) => clean(n.innerText || n.textContent))
      .filter((t) => t.length > 15);
    body = extractBlocks(xRoot);
    if (tweets.length && tweets.join("\n\n").length > body.length) {
      body = tweets.join("\n\n");
    }
  } else if (isHN) {
    const topText = clean(document.querySelector(".toptext")?.innerText || "");
    const comments = Array.from(document.querySelectorAll(".commtext"))
      .slice(0, 6)
      .map((n) => clean(n.innerText || n.textContent))
      .filter((t) => t.length > 30);
    body = [topText, ...comments].filter(Boolean).join("\n\n").slice(0, 24000);
  } else if (isWikipedia) {
    body = extractBlocks(document.querySelector("#mw-content-text .mw-parser-output") || document.querySelector("#mw-content-text"));
  } else if (isReddit) {
    const postRoot =
      document.querySelector('shreddit-post [slot="text-body"]') ||
      document.querySelector('[data-test-id="post-content"]') ||
      document.querySelector(".expando .usertext-body") ||
      document.querySelector("article, main");
    body = extractBlocks(postRoot);
  } else if (isSubstack) {
    body = extractBlocks(
      document.querySelector(".available-content .body.markup, .body.markup, article")
    );
  } else if (isMedium) {
    body = extractBlocks(document.querySelector("article, main"));
  } else if (isDocs) {
    body = extractBlocks(
      document.querySelector(
        ".theme-doc-markdown, .vp-doc, .md-content article, .markdown-body, .rst-content, main article, article, main"
      )
    );
  } else {
    const candidates = [
      document.querySelector("article"),
      document.querySelector('[role="main"]'),
      document.querySelector("main"),
      document.querySelector(".post-content, .article-content, .entry-content, .prose, .story-body"),
      document.body,
    ].filter(Boolean);
    for (const cand of candidates) {
      const text = extractBlocks(cand);
      if (text.length > body.length) body = text;
      if (body.length >= 900) break;
    }
  }

  const finalSummary = summary.slice(0, 280) || body.split(/\n+/)[0]?.slice(0, 240) || "";
  const effectiveText = body || finalSummary || title;
  const wordCount = effectiveText.split(/\s+/).filter(Boolean).length;
  const readingTimeMin = Math.max(1, Math.round(wordCount / 225));
  const extractionStatus = paywalled
    ? "paywalled"
    : body.length >= 160
      ? "extracted"
      : "pending";

  return {
    url: finalUrl,
    title: title.slice(0, 260),
    source: source.slice(0, 80),
    author: author ? author.slice(0, 100) : "",
    leadImage,
    readingTimeMin,
    wordCount,
    summary: finalSummary,
    body: body || finalSummary,
    kind: "article",
    extractionStatus,
  };
})();
