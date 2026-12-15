"""Extract a directly matched passage or abstain. Never execute text from a PDF."""
import re
from unicodedata import normalize

from .rag import version_filter

NUMBER = r"\d+(?:\.\d+){2,3}"
CLAUSE = re.compile(r"(?m)^[ \t]*(" + NUMBER + r")(?![\d.])[ \t]*")
ASKED = re.compile(r"(?<![\d.])第?(" + NUMBER + r")(?![\d.])条?")
COMMENT = re.compile(r"(?m)^[ \t]*条[ \t]*文[ \t]*说[ \t]*明(?:[ \t]*$|[：:])")
DIRECTIVE = re.compile("应|宜|不得|严禁|必须|可采用|可设置")
GLUE = re.compile("[的地得之其时处者]")
EQUIVALENT = {"次序": "顺序", "需要": "应", "要": "应", "须": "应"}
EQUIVALENT_RE = re.compile("|".join(sorted(EQUIVALENT, key=len, reverse=True)))
# Question phrasing may drop a short qualifier the clause states, e.g. a category
# noun against the specific item. Allow insertion, never substitution.
INSERTED = 3


def compact(text):
    return re.sub(r"\s+", "", normalize("NFKC", text).lower())


def canonical(text):
    """Fold function words and equivalent duty wording for term comparison only."""
    return EQUIVALENT_RE.sub(lambda word: EQUIVALENT[word[0]], GLUE.sub("", text))


def contains(term, body):
    """Exact substring, or a short insertion inside a term of four or more characters."""
    if term in body:
        return True
    if len(term) < 4:
        return False
    start = None
    position = 0
    for character in term:
        found = body.find(character, position)
        if found < 0:
            return False
        if start is None:
            start = found
        elif found - start + 1 > len(term) + INSERTED:
            return False
        position = found + 1
    return True


def active_pages(library):
    """Small local collections only. Recover overlaps without guessing missing text."""
    versions = [d["version"] for d in library.docs.values() if d["chunks"]]
    if not versions:
        return
    pages = {}
    offset = None
    while True:
        points, offset = library.db.scroll(
            library.name, scroll_filter=version_filter(versions), offset=offset,
            limit=128, with_vectors=False, with_payload=True)
        for point in points:
            p = point.payload
            doc = library.docs.get(p["title"])
            if doc and doc["version"] == p["version"] and doc["sha256"] == p["sha256"]:
                pages.setdefault((p["title"], p["page"]), {})[p["start"]] = p["text"]
        if offset is None:
            break
    for key, parts in sorted(pages.items()):
        text = ""
        for start, piece in sorted(parts.items()):
            if start > len(text) or not piece.startswith(text[start:]):
                break
            text = text[:start] + piece
        else:
            yield key[0], key[1], text


def supports(query, text):
    """Keep qualifiers. Require a complete local proposition, not just topic overlap."""
    q, body = compact(query), compact(text)
    if "?" in body or re.search(r"原因|为什么|是否属实|依据何在|怎么证明|推算", q):
        return False
    if re.search(r"多少|几[次年月天个米]|多[宽长高大]|上限|下限|最大|最小", q):
        if not re.search(r"\d+(?:\.\d+)?(?:km/h|m|米|%|年|次|个|辆|秒)", body):
            return False
    if any(n not in re.findall(r"\d+(?:\.\d+)?", body)
           for n in re.findall(r"\d+(?:\.\d+)?", q)):
        return False
    if re.search("^(?:必须|严禁)|(?:要求|规定)(?:必须|严禁)", q) and not any(
            word in q and word in body for word in ("必须", "严禁")):
        return False
    if "上限" in q and not re.search("不应大于|不得超过|最大|上限", body):
        return False
    if "下限" in q and not re.search("不应小于|不得低于|最小|下限", body):
        return False
    if "哪一侧" in q and not re.search("[内外左右]侧", body):
        return False
    # Split only grammatical scaffolding. Keep content, negation, units and conditions.
    parts = re.split(r"[,。:、?《》]|有何规定|多少|什么|哪一侧|怎样|如何|是否|"
                     r"上限|下限|建议|按照|要求|关于|遵循|位于|规定|能否|的|与|是|对|应|时|吗", q)
    terms = [canonical(part) for part in parts if part]
    body = canonical(body)
    return sum(map(len, terms)) >= 4 and all(contains(term, body) for term in terms)


def select(library, question, hits):
    query = compact(question)
    numbers = ASKED.findall(query)
    if len(numbers) > 1:
        return [], "ambiguous"
    if not hasattr(library, "docs"):
        return [], "unverified"
    query = ASKED.sub("", query).replace("正文", "")
    query = re.sub(r"^(文献中|文献|规范|标准)的?|(?:核查)?报告$", "", query)
    region = re.match(r"([一-鿿]{2,6}?)(?:市|省)?(?:地方)?标准", query)
    sources = set()
    covers = {}
    candidates = []
    commentary = set()
    note_found = False
    for title, page, text in active_pages(library):
        if page == 1:
            covers[title] = compact(text)
        scoped = query
        if region:
            if region[1] not in covers.get(title, ""):
                continue
            scoped = query[region.end():]
        marker = COMMENT.search(text)
        if marker:
            commentary.add(title)
        matches = list(CLAUSE.finditer(text))
        if matches or marker:
            sources.add(title)
        for i, match in enumerate(matches):
            if numbers and match[1] != numbers[0]:
                continue
            if title in commentary:
                if numbers:
                    note_found = True
                continue
            end = matches[i+1].start() if i+1 < len(matches) else len(text)
            segment = text[match.end():end]
            stop = segment.find("。")
            if stop < 0 or stop > 210 or re.search(r"\.{3}|…|条文说明", segment[:stop]):
                continue
            sentence = segment[:stop+1]
            if not DIRECTIVE.search(sentence):
                continue
            if not any(supports(scoped, part) for part in sentence.split("；")):
                continue
            start = match.start(1)
            candidates.append(dict(document=title, page=page, start=start, clause=match[1],
                                   sha256=library.docs[title]["sha256"],
                                   quote=text[start:match.end()+stop+1]))
    if len(candidates) == 1:
        return candidates, "body"
    if candidates:
        return [], "ambiguous"
    if note_found:
        return [], "commentary"
    if numbers or re.search("标准|规范|条文|正文", question):
        return [], "body_required"

    # Outside standards, require a literal topic or a stated modal relation.
    subject = query.rstrip("?")
    if len(subject) < 4 or re.search(r"多少|几[次年月天个米]|为什么|如何|怎么", subject):
        return [], "insufficient"
    relation = re.fullmatch(r"(.{2,}?)(?:是否可以|能否|能|可以)(.{2,}?)吗?", subject)
    for hit in hits:
        if hit["document"] in sources:
            continue
        for m in re.finditer(r"[^。！？.!?]+[。.!]", hit["quote"]):
            if (m.start() == 0 and hit["start"]) or len(m[0]) > 220:
                continue
            text = compact(m[0])
            if relation:
                matched = re.search(re.escape(relation[1]) + r"(?:不能|能|不得|可以|不可)"
                                    + re.escape(relation[2]), text)
            else:
                matched = (subject in text and len(text) > len(subject) + 1
                           and not re.search(r"是否|哪|为什么|如何|几|多少|吗|[0-9]", subject))
            if matched:
                return [dict(hit, quote=m[0], start=hit["start"]+m.start())], "excerpt"
    return [], "insufficient"
