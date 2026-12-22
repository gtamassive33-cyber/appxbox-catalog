"""Builds catalog.json and icons/ for the app. Run by GitHub Actions."""
import html, json, os, re, time
from urllib.parse import unquote, urljoin
import make_logos as m

ROOT = os.path.dirname(os.path.abspath(__file__))
RAW = "https://raw.githubusercontent.com/gtamassive33-cyber/appxbox-catalog/main/"
OUT = os.path.join(ROOT, "catalog.json")
m.APP = ROOT  # logos go in ./icons
DEADLINE = time.time() + 5 * 3600  # leave time to upload before GitHub stops the job

def plain(text):
    return html.unescape(re.sub(r"(?is)<svg.*?</svg>|<[^>]*>", "", text)).strip()

def walk():
    queue, seen, found, skipped = [(m.HOME, "")], {m.HOME}, [], []
    while queue:
        folder, group = queue.pop(0)
        try:
            page = m.get(folder)[0].decode("utf-8", "replace")
        except OSError as error:
            print("skipped", folder, error, flush=True)
            skipped.append(folder)
            continue
        for row in re.findall(r"(?is)<tr[\s>].*?</tr>", page):
            link = re.search(r"""(?is)<a\s[^>]*?href\s*=\s*(["'])(.*?)\1[^>]*>(.*?)</a>(.*)""", row)
            if not link or html.unescape(link[2]).startswith(("..", "?")):
                continue
            url = urljoin(folder, html.unescape(link[2]).replace(" ", "%20"))
            name = plain(link[3]).rstrip("/")
            if url.endswith("/"):
                if url.startswith(m.HOME) and url not in seen and "Windows Phone" not in name:
                    seen.add(url)
                    queue.append((url, group or name))
            elif m.PACKAGE.search(url):
                cell = re.search(r"(?is)<td[^>]*>(.*?)</td>", link[4])
                size = plain(cell[1]) if cell else ""
                item = {"name": name, "url": url, "folder": False, "size": size}
                found.append({"item": item, "group": group or "Other"})
    return found, skipped

def write(entries):
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(entries, f)

def main():
    os.makedirs(os.path.join(ROOT, "icons"), exist_ok=True)
    old = []
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    entries, skipped = walk()
    known = {x["item"]["url"]: x for x in old}
    for x in entries:
        before = known.get(x["item"]["url"], {})
        if "info" in before:
            x["info"] = before["info"]
    # Keep what we had for folders that failed today.
    have = {x["item"]["url"] for x in entries}
    entries += [x for x in old if x["item"]["url"] not in have
                and x["item"]["url"].startswith(tuple(skipped)) and x["group"].find("Phone") < 0]
    write(entries)
    todo = [x for x in entries if x.get("info", {}).get("x") != 3]
    for number, x in enumerate(todo, 1):
        if time.time() > DEADLINE:
            print("Out of time; the rest will be done next run.")
            break
        url = x["item"]["url"]
        try:
            info = m.read_package(url)
            for key in ("i", "s"):
                if key in info:
                    info[key] = RAW + info[key]
            x["info"] = info
            result = "ok"
        except m.NoRanges:
            print("The server refused partial downloads; no more logos this run.")
            break
        except Exception as error:
            result = "skipped (%s)" % error
        print("%d/%d %s: %s" % (number, len(todo), unquote(url.split("/")[-1]), result), flush=True)
        if number % 25 == 0:
            write(entries)
    write(entries)

if __name__ == "__main__":
    main()
