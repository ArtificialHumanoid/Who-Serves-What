"""Read and verify Fireworks' serverless adapter compatibility matrix."""

import re
from urllib.parse import unquote, urldefrag, urljoin

from ._sources import CollectionError, digest, grid, outside_code, section_lines

GUIDE = "https://docs.fireworks.ai/serverless/specialized-model-inference/overview"
MATRIX = "https://docs.fireworks.ai/models/serving-compatibility"
SUPPORTED = "## Supported models and limits"
RULE = "fireworks-smi-2"
# A guide link locates the table. It cannot establish that a new heading
# still covers externally trained adapters. Review the entire heading path.
_HEADING = "what loads on smi"
_LINK_LABELS = {_HEADING, "smi compatibility"}
_TITLES = _LINK_LABELS | {"adapter support"}
# Reviewed introductory prose above the SMI section, excluding other tables
# and sibling sections. A new restriction here can change every intersection.
_DOC_INDEX = "c245f7d1c7193685507089d6ce4fc8943cba34f99f506e4b396b09ae55614898"
_PARENTS = {
    "serving compatibility for custom models and lora adapters": "f809e9b9aca18d681aa529fa09a244ba8335a1df4c10a8ed317f1691dec4158d",
    "lora adapters with multi-lora and smi": "9c077133e72cea19ca521aa8cc2db3765bb1be8cd3ef1d083f01eba67225b006",
}
# The reviewed legend says that a blocked adapter fails to load, ignored
# weights are skipped, and a dash means the layer is absent. Ignore line wraps.
_LEGEND = "d017959c771c81dd5a4bbb621dccb74d3c5bbd6b56207d5fbb15318dfa0e815e"
_MARKS = {"✅": "supported", "❌": "blocked", "Ignored": "ignored", "—": "unspecified"}
_AXES = {"base model": "model", "model name": "model", "lora target": "target"}
# The longer names are also the keys used in adapter comparisons.
_TARGETS = {
    name.lower(): name
    for name in (
        "Attention",
        "Attention indexer",
        "Dense MLP layers",
        "Shared expert",
        "Routed experts, shared-outer layout",
        "Routed experts, per-expert layout",
    )
}
for _layout in ("shared-outer", "per-expert"):
    _TARGETS[f"routed experts ({_layout})"] = f"Routed experts, {_layout} layout"


def label(text):
    """Remove one enclosing pair of emphasis marks without shortening a name."""
    text = text.strip()
    match = re.fullmatch(r"(\*\*|__|\*|_)(\S(?:.*\S)?)\1", text)
    return match[2] if match and match[1] not in match[2] else text


def field(text):
    return " ".join(label(text).lower().split())


def _guide_anchors(guide):
    """Resolve explicit compatibility references without fetching their destinations."""
    anchors = set()
    for line in outside_code(guide):
        # Mask inline examples without turning a longer label into a match.
        line = re.sub(r"(`+).*?\1", "``", line)
        for title, href in re.findall(r"(?<!!)\[([^][]+)\]\(([^)]*)\)", line):
            if field(title) not in _LINK_LABELS:
                continue
            href = re.sub(r"""[ \t]+(?:"[^"]*"|'[^']*')$""", "", href.strip())
            try:
                page, anchor = urldefrag(urljoin(GUIDE, href))
            except ValueError:
                raise CollectionError("Invalid SMI compatibility link") from None
            if page not in (MATRIX, MATRIX + ".md") or not anchor:
                raise CollectionError(
                    "Expected an SMI link to the compatibility page and section"
                )
            anchors.add(unquote(anchor))
    return anchors


def _check_context(lines, headings, path):
    """Check the page introduction and the lead under each enclosing heading."""
    # The site can prepend search metadata and a documentation index.
    intro = "\n".join(lines[: next(iter(headings))])
    intro = re.sub(r"\A---\nagent:\n(?:[ \t].*\n)*---(?:\n|$)", "", intro)
    prose = " ".join(intro.split())
    if prose and digest(prose) != _DOC_INDEX:
        raise CollectionError("Unrecognized introduction to the compatibility page")
    for start in path[:-1]:
        _, title = headings[start]
        expected = _PARENTS.get(field(title))
        if not expected:
            raise CollectionError(f"Unrecognized parent of the SMI section {title!r}")
        end = next(i for i in headings if i > start)
        words = [
            word
            for line in lines[start + 1 : end]
            if not line.lstrip().startswith("|")
            for word in line.split()
        ]
        if words and digest(" ".join(words)) != expected:
            raise CollectionError(f"Unrecognized introduction to SMI under {title!r}")


def _heading(guide, lines):
    """Match a unique heading on the known page and check the guide's references."""
    links = _guide_anchors(guide)
    headings = {
        i: (len(heading[1]), label(heading[2]))
        for i, line in enumerate(lines)
        if (heading := re.fullmatch(r" {0,3}(#{1,6})[ \t]+(.+)", line))
    }
    path, matches = {}, []
    for i, (depth, title) in headings.items():
        path = {level: part for level, part in path.items() if level < depth}
        path[depth] = i
        anchor = re.sub(r"[^\w -]", "", field(title)).replace(" ", "-")
        if field(title) == _HEADING or anchor in links:
            matches.append((i, depth, anchor, list(path.values())))
    if len(matches) != 1 or (links and links != {matches[0][2]}):
        raise CollectionError(
            f"Expected one SMI section matching the guide {sorted(links)}"
        )
    start, depth, anchor, selected = matches[0]
    titles = [headings[i][1] for i in selected]
    if field(titles[-1]) not in _TITLES:
        raise CollectionError(f"Unrecognized SMI heading path {titles}")
    _check_context(lines, headings, selected)
    return start, depth, anchor, titles


