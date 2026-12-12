"""DOM tree inspection and hierarchical extraction utilities for Obscura."""

from __future__ import annotations

import json
from typing import Any, Literal

from .obscura_client import ObscuraMCPClient
from .schemas import build_tree_record

TreeMode = Literal["auto", "headings", "nested_list", "aria_tree", "details"]


def build_inspect_structure_js() -> str:
    """Return a JS IIFE that profiles the current page's DOM structure."""
    return r"""(() => {
  const headings = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6'));
  const headingCounts = {};
  for (const h of headings) {
    headingCounts[h.tagName] = (headingCounts[h.tagName] || 0) + 1;
  }
  const ariaTrees = document.querySelectorAll('[role="tree"]').length;
  const ariaTreeItems = document.querySelectorAll('[role="treeitem"]').length;
  const detailsCount = document.querySelectorAll('details').length;
  const nestedLists = document.querySelectorAll('li > ul, li > ol').length;
  const tables = document.querySelectorAll('table').length;
  const links = document.querySelectorAll('a[href]').length;
  const navLinks = document.querySelectorAll('nav a[href], aside a[href]').length;
  const mainEl = document.querySelector('main, article, [role="main"]');
  return JSON.stringify({
    url: location.href,
    title: document.title || '',
    has_main_container: Boolean(mainEl),
    heading_counts: headingCounts,
    total_headings: headings.length,
    aria_trees: ariaTrees,
    aria_tree_items: ariaTreeItems,
    details_elements: detailsCount,
    nested_lists: nestedLists,
    tables: tables,
    total_links: links,
    nav_or_sidebar_links: navLinks,
    body_text_length: (document.body?.innerText || '').trim().length
  });
})()"""


