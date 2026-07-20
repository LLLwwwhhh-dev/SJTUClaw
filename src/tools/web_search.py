"""web_search: 搜索互联网信息。支持 DuckDuckGo (Instant API) 和知网(CNKI)学术搜索。"""

import re
import urllib.request
import urllib.parse
import json


def _ddg_instant(query, max_results=5):
    """DuckDuckGo Instant Answer API (fast, no key needed)."""
    url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode({
        "q": query, "format": "json", "no_html": "1", "skip_disambig": "1",
    })
    req = urllib.request.Request(url, headers={"User-Agent": "SJTUClaw/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    results = []
    if data.get("AbstractText"):
        results.append({
            "title": data.get("AbstractSource", "DuckDuckGo"),
            "snippet": data["AbstractText"],
            "url": data.get("AbstractURL", ""),
        })
    for topic in data.get("RelatedTopics", []):
        if isinstance(topic, dict) and topic.get("Text"):
            results.append({
                "title": topic.get("FirstURL", "").split("/")[-1].replace("_", " "),
                "snippet": re.sub(r"<[^>]+>", "", topic["Text"]),
                "url": topic.get("FirstURL", ""),
            })
        if len(results) >= max_results + 1:
            break
    return results


def _cnki_search(query, max_results=5):
    """搜索知网 (CNKI)，返回文献列表。"""
    cnki_url = "https://kns.cnki.net/kns8/defaultresult/index"
    params = {"kwd": query, "dbcode": "CJFD", "searchType": "mul"}
    full_url = cnki_url + "?" + urllib.parse.urlencode(params)
    results = [{
        "title": "知网搜索: {}".format(query),
        "snippet": "请手动访问知网查看完整结果。已构造搜索链接。",
        "url": full_url,
    }]
    # 尝试通过知网 API 获取更多结果
    try:
        api_url = "https://kns.cnki.net/kns8/Brief/GetGridTableHtml"
        api_data = urllib.parse.urlencode({
            "IsSearch": "true", "SearchType": "mul", "DBCode": "CJFD",
            "QueryJson": json.dumps({
                "Platform": "", "DBCode": "CJFD", "KuaKuCode": "CJFD",
                "QNode": {"QGroup": [{"Key": "Subject", "Title": "", "Logic": 1, "Items": [], "ChildItems": []}]},
                "SearchType": "mul",
            }),
            "KeyWord": query, "PageSize": str(max_results), "PageIndex": "1",
        }).encode("utf-8")
        req = urllib.request.Request(api_url, data=api_data, headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": full_url,
        })
        with urllib.request.urlopen(req, timeout=12) as resp:
            html = resp.read().decode("utf-8", errors="replace")
        titles = re.findall(r'<a[^>]*class="fz14"[^>]*>(.*?)</a>', html, re.DOTALL)
        authors = re.findall(r'<td[^>]*class="author"[^>]*>(.*?)</td>', html, re.DOTALL)
        sources = re.findall(r'<td[^>]*class="source"[^>]*>(.*?)</td>', html, re.DOTALL)
        cnki_results = []
        for i, title in enumerate(titles[:max_results]):
            t = re.sub(r"<[^>]+>", "", title).strip()
            a = re.sub(r"<[^>]+>", "", authors[i]).strip() if i < len(authors) else ""
            s = re.sub(r"<[^>]+>", "", sources[i]).strip() if i < len(sources) else ""
            cnki_results.append({
                "title": t,
                "snippet": "作者: {} | 来源: {}".format(a, s) if a or s else "",
                "url": full_url,
            })
        if cnki_results:
            results = cnki_results
    except Exception:
        pass
    return results


def handler(args):
    query = args.get("query", "").strip()
    if not query:
        return "[web_search] 错误: 请提供搜索关键词"
    source = args.get("source", "web")
    max_results = int(args.get("max_results", 5))
    try:
        if source == "cnki":
            results = _cnki_search(query, max_results)
            label = "知网学术搜索"
        else:
            results = _ddg_instant(query, max_results)
            label = "DuckDuckGo 搜索"
        if not results:
            return "[web_search] 搜索 '{}' 未找到相关结果".format(query)
        lines = ["[web_search] {}: {}".format(label, query), ""]
        for i, r in enumerate(results[:max_results], 1):
            snip = r.get("snippet", "")
            lines.append("{}. {}".format(i, r["title"]))
            if snip:
                lines.append("   {}".format(snip[:300]))
            lines.append("   {}".format(r["url"]))
            lines.append("")
        return "\n".join(lines)
    except Exception as e:
        return "[web_search] 搜索失败: {}".format(e)