def scope(guide, matrix):
    """Keep contiguous tables only under the same SMI heading and reviewed legend."""
    lines = outside_code(matrix)
    start, depth, anchor, titles = _heading(guide, lines)
    blocks, notes = [], []
    i = start + 1
    while i < len(lines):
        if re.match(rf"^ {{0,3}}#{{1,{depth}}}(?:[ \t]|$)", lines[i]):
            break
        if "|" in lines[i]:
            first = i
            while i < len(lines) and "|" in lines[i]:
                i += 1
            blocks.append(grid(lines[first:i], "SMI", first + 1))
        else:
            notes.extend(lines[i].split())
            i += 1
    if not blocks:
        raise CollectionError("Missing SMI table")
    # Earlier captures have no legend. Never guess at a new qualification.
    legend = digest(" ".join(notes)) if notes else None
    if legend and legend != _LEGEND:
        raise CollectionError(f"Unrecognized SMI legend or condition under {titles}")
    return {"section": titles, "anchor": anchor, "legend": legend, "rule": RULE}, blocks


def _axes(block, bases):
    """Try either orientation at each possible identifying column."""
    choices = []
    for index, heading in enumerate(block.header):
        labels = [row[index] for row in block.rows]
        fields = [h for j, h in enumerate(block.header) if j != index]
        for axis in ("model", "target"):
            if heading and _AXES.get(field(heading)) != axis:
                continue
            names, terms = (labels, fields) if axis == "model" else (fields, labels)
            models = [label(name) for name in names]
            targets = [_TARGETS.get(field(term)) for term in terms]
            if not all(models) or not all(targets) or not fields:
                continue
            # With an explicit heading the matrix can list extra bases. They
            # never supply evidence for another model. A blank needs both axes.
            if not heading and not set(models) <= bases.keys():
                continue
            if len(set(models)) != len(models) or len(set(targets)) != len(targets):
                raise CollectionError("Duplicate SMI model or target")
            choices.append((axis, index, labels, models, targets))
    if len(choices) != 1:
        raise CollectionError(f"Ambiguous or unknown SMI labels in {block.header}")
    return choices[0]


def read(guide, matrix, bases):
    """Bind marks to exact guide IDs and keep their physical locations separately."""
    layout, blocks = scope(guide, matrix)
    layout["tables"] = []
    facts, locations = {}, {}
    covered = [set(), set()]
    shared = {0, 1}
    for block in blocks:
        axis, index, labels, models, targets = _axes(block, bases)
        # One axis must be identical in every fragment, the other disjoint.
        axes = [set(models), set(targets)]
        if layout["tables"]:
            shared = {
                i
                for i in shared
                if axes[i] == covered[i] and axes[1 - i].isdisjoint(covered[1 - i])
            }
            if not shared:
                raise CollectionError("Overlapping or incomplete SMI fragments")
        for prior, current in zip(covered, axes):
            prior.update(current)
        layout["tables"].append(
            {"axis": axis, "index": index, "header": block.header, "labels": labels}
        )
        columns = [j for j in range(len(block.header)) if j != index]
        for r, row in enumerate(block.rows):
            for c, column in enumerate(columns):
                mark = row[column]
                if mark not in _MARKS:
                    raise CollectionError(f"Unknown SMI compatibility mark {mark!r}")
                m, t = (r, c) if axis == "model" else (c, r)
                base, target = bases.get(models[m]), targets[t]
                if base is None:
                    continue
                facts.setdefault(base, {})[target] = _MARKS[mark]
                locations.setdefault(base, []).append(
                    {
                        "rule": RULE,
                        "header_line": block.start,
                        "header": block.lines[0],
                        "line": block.start + 2 + r,
                        "index": index,
                        "column": column,
                        "axis": axis,
                        "target": target,
                    }
                )
    return facts, {"layout": layout, "locations": locations}


def expected(guide, matrix):
    """Find the required guide lines and complete sets of targets in the captures."""
    start, lines = section_lines(guide, SUPPORTED)
    # The guide reader requires exactly one table in this section.
    positions = [i for i, line in enumerate(lines) if "|" in line]
    first, last = positions[0], positions[-1]
    listing = grid(lines[first : last + 1], "SMI guide", start + first)
    id_column = [field(h) for h in listing.header].index("model id")
    bases, bindings = {}, {}
    for line, row in enumerate(listing.rows, listing.start + 2):
        base, name = row[id_column].strip("`"), label(row[0])
        bases[name] = base
        bindings[base] = (name, line, set())

    _, blocks = scope(guide, matrix)
    for block in blocks:
        *_, models, targets = _axes(block, bases)
        for name in bases.keys() & set(models):
            bindings[bases[name]][2].update(targets)
    return bindings, {block.start: block for block in blocks}


def verifies(block, place, name, status):
    """Look up the cited intersection directly, without the collector's axis lists."""
    index, column = place["index"], place["column"]
    offset = place["line"] - block.start - 2
    if (
        place["rule"] != RULE
        or place["header"] != block.lines[0]
        or not 0 <= offset < len(block.rows)
        or not 0 <= index < len(block.header)
        or not 0 <= column < len(block.header)
        or index == column
    ):
        return False
    row, header = block.rows[offset], block.header
    axis = place["axis"]
    if axis not in ("model", "target") or (
        header[index] and _AXES.get(field(header[index])) != axis
    ):
        return False
    model, target = row[index], header[column]
    if axis == "target":
        model, target = target, model
    return (
        label(model) == name
        and _TARGETS.get(field(target)) == place["target"]
        and _MARKS.get(row[column]) == status
    )