def build_extract_tree_js(
    mode: TreeMode = "auto",
    root_selector: str | None = None,
    include_empty: bool = False,
) -> str:
    """Return a JS IIFE that extracts a hierarchical tree from the DOM."""
    mode_json = json.dumps(mode)
    selector_json = json.dumps(root_selector or "")
    include_empty_json = "true" if include_empty else "false"

    return f"""(() => {{
  const MODE = {mode_json};
  const ROOT_SELECTOR = {selector_json};
  const INCLUDE_EMPTY = {include_empty_json};
  const BASE_URL = location.href.split('#')[0];

  const clean = (s) => (s || '').replace(/\\s+/g, ' ').trim();

  const pickRoot = () => {{
    if (ROOT_SELECTOR) {{
      const el = document.querySelector(ROOT_SELECTOR);
      if (el) return el;
    }}
    return document.querySelector('main, article, [role="main"]') || document.body;
  }};

  const root = pickRoot();
  if (!root) {{
    return JSON.stringify({{ mode_used: 'none', url: location.href, nodes: [] }});
  }}

  const isHiddenOrNoise = (el) => {{
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG', 'TEMPLATE'].includes(tag)) return true;
    if (!ROOT_SELECTOR && ['NAV', 'HEADER', 'FOOTER', 'ASIDE'].includes(tag)) return true;
    return false;
  }};

  const extractHeadingTree = () => {{
    const nodes = [];
    const stack = [];
    let currentContent = [];
    let currentAnchor = '';
    let hasSeenHeading = false;

    const flush = () => {{
      if (!hasSeenHeading || stack.length === 0) return;
      const content = clean(currentContent.join(' '));
      const levels = stack.map((item) => item.label);
      const url = currentAnchor ? `${{BASE_URL}}#${{currentAnchor}}` : location.href;
      nodes.push({{ levels, content, url, has_children: false }});
    }};

    const markParentHasChildren = (newLevel) => {{
      for (let i = nodes.length - 1; i >= 0; i--) {{
        if (nodes[i].levels.length < newLevel) {{
          nodes[i].has_children = true;
          break;
        }}
      }}
    }};

    const walk = (el) => {{
      if (!el) return;
      if (el.nodeType === 3) {{
        const txt = clean(el.textContent);
        if (txt && hasSeenHeading) currentContent.push(txt);
        return;
      }}
      if (el.nodeType !== 1 || isHiddenOrNoise(el)) return;

      const tag = el.tagName;
      const hMatch = /^H([1-6])$/.exec(tag);
      if (hMatch) {{
        const hLevel = parseInt(hMatch[1], 10);
        const hText = clean(el.innerText || el.textContent);
        if (!hText) return;

        flush();
        while (stack.length > 0 && stack[stack.length - 1].level >= hLevel) {{
          stack.pop();
        }}
        if (stack.length > 0) {{
          markParentHasChildren(stack.length + 1);
        }}
        const anchorEl = el.id ? el : el.querySelector('[id], a[name]');
        currentAnchor = (anchorEl && (anchorEl.id || anchorEl.getAttribute('name'))) || '';
        stack.push({{ level: hLevel, label: hText }});
        currentContent = [];
        hasSeenHeading = true;
        return;
      }}

      if (['P', 'PRE', 'BLOCKQUOTE', 'DT', 'DD', 'FIGCAPTION'].includes(tag)) {{
        const txt = clean(el.innerText || el.textContent);
        if (txt && hasSeenHeading) currentContent.push(txt);
        return;
      }}

      if (tag === 'TABLE') {{
        const rows = Array.from(el.querySelectorAll('tr')).map((tr) =>
          Array.from(tr.querySelectorAll('th, td')).map((c) => clean(c.innerText || c.textContent)).join(' | ')
        ).filter(Boolean);
        if (rows.length && hasSeenHeading) currentContent.push(rows.join(' ; '));
        return;
      }}

      if (tag === 'LI') {{
        const clone = el.cloneNode(true);
        clone.querySelectorAll('ul, ol').forEach((sub) => sub.remove());
        const ownTxt = clean(clone.innerText || clone.textContent);
        if (ownTxt && hasSeenHeading) currentContent.push(ownTxt);
        for (const child of el.children) {{
          if (child.tagName === 'UL' || child.tagName === 'OL') walk(child);
        }}
        return;
      }}

      for (const child of el.childNodes) {{
        walk(child);
      }}
    }};

    walk(root);
    flush();

    return nodes.filter((n) => INCLUDE_EMPTY || n.content.length > 0 || !n.has_children);
  }};

  const extractNestedListTree = () => {{
    const nodes = [];
    const topLists = Array.from(root.querySelectorAll('ul, ol')).filter(
      (list) => !list.parentElement?.closest('ul, ol')
    );

    const walkLi = (li, prefix) => {{
      const clone = li.cloneNode(true);
      clone.querySelectorAll('ul, ol').forEach((sub) => sub.remove());
      const anchor = li.querySelector(':scope > a[href], :scope > span > a[href], :scope > div > a[href]');
      const label = clean(anchor ? (anchor.innerText || anchor.textContent) : (clone.innerText || clone.textContent));
      if (!label) return;

      const fullClone = clone;
      let content = '';
      if (anchor) {{
        const descClone = fullClone.cloneNode(true);
        const firstA = descClone.querySelector('a');
        if (firstA) firstA.remove();
        content = clean(descClone.innerText || descClone.textContent).replace(/^[:\\-–—]+\\s*/, '');
      }}

      const path = [...prefix, label];
      const subLists = Array.from(li.children).filter((c) => c.tagName === 'UL' || c.tagName === 'OL');
      const href = anchor ? anchor.href : location.href;

      if (subLists.length === 0 || content || INCLUDE_EMPTY) {{
        nodes.push({{ levels: path, content, url: href }});
      }}
      for (const sub of subLists) {{
        for (const childLi of sub.children) {{
          if (childLi.tagName === 'LI') walkLi(childLi, path);
        }}
      }}
    }};

    for (const list of topLists) {{
      if (isHiddenOrNoise(list)) continue;
      for (const child of list.children) {{
        if (child.tagName === 'LI') walkLi(child, []);
      }}
    }}
    return nodes;
  }};

  const extractAriaTree = () => {{
    const nodes = [];
    const trees = Array.from(root.querySelectorAll('[role="tree"]'));
    const walkItem = (item, prefix) => {{
      const clone = item.cloneNode(true);
      clone.querySelectorAll('[role="treeitem"], [role="group"]').forEach((sub) => sub.remove());
      const label = clean(clone.innerText || clone.textContent);
      if (!label) return;
      const path = [...prefix, label];
      const childItems = Array.from(item.querySelectorAll(':scope > [role="group"] > [role="treeitem"], :scope > [role="treeitem"]'));
      const anchor = item.querySelector(':scope > a[href]');
      const href = anchor ? anchor.href : location.href;
      if (childItems.length === 0 || INCLUDE_EMPTY) {{
        nodes.push({{ levels: path, content: '', url: href }});
      }}
      for (const child of childItems) walkItem(child, path);
    }};
    for (const tree of trees) {{
      const topItems = Array.from(tree.querySelectorAll(':scope > [role="treeitem"], :scope > [role="group"] > [role="treeitem"]'));
      for (const item of topItems) walkItem(item, []);
    }}
    return nodes;
  }};

  const extractDetailsTree = () => {{
    const nodes = [];
    const topDetails = Array.from(root.querySelectorAll('details')).filter(
      (d) => !d.parentElement?.closest('details')
    );
    const walkDetails = (det, prefix) => {{
      const summary = det.querySelector(':scope > summary');
      const label = clean(summary ? (summary.innerText || summary.textContent) : 'Section');
      const path = [...prefix, label];
      const clone = det.cloneNode(true);
      clone.querySelectorAll('summary, details').forEach((sub) => sub.remove());
      const content = clean(clone.innerText || clone.textContent);
      const childDetails = Array.from(det.children).filter((c) => c.tagName === 'DETAILS');
      if (content || childDetails.length === 0 || INCLUDE_EMPTY) {{
        nodes.push({{ levels: path, content, url: location.href }});
      }}
      for (const child of childDetails) walkDetails(child, path);
    }};
    for (const d of topDetails) walkDetails(d, []);
    return nodes;
  }};

  let modeUsed = MODE;
  let nodes = [];
  if (MODE === 'headings') {{
    nodes = extractHeadingTree();
  }} else if (MODE === 'nested_list') {{
    nodes = extractNestedListTree();
  }} else if (MODE === 'aria_tree') {{
    nodes = extractAriaTree();
  }} else if (MODE === 'details') {{
    nodes = extractDetailsTree();
  }} else {{
    const candidates = [
      ['aria_tree', extractAriaTree()],
      ['details', extractDetailsTree()],
      ['headings', extractHeadingTree()],
      ['nested_list', extractNestedListTree()],
    ];
    candidates.sort((a, b) => {{
      const score = (arr) => arr.reduce((acc, n) => acc + n.levels.length + (n.content ? 3 : 0), 0);
      return score(b[1]) - score(a[1]);
    }});
    modeUsed = candidates[0][0];
    nodes = candidates[0][1];
  }}

  return JSON.stringify({{
    mode_used: modeUsed,
    url: location.href,
    title: document.title || '',
    nodes
  }});
}})()"""


