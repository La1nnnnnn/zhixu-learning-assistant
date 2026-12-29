"""Recover bounded document scopes from headings and title-only slides.

Metadata only: existing vectors and chunks remain unchanged. Text from another
file is never included, and uncertain slide layouts retain page-level scope.
"""
from functools import lru_cache
from pathlib import Path
import re


@lru_cache(maxsize=32)
def _markdown_headings(filename, modified, size):
    data = Path(filename).read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("gb18030")
    stack, nodes, fenced = [], [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        match = re.match(r"^(#{1,6})\s+(.+)", line) if not fenced else None
        if not match:
            continue
        level, title = len(match[1]), match[2].strip()
        stack = [node for node in stack if node["level"] < level]
        path = " / ".join([node["title"] for node in stack] + [title])
        node = {"title": title, "path": path, "location": path[-240:], "level": level,
                "parent": stack[-1]["path"] if stack else None, "order": len(nodes)}
        nodes.append(node)
        stack.append(node)
    return nodes


def markdown_scopes(path, texts):
    stat = path.stat()
    headings = _markdown_headings(str(path), stat.st_mtime_ns, stat.st_size)
    by_path = {node["path"]: node for node in headings}
    path_counts = {}
    for node in headings:
        path_counts[node['path']] = path_counts.get(node['path'], 0) + 1
    # Ambiguous repeated/truncated paths must not connect unrelated sections.
    by_location = {}
    for node in headings:
        by_location.setdefault(node["location"], []).append(node)
    scopes = {}
    roots = [node for node in headings if node["parent"] is None]
    for location in texts:
        matches = by_location.get(location, [])
        if len(matches) != 1:
            continue
        node = matches[0]
        ancestor, ambiguous = node, False
        while ancestor:
            if path_counts[ancestor['path']] != 1 or len(by_location.get(ancestor['location'], [])) != 1:
                ambiguous = True; break
            ancestor = by_path.get(ancestor['parent'])
        if ambiguous:
            continue
        parent = by_path.get(node["parent"])
        # Never inflate every ordinary chapter into the whole book title.
        global_title = parent and len(roots) == 1 and parent["level"] == 1 and parent["parent"] is None
        scope = parent if parent and not global_title else node
        members = [item["location"] for item in headings
                   if item["location"] in texts and (item["path"] == scope["path"] or item["path"].startswith(scope["path"] + " / "))]
        if scope['parent'] is None and scope['level'] == 1 and len(roots) == 1:
            members = [location]
        if members:
            scopes[location] = {"key": scope["path"], "heading_path": scope["path"],
                                "locations": list(dict.fromkeys(members)), "method": "markdown-heading-parent"}
    return scopes


@lru_cache(maxsize=16)
def _slide_titles(filename, modified, size):
    from pptx import Presentation
    deck = Presentation(filename)
    titles = {}

    def lines(shapes):
        values = []
        for shape in shapes:
            if hasattr(shape, "shapes"):
                values.extend(lines(shape.shapes))
            if shape.has_text_frame:
                values.extend(value.strip() for value in shape.text.splitlines() if value.strip())
            if shape.has_table:
                values.append(" ".join(cell.text for row in shape.table.rows for cell in row.cells))
        return values

    for index, slide in enumerate(deck.slides, 1):
        values = lines(slide.shapes)
        if len(values) == 1 and 4 <= len(values[0]) <= 80:
            titles[index] = values[0]
    return titles


def presentation_scopes(path, texts):
    stat = path.stat()
    titles = _slide_titles(str(path), stat.st_mtime_ns, stat.st_size)
    pages = sorted(int(match[1]) for location in texts if (match := re.fullmatch(r"幻灯片 (\d+)", location)))
    # A one-line native title alone is not sufficient: image-heavy body slides
    # have substantial OCR text and must not become chapter dividers.
    dividers = [page for page, title in titles.items() if page in pages
                and len(re.sub(r"\s", "", texts["幻灯片 " + str(page)])) <= max(80, len(title) + 24)]
    scopes = {}
    for offset, page in enumerate(dividers):
        end = dividers[offset + 1] if offset + 1 < len(dividers) else (pages[-1] + 1 if pages else page + 1)
        members = ["幻灯片 " + str(number) for number in pages if page <= number < end]
        if len(members) > 1:
            location = "幻灯片 " + str(page)
            scopes[location] = {"key": location, "heading_path": titles[page], "locations": members,
                                "method": "title-only-slide-range"}
    return scopes


def source_scopes(row, texts):
    try:
        path = Path(row["path"])
        if path.suffix.lower() == ".md":
            return markdown_scopes(path, texts)
        if path.suffix.lower() == ".pptx":
            return presentation_scopes(path, texts)
    except Exception:
        # Structure is optional; an unreadable original or unsupported layout
        # must never hide already-indexed text.
        pass
    return {}