def build_extract_main_content_js(content_selector: str | None = None) -> str:
    """Return a JS IIFE that extracts clean main text from the current page."""
    sel_json = json.dumps(content_selector or "")
    return f"""(() => {{
  const SEL = {sel_json};
  let target = SEL ? document.querySelector(SEL) : null;
  if (!target) {{
    target = document.querySelector('main, article, [role="main"]') || document.body;
  }}
  const clone = target ? target.cloneNode(true) : null;
  if (clone) {{
    clone.querySelectorAll('script, style, noscript, svg').forEach((el) => el.remove());
  }}
  const text = clone ? (clone.innerText || clone.textContent || '').replace(/\\s+/g, ' ').trim() : '';
  return JSON.stringify({{
    url: location.href,
    title: document.title || '',
    content: text
  }});
}})()"""


def extract_tree_records(
    client: ObscuraMCPClient,
    mode: TreeMode = "auto",
    root_selector: str | None = None,
    prefix_levels: list[str] | None = None,
    include_empty: bool = False,
) -> dict[str, Any]:
    """Run the tree extractor in Obscura and normalize records into level1..levelN + content."""
    raw = client.evaluate(
        build_extract_tree_js(
            mode=mode,
            root_selector=root_selector,
            include_empty=include_empty,
        )
    )
    if isinstance(raw, str):
        raw = json.loads(raw)

    prefix = [str(p).strip() for p in (prefix_levels or []) if str(p).strip()]
    records: list[dict[str, Any]] = []
    for node in raw.get("nodes", []):
        levels = prefix + list(node.get("levels", []))
        content = node.get("content", "")
        url = node.get("url") or raw.get("url")
        records.append(build_tree_record(levels=levels, content=content, source_url=url))

    return {
        "mode_used": raw.get("mode_used", mode),
        "url": raw.get("url", ""),
        "title": raw.get("title", ""),
        "records": records,
    }
